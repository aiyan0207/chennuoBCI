"""Descriptive research checks. No calibrated pass score or automatic rejection."""
import numpy as np
from scipy.signal import welch
from .core import quality_report, VOLTAGE_TO_UV

RULE = "research-4.1"


def measure(rec):
    q = quality_report(rec)
    complete, flat = q["items"][:2]
    fs = rec.sampling_rate
    header = next((step for step in rec.provenance if "lowpass" in step), {})
    upper = min(fs/2, header.get("lowpass") or fs/2)
    lower = header.get("highpass") or 0
    warnings = list(rec.metadata()["read_warnings"])
    metrics = []

    def add(key,label,value,unit,reason,flag=False):
        metrics.append(dict(id=key,label=label,value=value,unit=unit,reason=reason,
                            status="unknown" if value is None else "review" if flag else "measured"))

    finite = complete["metric"]["finite_fraction"]
    add("complete","有限样本占比",round(finite*100,5),"%","按实际读取样本统计，文件外的缺失时长未知",finite<1)
    add("flat","平直区间",flat["interval_count"] if flat["score"] is not None else None,"段",
        flat.get("reason","连续相等至少 2 秒，局部平直不代表整导失效"),flat["interval_count"]>0)
    if flat["intervals_truncated"]:
        warnings.append("平直区间超过 1000 段，试次估计需人工复核")
    peaks = {}
    ratios = {}
    hf = []
    drift = []
    n = round(fs*2)
    for channel,unit,x in zip(rec.channels,rec.units,rec.data):
        if rec.voltage_units_confirmed:
            peaks[channel] = float(np.ptp(x))*VOLTAGE_TO_UV[unit.strip().lower()]
        if n<8 or len(x)<n or channel in flat["channels"]:
            continue
        f,p = welch(x,fs=fs,nperseg=n,noverlap=n//2)
        for hz in (50,60):
            if upper<=hz+3 or lower>=hz-3:
                continue
            dist = np.abs(f-hz)
            noise = np.median(p[(dist>=1.5)&(dist<=3)])
            if noise>0 and p.max()>0:
                power = p[dist<=.5].max()
                if power < p.max()*1e-12:
                    continue
                ratios.setdefault(hz,[]).append(float(10*np.log10(max(power,1e-30)/max(noise,1e-30))))
        if upper>45 and lower<=1:
            total = p[(f>=1)&(f<=45)].sum()
            if total>0:
                hf.append(float(p[(f>=30)&(f<=45)].sum()/total*100))
        if lower<=.5 and upper>4:
            total = p[(f>=.5)&(f<=4)].sum()
            if total>0:
                drift.append(float(p[(f>=.5)&(f<1)].sum()/total*100))
    add("peak","最大峰峰值",round(max(peaks.values()),4) if peaks else None,"µV",
        ("全程极差最大通道 "+max(peaks,key=peaks.get)+"，绝对阈值未校准") if peaks else "电压单位未确认")
    median = np.median(list(peaks.values())) if peaks else 0
    outliers = [k for k,v in peaks.items() if median>0 and v>5*median]
    add("outlier","大幅值线索",len(outliers) if median>0 and len(peaks)>=3 else None,"导",
        "峰峰值超过跨导中位数 5 倍，仅提示复核 "+ "、".join(outliers) if median>0 and len(peaks)>=3 else "有效通道或幅值不足",bool(outliers))
    levels = {k:round(float(np.median(v)),2) for k,v in ratios.items()}
    for hz in (50,60):
        add("line"+str(hz),str(hz)+" Hz 工频峰",levels.get(hz),"dB",
            "相对邻频背景的跨导中位数，≥10 dB 提示复核" if hz in levels else "带宽、时长或邻频能量不足",levels.get(hz,-1)>=10)
    add("hf","高频占比",round(float(np.median(hf)),2) if hf else None,"%",
        "30–45 / 1–45 Hz 跨导中位数" if hf else "带宽、时长或能量不足")
    add("drift","低频占比",round(float(np.median(drift)),2) if drift else None,"%",
        "0.5–<1 / 0.5–4 Hz 跨导中位数，仅作漂移线索" if drift else "带宽、时长或能量不足")
    hits = [hz for hz,v in levels.items() if v>=10]
    if len(hits)>1:
        warnings.append("多个工频候选，需核实采集环境")
    return dict(rule=RULE,metrics=metrics,score=None,score_visible=False,
                suppression_reason="规则未经校准，覆盖率表示可测项占比，不代表通过率",
                coverage_percent=round(100*sum(m["value"] is not None for m in metrics)/len(metrics),1),
                warnings=warnings,flat_intervals=flat["intervals"],flat_channels=flat["channels"],
                truncated=flat["intervals_truncated"],line_hz=hits[0] if len(hits)==1 else None,
                upper=upper,lower=lower,valid_range=[0,rec.duration],finite=finite,peaks=peaks,
                samples=rec.data.shape[1],units_confirmed=rec.voltage_units_confirmed)

