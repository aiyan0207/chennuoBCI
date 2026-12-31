"""Auditable EEG analysis primitives with explicit metadata and immutable inputs."""
from __future__ import annotations
import csv, hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import numpy as np

class EEGError(ValueError):
    """Invalid input or unmet analysis precondition."""

VOLTAGE_TO_UV = {"uv": 1., "µv": 1., "μv": 1., "mv": 1e3, "v": 1e6}

@dataclass
class Recording:
    data: np.ndarray
    sampling_rate: float
    channels: list[str]
    units: list[str]
    source: str = ""
    checksum: str = ""
    reference: str = "unknown"
    version: str = "raw"
    provenance: list[dict[str, Any]] = field(default_factory=list)
    simulated: bool = False
    recorded_at: str | None = None
    montage: str | None = None
    annotation_labels: list[str] = field(default_factory=list)
    channel_positions: dict[str, list[float]] = field(default_factory=dict)
    embedded_events: list[dict[str, Any]] = field(default_factory=list)
    trigger_events: list[dict[str, Any]] = field(default_factory=list)
    event_errors: list[str] = field(default_factory=list)
    auxiliary_channels: list[dict[str, str]] = field(default_factory=list)
    original_units: list[str] = field(default_factory=list)
    read_warnings: list[str] = field(default_factory=list)
    def __post_init__(self):
        self.data = np.asarray(self.data, dtype=float)
        if self.data.ndim != 2 or not self.data.size:
            raise EEGError("信号必须是非空的[通道, 样本]二维矩阵")
        if not np.isfinite(self.sampling_rate) or self.sampling_rate <= 0:
            raise EEGError("采样率必须是已确认的正数 Hz")
        if len(self.channels) != self.data.shape[0] or len(self.units) != self.data.shape[0]:
            raise EEGError("通道名、单位数量必须与信号通道数一致")
        if not np.isfinite(self.data).all():
            raise EEGError("信号包含 NaN/Inf；请显式清理后重新导入")
        if any(not isinstance(c,str) or not c.strip() for c in self.channels):
            raise EEGError("通道名不能为空")
        if len({c.strip().casefold() for c in self.channels}) != len(self.channels):
            raise EEGError("通道名重复；请先显式修正映射")
    @property
    def duration(self): return self.data.shape[1] / self.sampling_rate
    @property
    def voltage_units_confirmed(self):
        return all(str(u).strip().lower() in VOLTAGE_TO_UV for u in self.units)
    def metadata(self):
        warnings = list(self.read_warnings)
        if not self.voltage_units_confirmed:
            warnings.append("电压单位未确认，保留原值，不能进行绝对幅值检查及电压预处理")
        if self.reference == "unknown":
            warnings.append("原始参考方式未知，请核对采集设置")
        return {"source":self.source,"checksum_sha256":self.checksum,"sampling_rate_hz":self.sampling_rate,
                "format":Path(self.source).suffix.lstrip(".").upper(),
                "read_warnings":warnings, "original_units":self.original_units or self.units,
                "voltage_units_confirmed":self.voltage_units_confirmed,
                "time_axis":{"start_seconds":0, "last_sample_seconds":(self.data.shape[1]-1)/self.sampling_rate,
                             "end_exclusive_seconds":self.duration,"step_seconds":1/self.sampling_rate},
                "channels":self.channels,"units":self.units,"reference":self.reference,
                "samples":self.data.shape[1],"duration_seconds":self.duration,"version":self.version,
                "provenance":self.provenance,"simulated":self.simulated,"recorded_at":self.recorded_at,
                "montage":self.montage,"annotation_labels":self.annotation_labels,
                "channel_positions":self.channel_positions,"embedded_event_count":len(self.embedded_events),
                "trigger_event_count":len(self.trigger_events),"event_errors":self.event_errors,
                "auxiliary_channels":self.auxiliary_channels,"total_channels":len(self.channels)+len(self.auxiliary_channels)}

def load_csv(path, *, sampling_rate: float, units: str, delimiter=",", time_column=None):
    """Load header-row CSV; sampling rate and units must be explicitly supplied."""
    p=Path(path)
    if not p.is_file(): raise EEGError(f"文件不存在: {p.name}")
    if not isinstance(units,str) or not units.strip(): raise EEGError("必须显式指定物理单位；不根据文件内容推断")
    if not np.isfinite(sampling_rate) or sampling_rate<=0:
        raise EEGError("CSV 采样率必须为正数 Hz")
    with p.open("rb") as f:
        checksum=hashlib.file_digest(f,"sha256").hexdigest()
    try:
        with p.open("r",newline="",encoding="utf-8-sig") as f:
            reader=csv.reader(f,delimiter=delimiter,strict=True)
            headers=[name.strip() for name in next(reader,[])]
            if not headers or not all(headers): raise EEGError("CSV 第 1 行必须包含完整列名")
            if len({c.casefold() for c in headers})!=len(headers): raise EEGError("CSV 第 1 行列名重复")
            if time_column is not None and time_column not in headers: raise EEGError("CSV 缺少指定时间戳列")
            fields=[x for x in headers if x != time_column]
            rows=[]
            times=[]
            for row in reader:
                if len(row)!=len(headers):
                    raise EEGError(f"CSV 第 {reader.line_num} 行有 {len(row)} 列，预期 {len(headers)} 列")
                samples=[]
                for name,cell in zip(headers,row):
                    try:
                        number=float(cell)
                    except ValueError as exc:
                        raise EEGError(f"CSV 第 {reader.line_num} 行「{name}」为空或不是数字") from exc
                    if not np.isfinite(number):
                        raise EEGError(f"CSV 第 {reader.line_num} 行「{name}」包含 NaN/Inf")
                    if name==time_column:
                        times.append(number)
                    else:
                        samples.append(number)
                rows.append(samples)
            if not fields or not rows: raise EEGError("CSV 没有有效信号列或样本")
            matrix=np.asarray(rows,dtype=float)
    except (UnicodeError,csv.Error) as exc:
        raise EEGError("请检查 CSV 的 UTF-8 编码、引号与分隔符") from exc
    if time_column:
        t=np.array(times)
        if len(t)>1 and (np.diff(t)<=0).any(): raise EEGError("时间戳必须严格递增")
        if len(t)>1 and not np.allclose(np.diff(t),1/sampling_rate,rtol=1e-3,atol=1e-9):
            raise EEGError("时间戳间隔与显式采样率不一致")
    return Recording(matrix.T,sampling_rate,fields,[units.strip()]*len(fields),str(p),checksum)

MNE_READERS = {
    ".edf": "read_raw_edf", ".bdf": "read_raw_bdf", ".gdf": "read_raw_gdf",
    ".vhdr": "read_raw_brainvision", ".set": "read_raw_eeglab",
    ".cnt": "read_raw_cnt", ".fif": "read_raw_fif", ".cdt": "read_raw_curry",
    ".lay": "read_raw_persyst", ".egi": "read_raw_egi",
    ".mff": "read_raw_egi", ".nxe": "read_raw_eximia", ".data": "read_raw_nicolet",
    ".nedf": "read_raw_nedf", ".dat": "read_raw_bci2k", ".snirf": "read_raw_snirf",
    ".con": "read_raw_kit",
    **{f".ns{i}": "read_raw_nsx" for i in range(1,7)},
}

def load_recording(path, *, sampling_rate: float | None = None, units: str | None = None,
                   checksum: str | None = None):
    """Read a CSV or a common EEG file supported by MNE, keeping source metadata explicit."""
    p=Path(path)
    if p.suffix.lower()==".csv":
        if sampling_rate is None or not units:
            raise EEGError("CSV 必须由用户提供采样率和物理单位")
        return load_csv(p,sampling_rate=sampling_rate,units=units)
    reader_name=MNE_READERS.get(p.suffix.lower())
    if not reader_name:
        raise EEGError(f"暂不支持 {p.suffix or '无扩展名'} 格式；支持 EDF/BDF/GDF、BrainVision、EEGLAB、CNT、FIF、Curry、EGI、Eximia、Nicolet、Persyst、BCI2000、NEDF、SNIRF、NIRX、KIT 和 Blackrock NSx")
    try:
        import mne
    except ImportError as exc:
        raise EEGError("读取此 EEG 格式需要安装 MNE：python -m pip install -r requirements.txt") from exc
    reader=getattr(mne.io,reader_name,None)
    if reader is None:
        raise EEGError(f"当前 MNE 版本不包含 {reader_name}；请升级 MNE 后重试")
    try:
        raw=reader(str(p),preload=True,verbose="ERROR")
        all_names=list(raw.ch_names)
        eeg_indices=mne.pick_types(raw.info,eeg=True,exclude=[])
        if not len(eeg_indices):
            raise EEGError("文件中未识别到 EEG 类型通道；请先在采集软件或转换流程中明确通道类型")
        channels=[all_names[int(i)] for i in eeg_indices]
        originals=getattr(raw,"_orig_units",None) or {}
        original_units=[str(originals.get(c) or "unknown") for c in channels]
        # EDF/BDF can lack an explicit physical dimension. Never scale these
        # channels as if they were known volts.
        stored_units=["µV"]*len(channels)
        if originals and p.suffix.lower() in {".edf",".bdf"}:
            data=raw.get_data(picks=eeg_indices)
            for i, unit in enumerate(original_units):
                if unit.strip().lower() in VOLTAGE_TO_UV:
                    data[i]*=1e6
                else:
                    stored_units[i]=unit
        else:
            data=raw.get_data(picks=eeg_indices,units="uV")
        sfreq=float(raw.info["sfreq"])
        custom_ref=raw.info.get("custom_ref_applied")
        reference="recording metadata indicates custom reference" if custom_ref else "unknown"
        meas_date=raw.info.get("meas_date")
        if isinstance(meas_date,datetime): recorded_at=meas_date.isoformat()
        elif isinstance(meas_date,(tuple,list)) and meas_date:
            recorded_at=datetime.fromtimestamp(float(meas_date[0])+(float(meas_date[1])/1_000_000 if len(meas_date)>1 else 0),tz=timezone.utc).isoformat()
        else: recorded_at=None
        get_montage=getattr(raw,"get_montage",None)
        montage_obj=get_montage() if get_montage else None
        montage_positions=montage_obj.get_positions().get("ch_pos",{}) if montage_obj else {}
        montage="coordinates_available" if montage_positions else None
        annotations=getattr(raw,"annotations",None)
        annotation_labels=[]
        channel_positions={name:np.asarray(position,dtype=float).tolist() for name,position in montage_positions.items() if name in channels and np.isfinite(position).all()}
        embedded_events=[]
        errors = []
        try:
            if annotations is not None and len(annotations):
                annotation_labels=sorted({str(label).strip() for label in annotations.description if str(label).strip()})
                # MNE stores onsets relative to the recording clock. Preserve
                # fractional times until projecting onto the requested sample grid.
                for onset,event_label,duration in zip(annotations.onset,annotations.description,annotations.duration):
                    seconds=float(onset)-float(raw.first_time)
                    if not np.isfinite(seconds):
                        raise ValueError("标注时间无效")
                    if duration is None or not np.isfinite(duration) or duration<0:
                        duration=None
                    else:
                        duration=float(duration)
                    embedded_events.append({"label":event_label,"onset_seconds":seconds,
                                            "duration_seconds":duration,
                                            "duration_status":"unknown" if duration is None else "known" if duration else "instant"})
        except (ValueError,TypeError,RuntimeError,IndexError,KeyError):
            embedded_events = []
            errors.append("文件内标注解析失败，请核对原始标注")
        auxiliary = [{"name":name,"type":kind} for name,kind in zip(all_names,raw.get_channel_types())
                     if kind != "eeg"]
        triggers = []
        for aux in auxiliary:
            if aux["type"] != "stim":
                if aux["name"].lower() in ("status","trigger"):
                    errors.append(aux["name"]+" 未标记为刺激通道，请核对设备设置")
                continue
            try:
                # Preserve unmasked device codes. Require selection before use.
                marks = mne.find_events(raw,stim_channel=aux["name"],consecutive=True,
                                        shortest_event=1,initial_event=True,verbose="ERROR")
                for sample,_,code in marks:
                    triggers.append(dict(label=str(int(code)),onset_seconds=float((int(sample)-raw.first_samp)/sfreq),
                                         duration_seconds=0,duration_status="instant",channel=aux["name"]))
            except (ValueError,RuntimeError,TypeError):
                errors.append(aux["name"]+" 触发解析失败，请核对触发规则")
        non_eeg=[name for i,name in enumerate(all_names) if i not in set(map(int,eeg_indices))]
        provenance=[{"reader":"MNE","mne_version":mne.__version__,"format":p.suffix.lower(),
                     "stored_signal_units":stored_units[0] if len(set(stored_units))==1 else stored_units,
                     "non_eeg_channels_excluded":non_eeg,
                     "device":(raw.info.get("device_info") or {}).get("model"),
                     "highpass":raw.info.get("highpass"),"lowpass":raw.info.get("lowpass"),
                     "trigger_rule":"nonzero changes, initial included, unmasked"}]
        return Recording(data,sfreq,channels,stored_units,p.name,
                         checksum or hashlib.sha256(p.read_bytes()).hexdigest(),reference,original_units=original_units,
                         provenance=provenance,recorded_at=recorded_at,montage=montage,
                         annotation_labels=annotation_labels,channel_positions=channel_positions,
                         embedded_events=embedded_events,trigger_events=triggers,event_errors=errors,auxiliary_channels=auxiliary)
    except EEGError:
        raise
    except Exception as exc:
        raise EEGError(f"{p.name} 无法读取。请检查文件头、信号数据与配套文件（如 .vhdr + .eeg + .vmrk 或 .set + .fdt）") from exc

def quality_report(rec, *, flat_seconds=2.0, amplitude_limit_uv=None):
    """Uncalibrated research screening; unknown/non-voltage units remain unassessed."""
    x=rec.data
    if not np.isfinite(flat_seconds) or flat_seconds<=0:
        raise EEGError("平直检测时长必须为有限正数")
    if amplitude_limit_uv is not None and (not np.isfinite(amplitude_limit_uv) or amplitude_limit_uv<=0):
        raise EEGError("幅值阈值必须为有限正数")
    rate=rec.sampling_rate
    flat_n=max(2,int(np.ceil(flat_seconds*rate)))
    flat,local,intervals=[],[],[]
    finite_samples=0
    count=0
    for name,row in zip(rec.channels,x):
        valid=np.isfinite(row)
        finite_samples+=int(valid.sum())
        if len(row)<flat_n:
            continue
        same=(row[:-1]==row[1:]) & valid[:-1] & valid[1:]
        edges=np.flatnonzero(np.diff(same,prepend=False,append=False))
        starts,ends=edges[::2],edges[1::2]+1
        hit=ends-starts>=flat_n
        if not hit.any():
            continue
        (flat if ends[0]-starts[0]==len(row) else local).append(name)
        count+=int(hit.sum())
        # Bound the response size while preserving total counts per recording.
        remaining=1000-len(intervals)
        for i,j in zip(starts[hit][:remaining],ends[hit][:remaining]):
            start,stop=int(i),int(j)
            intervals.append(dict(channel=name,start_sample=start,end_sample_exclusive=stop,
                start_seconds=start/rate,end_seconds=stop/rate,duration_seconds=(stop-start)/rate))
    fraction=finite_samples/x.size
    flat_item=dict(id="flat_channels",weight=20,channels=flat,local_channels=local,
                   intervals=intervals,interval_count=count,threshold_seconds=flat_seconds,
                   intervals_truncated=count>len(intervals))
    if x.shape[1]<flat_n:
        flat_item.update(score=None,status="not_assessable",reason="记录长度不足以判断平直区间")
    else:
        # Only entire-channel flatness contributes to this legacy channel score.
        flat_item.update(score=100*(1-len(flat)/len(rec.channels)),status="assessed")
    items=[
      {"id":"completeness","weight":20,"score":100*fraction,"metric":{"finite_fraction":fraction,
          "finite_samples":finite_samples,"total_samples":x.size},"status":"assessed"},
      flat_item,
    ]
    units_ok=rec.voltage_units_confirmed
    if amplitude_limit_uv is None or not units_ok:
        items.append({"id":"extreme_amplitude","weight":15,"score":None,"status":"not_assessable",
                      "reason":"未配置阈值或单位非明确电压单位"})
    else:
        scale=np.array([VOLTAGE_TO_UV[u.strip().lower()] for u in rec.units])[:,None]
        frac=np.mean(np.abs(x*scale)>amplitude_limit_uv,axis=1)
        items.append({"id":"extreme_amplitude","weight":15,"score":100*(1-float(frac.mean())),"status":"assessed",
                      "threshold_uv":amplitude_limit_uv,"channels":[rec.channels[i] for i,v in enumerate(frac) if v>.01]})
    for key,reason in [("amplitude_outliers","异常幅值规则待校准"),("line_noise","工频规则待校准"),("high_frequency_noise","频段规则待确认")]:
        items.append({"id":key,"weight":15,"score":None,"status":"not_assessable","reason":reason})
    assessed=[i for i in items if i["score"] is not None]; denom=sum(i["weight"] for i in assessed)
    return {"score":round(sum(i["score"]*i["weight"] for i in assessed)/denom,2) if denom else None,
            "coverage_percent":round(100*denom/sum(i["weight"] for i in items),2),
            "interpretation":"科研初筛建议，未经代表性数据校准，不用于临床诊断",
            "config_version":"draft-0.2","items":items}

def align_events(rec, events, *, offset_seconds, confirmed):
    from .event_timing import map_sample
    if confirmed is not True: raise EEGError("事件偏移尚未由用户确认")
    out=[]
    for e in events:
        label=str(e.get("label","")).strip(); onset=float(e["onset_seconds"])+offset_seconds
        raw_duration=e.get("duration_seconds")
        duration=0.0 if raw_duration is None else float(raw_duration)
        if not label or not np.isfinite(onset+duration) or duration<0: raise EEGError("事件标签、时间或时长无效")
        try:
            projection=map_sample(onset,rec.sampling_rate,rec.data.shape[1])
        except ValueError as exc:
            raise EEGError(f"事件越出 EEG 时间范围: {label} @ {onset:g}s") from exc
        if onset+duration>rec.duration: raise EEGError(f"事件越出 EEG 时间范围: {label} @ {onset:g}s")
        out.append({"label":label,"onset_seconds":onset,"duration_seconds":duration if raw_duration is not None else None,
                    "duration_status":"unknown" if raw_duration is None else "known" if duration else "instant",
                    **projection})
    return out

def _derive(rec,data,step,params):
    return Recording(data,rec.sampling_rate,rec.channels,rec.units,rec.source,rec.checksum,rec.reference,
                     rec.version+"+"+step,rec.provenance+[{"step":step,"parameters":params}],rec.simulated,
                     channel_positions=rec.channel_positions,embedded_events=rec.embedded_events)

def filter_recording(rec, *, low_hz=.5, high_hz=45, notch_hz=None, order=4):
    from scipy.signal import butter,sosfiltfilt,iirnotch,filtfilt
    nyq=rec.sampling_rate/2
    if low_hz is None and high_hz is None: raise EEGError("至少指定一个滤波截止频率")
    if low_hz is not None and not 0<low_hz<nyq: raise EEGError("高通截止频率必须在(0, Nyquist)内")
    if high_hz is not None and not 0<high_hz<nyq: raise EEGError("低通截止频率必须在(0, Nyquist)内")
    if low_hz is not None and high_hz is not None and low_hz>=high_hz: raise EEGError("高通频率必须低于低通频率")
    wn=low_hz if high_hz is None else high_hz if low_hz is None else [low_hz,high_hz]
    kind="highpass" if high_hz is None else "lowpass" if low_hz is None else "bandpass"
    sos=butter(order,wn,btype=kind,fs=rec.sampling_rate,output="sos")
    y=sosfiltfilt(sos,rec.data,axis=1)
    if notch_hz is not None:
        if not 0<notch_hz<nyq: raise EEGError("陷波频率必须低于 Nyquist")
        b,a=iirnotch(notch_hz,30,fs=rec.sampling_rate); y=filtfilt(b,a,y,axis=1)
    return _derive(rec,y,"filter",{"low_hz":low_hz,"high_hz":high_hz,"notch_hz":notch_hz,"order":order,"phase":"zero-phase"})

def psd(rec, *, channel, window_seconds=2, overlap=.5):
    from scipy.signal import welch
    if channel not in rec.channels: raise EEGError(f"未知通道: {channel}")
    if window_seconds<=0 or not 0<=overlap<1: raise EEGError("PSD 窗长/重叠参数无效")
    n=int(round(window_seconds*rec.sampling_rate))
    if n<4 or n>rec.data.shape[1]: raise EEGError("记录长度不足以使用当前 Welch 窗长")
    f,p=welch(rec.data[rec.channels.index(channel)],fs=rec.sampling_rate,window="hann",nperseg=n,noverlap=int(n*overlap))
    return {"channel":channel,"unit":f"({rec.units[rec.channels.index(channel)]})^2/Hz","method":"Welch",
            "window_seconds":window_seconds,"overlap":overlap,"frequencies_hz":f.tolist(),"psd":p.tolist(),"version":rec.version}

def bandpower(spectrum, bands=None):
    """Integrate PSD in editable half-open frequency bands."""
    from scipy.integrate import trapezoid
    bands=bands or {"Delta":(1,4),"Theta":(4,8),"Alpha":(8,13),"Beta":(13,30)}
    f=np.asarray(spectrum["frequencies_hz"]); p=np.asarray(spectrum["psd"]); result={}
    for name,(lo,hi) in bands.items():
        if lo<0 or hi<=lo or hi>f[-1]: raise EEGError(f"频带 {name} 边界无效或超过 Nyquist")
        m=(f>=lo)&(f<hi)
        result[name]={"range_hz":[lo,hi],"power":float(trapezoid(p[m],f[m])) if m.sum()>1 else None}
    return {"channel":spectrum["channel"],"bands":result,"version":spectrum["version"],"config_status":"建议初值"}

def preprocess_event_related(rec, events, *, layout="recorded", bad_channels=None,
                             detect_flat_channels=True, reference="average", reference_channels=None,
                             low_hz=.5, high_hz=45, notch_hz=None,
                             ica_exclude=None, use_ica=True, compute_erp=True,
                             epoch_tmin=-.2, epoch_tmax=.8, baseline_tmin=-.2,
                             baseline_tmax=0.0, reject_peak_to_peak=150.0,
                             event_labels=None, progress=None, chart_data=None,
                             chart_grants=(), chart_channel=None):
    """Apply explicit sensor geometry, bad-channel repair, filtering, rereferencing,
    and event-locked baseline-corrected epoch rejection/averaging.

    Amplitude rejection is expressed in the recording's stored signal unit. ICA is
    fitted on a copy high-passed at >=1 Hz and applied to the filtered signal.
    Optional steps are recorded in preprocessing metadata. Disabling ERP skips
    averaging and rejection, preserving the selected ICA trials if ICA is enabled.
    """
    import mne
    if layout not in {"recorded","standard_1020","standard_1005","biosemi64","none"}:
        raise EEGError("未知电极布局选项")
    if reference not in {"average","recorded","linked_mastoids"}:
        raise EEGError("未知重参考方式")
    if not isinstance(use_ica, bool) or not isinstance(compute_erp, bool):
        raise EEGError("ICA 与 ERP 开关必须是布尔值")
    if not use_ica and ica_exclude:
        raise EEGError("未启用 ICA，无法排除独立成分")
    if (compute_erp or use_ica) and epoch_tmin>=epoch_tmax:
        raise EEGError("事件分段开始时间必须早于结束时间")
    if compute_erp:
        if baseline_tmin<epoch_tmin or baseline_tmax>epoch_tmax or baseline_tmin>=baseline_tmax:
            raise EEGError("基线区间必须为有效分段内的时间范围")
        if not np.isfinite(reject_peak_to_peak) or reject_peak_to_peak<=0:
            raise EEGError("坏段峰峰值阈值必须是正数")
    if not rec.voltage_units_confirmed:
        raise EEGError("请先确认 EEG 通道电压单位，再执行预处理")
    if len({VOLTAGE_TO_UV[unit.strip().lower()] for unit in rec.units})!=1:
        raise EEGError("预处理要求所有 EEG 通道使用相同单位")

    if progress: progress(20,"electrodes","正在加载或应用所选电极坐标。")
    info=mne.create_info(ch_names=rec.channels,sfreq=rec.sampling_rate,ch_types=["eeg"]*len(rec.channels),verbose="ERROR")
    raw=mne.io.RawArray(rec.data.copy(),info,verbose="ERROR")
    if layout=="recorded":
        montage_obj=mne.channels.make_dig_montage(ch_pos={k:np.asarray(v,dtype=float) for k,v in rec.channel_positions.items()}) if rec.channel_positions else None
    elif layout=="none": montage_obj=None
    else:
        montage_name={"standard_1020":"colin27_1020","standard_1005":"standard_1005","biosemi64":"biosemi64"}[layout]
        montage_obj=mne.channels.make_standard_montage(montage_name)
    if montage_obj is not None:
        raw.set_montage(montage_obj,match_case=False,on_missing="ignore",verbose="ERROR")
    assigned=raw.get_montage()
    positioned=set(assigned.get_positions().get("ch_pos",{})) if assigned is not None else set()
    normalized={name.casefold():name for name in rec.channels}
    positioned_names={normalized[name.casefold()] for name in positioned if name.casefold() in normalized}
    locations={name:np.asarray(position,dtype=float).tolist() for name,position in (assigned.get_positions().get("ch_pos",{}).items() if assigned is not None else []) if name in rec.channels}
    if layout!="none" and len(positioned_names)<min(3,len(rec.channels)):
        raise EEGError("无法从所选电极布局匹配足够通道坐标；请检查通道标签或选择正确布局")

    requested=set(str(name).strip() for name in (bad_channels or []) if str(name).strip())
    unknown=requested-set(rec.channels)
    if unknown: raise EEGError("坏导列表包含不存在的通道："+", ".join(sorted(unknown)))
    flat=[rec.channels[index] for index,row in enumerate(rec.data) if np.ptp(row)==0]
    bad=sorted(requested | (set(flat) if detect_flat_channels else set()))
    interpolated=[]
    if progress: progress(32,"bad_channels","电极坐标已检查，正在识别并插值坏导。")
    if bad:
        missing_positions=set(bad)-positioned_names
        if missing_positions: raise EEGError("以下坏导缺少电极坐标，无法插值："+", ".join(sorted(missing_positions)))
        if len(positioned_names-set(bad))<3: raise EEGError("可用于坏导插值的定位良好通道不足 3 个")
        raw.info["bads"]=bad
        raw.interpolate_bads(reset_bads=False,mode="accurate",origin="auto",verbose="ERROR")
        interpolated=list(bad)
    repaired_data=raw.get_data()
    repaired=Recording(repaired_data,rec.sampling_rate,rec.channels,rec.units,rec.source,rec.checksum,
        rec.reference,rec.version+"+interpolate" if interpolated else rec.version,
        rec.provenance+([{"step":"bad_channel_interpolation","parameters":{"detected_flat_channels":flat if detect_flat_channels else [],"marked_bad_channels":bad,"interpolated_channels":interpolated,"layout":layout}}] if interpolated else []),
        rec.simulated,rec.recorded_at,rec.montage,rec.annotation_labels,locations,rec.embedded_events)
    if progress: progress(45,"filtering","坏导处理完成，正在执行滤波。")
    filtered=filter_recording(repaired,low_hz=low_hz,high_hz=high_hz,notch_hz=notch_hz)

    if progress: progress(58,"rereference","滤波完成，正在应用重参考设置。")
    if reference=="average":
        ref_data=filtered.data-np.mean(filtered.data,axis=0,keepdims=True)
        ref_label="average"
    elif reference=="linked_mastoids":
        refs=[str(name).strip() for name in (reference_channels or [])]
        if len(refs)<2 or any(name not in filtered.channels for name in refs):
            raise EEGError("连接乳突参考需明确指定至少两个存在的参考通道")
        ref_indices=[filtered.channels.index(name) for name in refs]
        ref_data=filtered.data-np.mean(filtered.data[ref_indices],axis=0,keepdims=True)
        ref_label="linked mastoids: "+", ".join(refs)
    else:
        ref_data=filtered.data.copy();ref_label=filtered.reference or "unknown (recorded reference retained)"
    processed=Recording(ref_data,filtered.sampling_rate,filtered.channels,filtered.units,filtered.source,filtered.checksum,
        ref_label,filtered.version+"+reference" if reference!="recorded" else filtered.version,
        filtered.provenance+[{"step":"rereference","parameters":{"method":reference,"reference_channels":reference_channels or []}}],
        filtered.simulated,filtered.recorded_at,filtered.montage,filtered.annotation_labels,
        filtered.channel_positions,filtered.embedded_events)

    preprocessing={"layout":layout,"positioned_channels":sorted(positioned_names),
        "unpositioned_channels":sorted(set(rec.channels)-positioned_names),"detected_flat_channels":flat if detect_flat_channels else [],
        "marked_bad_channels":bad,"interpolated_channels":interpolated,"reference":reference,
        "reference_channels":reference_channels or [],"use_ica":use_ica,"compute_erp":compute_erp}
    result={"preprocessing":preprocessing}
    if chart_data is not None:
        from .report_charts import capture_stages, capture_final
        capture_stages(chart_data, chart_grants, chart_channel, events,
                       rec, repaired, filtered, processed, preprocessing)
    if use_ica or compute_erp:
        chosen=set(str(label).strip() for label in (event_labels or []) if str(label).strip())
        events_used=[event for event in events if not chosen or str(event.get("label","")) in chosen]
    if use_ica:
        processed, result["ica"], preprocessing["ica"] = _apply_ica(
            processed, bad, low_hz, high_hz, ica_exclude, events_used, epoch_tmin, epoch_tmax, progress)
    if chart_data is not None:
        capture_final(chart_data, chart_grants, processed, result.get("ica"))
    if not compute_erp:
        result["status"]="skipped"
        return processed,result

    if progress: progress(72,"epoching","预处理完成，正在按事件切分并检测坏段。")
    times=np.arange(int(round(epoch_tmin*processed.sampling_rate)),int(round(epoch_tmax*processed.sampling_rate))+1)/processed.sampling_rate
    baseline=(times>=baseline_tmin)&(times<=baseline_tmax)
    if not baseline.any(): raise EEGError("所选基线范围内没有采样点")
    grouped={};rejected={};reason_counts={"boundary":0,"peak_to_peak":0};rejected_events=[]
    for event in events_used:
        label=str(event.get("label","")).strip() or "unlabelled"
        if label not in grouped: grouped[label]=[];rejected[label]=0
        center=int(event.get("sample_index",round(float(event["onset_seconds"])*processed.sampling_rate)))
        lo=center+int(round(epoch_tmin*processed.sampling_rate));hi=center+int(round(epoch_tmax*processed.sampling_rate))+1
        if lo<0 or hi>processed.data.shape[1]:
            rejected[label]+=1;reason_counts["boundary"]+=1;rejected_events.append({"label":label,"onset_seconds":float(event["onset_seconds"]),"reason":"boundary"});continue
        epoch=processed.data[:,lo:hi].copy()
        if epoch.shape[1]!=len(times):
            rejected[label]+=1;reason_counts["boundary"]+=1;rejected_events.append({"label":label,"onset_seconds":float(event["onset_seconds"]),"reason":"boundary"});continue
        if np.any(np.ptp(epoch,axis=1)>reject_peak_to_peak):
            rejected[label]+=1;reason_counts["peak_to_peak"]+=1;rejected_events.append({"label":label,"onset_seconds":float(event["onset_seconds"]),"reason":"peak_to_peak"});continue
        epoch-=np.mean(epoch[:,baseline],axis=1,keepdims=True)
        grouped[label].append(epoch)
    result.update({"status":"complete" if grouped else ("no_matching_events" if events else "no_events"),
            "method":"event-locked ERP average","epoch_seconds":[epoch_tmin,epoch_tmax],
            "baseline_seconds":[baseline_tmin,baseline_tmax],"rejection_peak_to_peak":reject_peak_to_peak,
            "rejection_unit":processed.units[0],"selected_event_labels":sorted(chosen),"rejected_events":rejected_events,
            "time_seconds":times.tolist(),"channels":processed.channels,"events_used":len(events_used),
            "rejected_by_reason":reason_counts,"groups":{}})
    for label,epochs in grouped.items():
        result["groups"][label]={"accepted_epochs":len(epochs),"rejected_epochs":rejected[label],
            "channels":{name:np.mean(np.stack(epochs)[:,index,:],axis=0).tolist() for index,name in enumerate(processed.channels)} if epochs else {}}
    if not events:
        result["message"]="未找到已关联的事件时间；请先关联事件后重新分析。"
    elif not grouped or all(len(group)==0 for group in grouped.values()):
        result["status"]="no_usable_epochs";result["message"]="当前事件标签没有通过坏段阈值的有效分段。"
    else:
        result["message"]="事件分段、基线校正与峰峰值坏段拒绝已完成。"
    if progress: progress(88,"erp","事件分段、基线校正和坏段拒绝已完成。")
    return processed,result


def _apply_ica(processed, bad, low_hz, high_hz, ica_exclude, events_used, epoch_tmin, epoch_tmax, progress):
    import mne
    if progress: progress(62,"ica","重参考完成，正在拟合 ICA 并应用人工排除成分。")
    good_channels=[name for name in processed.channels if name not in bad]
    if len(good_channels)<3: raise EEGError("ICA 至少需要 3 个未标记坏导的 EEG 通道")
    ica_highpass=max(1.0,float(low_hz or 1.0))
    if ica_highpass>=processed.sampling_rate/2: raise EEGError("采样率过低，无法使用至少 1 Hz 高通拟合 ICA")
    ica_fit_info=mne.create_info(ch_names=processed.channels,sfreq=processed.sampling_rate,ch_types=["eeg"]*len(processed.channels),verbose="ERROR")
    ica_fit_raw=mne.io.RawArray(processed.data.copy(),ica_fit_info,verbose="ERROR")
    if processed.channel_positions:
        fit_montage=mne.channels.make_dig_montage(ch_pos={name:np.asarray(pos,dtype=float) for name,pos in processed.channel_positions.items()})
        ica_fit_raw.set_montage(fit_montage,match_case=False,on_missing="ignore",verbose="ERROR")
    ica_fit_raw.filter(l_freq=ica_highpass,h_freq=high_hz,verbose="ERROR")
    # A cumulative-variance threshold can collapse ICA to one component when a
    # single channel dominates variance. Let MNE use the non-zero data rank.
    ica_method="infomax";ica_model=mne.preprocessing.ICA(n_components=None,method=ica_method,
                                     fit_params={"extended":True},max_iter=512,rng=97)
    ica_model.fit(ica_fit_raw,picks=good_channels,verbose="ERROR")
    component_maps=ica_model.get_components();sources=ica_model.get_sources(ica_fit_raw).get_data()
    component_variance=np.var(sources,axis=1);variance_total=float(component_variance.sum()) or 1.0
    excluded=sorted({int(index) for index in (ica_exclude or []) if 0<=int(index)<component_maps.shape[1]})
    ica_clean_info=mne.create_info(ch_names=processed.channels,sfreq=processed.sampling_rate,ch_types=["eeg"]*len(processed.channels),verbose="ERROR")
    ica_clean_raw=mne.io.RawArray(processed.data.copy(),ica_clean_info,verbose="ERROR")
    if processed.channel_positions:
        clean_montage=mne.channels.make_dig_montage(ch_pos={name:np.asarray(pos,dtype=float) for name,pos in processed.channel_positions.items()})
        ica_clean_raw.set_montage(clean_montage,match_case=False,on_missing="ignore",verbose="ERROR")
    ica_model.apply(ica_clean_raw,exclude=excluded,verbose="ERROR")
    map_channels=list(ica_model.ch_names);components=[];topomap_positions={}
    # Use MNE's own sphere fit and azimuthal-equidistant projection so sensor
    # dots share the same standard topomap coordinates as MNE EEG figures.
    try:
        eeg_layout=mne.channels.make_eeg_layout(ica_fit_raw.info,exclude=[])
        for layout_index,channel_name in enumerate(eeg_layout.names):
            left,bottom,width,height=map(float,eeg_layout.pos[layout_index])
            topomap_positions[channel_name]=[left+width/2,bottom+height/2]
    except Exception:
        # Analysis remains usable when the montage cannot produce a valid map;
        # the UI will explain that standardized sensor locations are unavailable.
        topomap_positions={}
    activity_indices=[]
    for event in events_used:
        center=int(event.get("sample_index",round(float(event["onset_seconds"])*processed.sampling_rate)))
        lo=center+int(round(epoch_tmin*processed.sampling_rate));hi=center+int(round(epoch_tmax*processed.sampling_rate))+1
        if lo>=0 and hi<=sources.shape[1]: activity_indices.append((lo,hi))
    activity_times=np.linspace(epoch_tmin,epoch_tmax,80).tolist() if epoch_tmax>epoch_tmin else []
    from scipy.signal import welch
    for component_index in range(component_maps.shape[1]):
        source=sources[component_index]
        frequencies,power=welch(source,fs=processed.sampling_rate,nperseg=min(len(source),2048))
        step=max(1,int(np.ceil(len(frequencies)/160)))
        components.append({"index":component_index,"variance_percent":100.0*float(component_variance[component_index])/variance_total,
            "weights":[{"channel":name,"value":float(component_maps[row,component_index]),
                         "position":processed.channel_positions.get(name),
                         "topomap_position":topomap_positions.get(name)} for row,name in enumerate(map_channels)],
            "activity_times_seconds":activity_times,"activity_epochs":[np.interp(np.linspace(0,hi-lo-1,80),np.arange(hi-lo),source[lo:hi]).tolist() for lo,hi in activity_indices[:100]],
            "psd":{"frequencies_hz":frequencies[::step].tolist(),"power":power[::step].tolist()}})
    ica_report={"method":ica_method,"fit_highpass_hz":ica_highpass,"component_count":len(components),
        "fit_channels":map_channels,"excluded_components":excluded,"iterations":int(ica_model.n_iter_),
        "maps_available":sum(1 for name in map_channels if topomap_positions.get(name))>=3,
        "topomap_projection":"MNE make_eeg_layout" if sum(1 for name in map_channels if topomap_positions.get(name))>=3 else None,
        "components":components}
    clean_data=ica_clean_raw.get_data()
    cleaned=_derive(processed,clean_data,"ica",{"method":ica_method,"fit_highpass_hz":ica_highpass,
        "fit_channels":map_channels,"excluded_components":excluded,"n_components":len(components),"iterations":int(ica_model.n_iter_)})

    summary={"method":ica_method,"fit_highpass_hz":ica_highpass,"components":len(components),
             "excluded_components":excluded,"iterations":int(ica_model.n_iter_)}
    return cleaned,ica_report,summary
