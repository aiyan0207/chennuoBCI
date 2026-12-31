"""Snapshot stage capture and permission-scoped report figures."""
from io import BytesIO
import numpy as np
from scipy.signal import welch, resample_poly
from scipy.integrate import trapezoid


def total_power_40(spectrum):
    f = np.asarray(spectrum["frequencies_hz"])
    if not f.size or f[-1] < 40:
        return None
    m = f <= 40
    return float(trapezoid(np.asarray(spectrum["psd"])[m], f[m]))


def _window(rec, channel, events):
    fs = rec.sampling_rate
    first = min((e["onset_seconds"] for e in events if "onset_seconds" in e), default=0)
    start = min(max(0, round((first-1)*fs)), max(0, rec.data.shape[1]-1))
    n = min(round(10*fs), rec.data.shape[1]-start)
    step = max(1, int(np.ceil(n/1500)))
    names = sorted(rec.channels, key=lambda c: c != channel)[:8]
    return dict(start=start, count=n, step=step, rate=fs, channels=names,
                times_seconds=((start+np.arange(0,n,step))/fs).tolist(),
                units=dict(zip(rec.channels,rec.units)))


def _stage(data, name, rec, executed, spectrum=False):
    w = data["window"]
    stage = dict(executed=bool(executed), waveform={})
    data["stages"][name] = stage
    for ch in w["channels"][:8 if name == "raw" else 2]:
        y = rec.data[rec.channels.index(ch),w["start"]:w["start"]+w["count"]]
        stage["waveform"][ch] = resample_poly(y,1,w["step"]).tolist()
        if spectrum and len(y)>=4:
            size = min(len(y), round(2*w["rate"]))
            f,p = welch(y, fs=w["rate"], nperseg=size, noverlap=size//2)
            keep = np.flatnonzero(f<=40)
            idx = keep[np.linspace(0,len(keep)-1,min(len(keep),64),dtype=int)]
            entry = data.setdefault("stage_psd",{}).setdefault(name,dict(
                frequencies_hz=f[idx].tolist(), nperseg=size, window="hann", noverlap=size//2))
            entry[ch] = p[idx].tolist()


def legacy_raw(rec, channel):
    data = dict(window=_window(rec,channel,rec.embedded_events or []), stages={}, legacy=True)
    _stage(data,"raw",rec,True)
    return data


def capture_stages(data, grants, channel, events, rec, repaired, filtered, referenced, preprocessing):
    data.update(window=_window(rec,channel,events), stages={})
    if "processing.read" in grants:
        _stage(data,"raw",rec,True)
    if "recording.read" in grants:
        data["positions"] = repaired.channel_positions
    if "processing.filter" in grants:
        spec = "analysis.psd" in grants
        _stage(data,"repaired",repaired,preprocessing["interpolated_channels"],spec)
        _stage(data,"filtered",filtered,True,spec)
    if "processing.reference" in grants or "processing.ica" in grants:
        _stage(data,"referenced",referenced,preprocessing["reference"]!="recorded")


def capture_final(data, grants, rec, ica):
    excluded = (ica or {}).get("excluded_components",[])
    if "processing.read" in grants:
        _stage(data,"cleaned",rec,excluded)
    if ica and "processing.ica" in grants:
        data["ica_components"] = []
        for item in sorted(ica["components"],key=lambda c:c["index"] in excluded)[:8]:
            row = {k:v for k,v in item.items() if k!="activity_epochs"}
            if item["activity_epochs"]:
                row["activity_mean"] = np.mean(item["activity_epochs"],axis=0).tolist()
            data["ica_components"].append(row)


def erp_peaks(result):
    ev = result.get("event_related",{})
    ch = result.get("selected_channel")
    t = np.asarray(ev.get("time_seconds",[]))*1000
    indices = np.flatnonzero(t>=0)
    for label, group in ev.get("groups",{}).items():
        y = np.asarray(group.get("channels",{}).get(ch,[]))
        if len(y)!=len(t) or not indices.size:
            continue
        for kind,func in [("正峰",np.argmax),("负峰",np.argmin)]:
            i = indices[func(y[indices])]
            yield dict(label=label,channel=ch,peak_type=kind,amplitude=float(y[i]),
                       latency_ms=float(t[i]),window_ms=f"0–{t[-1]:g}")


def _map(ax, positions, values=None, labels=False):
    from matplotlib.patches import Circle
    names = [c for c in positions if positions[c] is not None and (values is None or c in values)]
    if not names or (values is not None and len(names)<3):
        raise ValueError("缺少坐标")
    pts = np.asarray([positions[c][:2] for c in names],float)
    pts -= (pts.max(0)+pts.min(0))/2
    pts /= max(np.linalg.norm(pts,axis=1).max(),1e-10)/.91
    ring = Circle((0,0),1,fill=False,color="#24233c")
    ax.add_patch(ring)
    if values is not None:
        from scipy.interpolate import griddata
        z = np.array([values[c] for c in names])
        x,y = np.mgrid[-1:1:120j,-1:1:120j]
        if np.linalg.matrix_rank(pts-pts.mean(0))<2:
            raise ValueError("坐标不足")
        a = griddata(pts,z,(x,y),method="linear")
        a = np.where(np.isnan(a),griddata(pts,z,(x,y),method="nearest"),a)
        im = ax.imshow(a.T,extent=(-1,1,-1,1),origin="lower",cmap="turbo")
        im.set_clip_path(ring)
        ax.figure.colorbar(im, ax=ax,shrink=.75)
    ax.scatter(*pts.T,s=8,c="#171333")
    for c,xy in zip(names,pts):
        if labels:
            ax.annotate(c,xy,xytext=(2,2),textcoords="offset points",fontsize=7)
    ax.plot([-.09,0,.09],[1,1.13,1],color="#24233c")
    ax.set(xlim=(-1.2,1.2),ylim=(-1.1,1.2),aspect="equal")
    ax.axis("off")

def build_charts(result, grants, sections):
    from .report_pdf import _font, _pdf_lock
    from matplotlib.figure import Figure
    from matplotlib import rc_context
    data = result.get("chart_data") or {}
    w = data.get("window",{})
    stages = data.get("stages",{})
    event = result.get("event_related",{})
    prep = result.get("preprocessing",{})
    ch = result.get("selected_channel")
    metadata = result.get("source_metadata",{})
    positions = data.get("positions") or metadata.get("channel_positions",{})
    units = dict(zip(metadata.get("channels",[]),metadata.get("units",[])))
    unit = units.get(ch,"")
    output = []

    def add(section, codes, key, name, draw, *, index=0, label="", skip=None, rows=1, cols=1):
        if section not in sections or not set(codes.split()) <= set(grants):
            return
        files = {}
        entry = dict(id=key,name=name,section=section,group=section,permission=codes,variant=f"c{index}",
                     variant_label=label,available=False,reason_code="",reason="",files=files,
                     formats=[],width=1200,height=540)
        output.append(entry)
        if skip:
            entry.update(reason_code=skip[0],reason=skip[1])
            return
        with _pdf_lock, rc_context({"svg.fonttype":"path","text.parse_math":False}):
            fig = Figure(figsize=(8,3.6),dpi=150)
            fig.subplots_adjust(left=.11,right=.95,bottom=.23,top=.83,hspace=.75,wspace=.42)
            try:
                draw(fig.subplots(rows,cols,squeeze=False).ravel())
                font = _font()
                fig.suptitle(name+" "+label,fontproperties=font,fontsize=12)
                fig.text(.05,.02,result.get("report_caption","")[:104],fontproperties=font,fontsize=7)
                for ax in fig.axes:
                    for txt in [ax.title,ax.xaxis.label,ax.yaxis.label,*ax.texts,
                                *ax.get_xticklabels(),*ax.get_yticklabels()]:
                        size = txt.get_fontsize()
                        txt.set_fontproperties(font)
                        txt.set_fontsize(min(9,size))
                for fmt in ("png","svg"):
                    buf = BytesIO()
                    fig.savefig(buf,format=fmt,dpi=150)
                    if buf.tell()<=5*1024**2:
                        files[fmt] = buf.getvalue()
                entry.update(available=bool(files),formats=list(files))
                if not files:
                    entry.update(reason_code="format_too_large",reason="图表超出文件大小限制")
            except (KeyError, ValueError, IndexError, TypeError, ZeroDivisionError):
                entry.update(reason_code="chart_data_insufficient",reason="绘图数据不足")
            finally:
                fig.clear()

    def waveform(axes, names, spectrum=False):
        for stage,title in names:
            axes[0].plot(w["times_seconds"],stages[stage]["waveform"][ch],lw=.75,label=title)
            if spectrum:
                sp = data["stage_psd"][stage]
                axes[1].plot(sp["frequencies_hz"],sp[ch],lw=.8,label=title)
                axes[1].set(xlabel="Hz",ylabel=unit+"²/Hz")
        axes[0].legend(fontsize=7)
        axes[0].set(xlabel="s",ylabel=f"{ch} ({unit})")

    def raw(axes):
        ax = axes[0]
        channels = stages["raw"]["waveform"]
        step = max(1e-12,max(np.ptp(y) for y in channels.values()))*1.1
        for i,y in enumerate(channels.values()):
            ax.plot(w["times_seconds"],np.asarray(y)-i*step,lw=.6)
        ax.set_yticks(-np.arange(len(channels))*step,list(channels))
        ax.set_xlabel("s")

    missing = ("legacy_snapshot","历史快照未保存阶段数据") if not stages or data.get("legacy") else None
    off = ("stage_not_executed","本次未执行该处理步骤")
    ref_off = off if prep.get("reference")=="recorded" else None
    ica_off = off if not event.get("ica") else (None if event["ica"].get("excluded_components") else
        ("components_not_excluded","未排除独立成分"))
    add("preprocessing","processing.read","raw_waveform","原始波形（未滤波）",raw,
        skip=None if "raw" in stages else ("file_missing","缺少原始波形"))
    add("preprocessing","processing.read","overall_comparison","预处理前后",
        lambda a:waveform(a,[("raw","Raw"),("cleaned","Final")]),skip=missing)
    add("preprocessing","processing.filter analysis.psd","filter_comparison","滤波前后波形与功率谱",
        lambda a:waveform(a,[("repaired","Before"),("filtered","After")],True),rows=2,skip=missing)
    add("preprocessing","processing.reference","reref_waveform","重参考后波形",
        lambda a:waveform(a,[("referenced","Referenced")]),skip=missing or ref_off)
    add("preprocessing","processing.reference","reref_comparison","重参考前后",
        lambda a:waveform(a,[("filtered","Before"),("referenced","After")]),skip=missing or ref_off)
    add("ica","processing.ica","ica_comparison","ICA 去除前后",
        lambda a:waveform(a,[("referenced","Before"),("cleaned","After")]),skip=missing or ica_off)
    nopos = None if positions else ("no_electrode_coordinates","缺少电极坐标")
    add("basic","recording.read","electrode_map","电极位置",lambda a:_map(a[0],positions,labels=True),skip=nopos)
    def bad(axes):
        names = {c:("×" if c in prep["marked_bad_channels"] else "")+c for c in positions}
        _map(axes[0],{names[c]:v for c,v in positions.items()},labels=True)
    add("quality","quality.read recording.read","bad_channel_map","坏导定位（× 表示标记坏导）",bad,skip=nopos)

    items = result.get("channel_bandpower",[])
    def curves(axes, series):
        ax = axes[0]
        for row in series:
            f = np.asarray(row["frequencies_hz"])
            ax.plot(f[f<=40],np.asarray(row["psd"])[f<=40],label=row["channel"],lw=.8)
        if not ax.lines:
            raise ValueError()
        ax.set(xlabel="Hz",ylabel=series[0]["unit"])
        if len(series)<10:
            ax.legend(fontsize=7)
    add("psd","analysis.psd","psd_curve","功率谱密度",lambda a:curves(a,[result["spectrum"]]))
    add("psd","analysis.psd","psd_overlay","多通道功率谱密度",lambda a:curves(a,items))
    bands = list(result.get("bandpower",{}).get("bands",{}))
    def bars(axes,relative=False):
        if not bands or not items:
            raise ValueError()
        ax = axes[0]
        ix = np.arange(len(items))
        for i,b in enumerate(bands):
            values = [r["bands"][b]["power"] for r in items]
            if relative:
                values = [v*100/data["total_power_40"][r["channel"]] for r,v in zip(items,values)]
            ax.bar(ix+i*.8/len(bands),values,.8/len(bands),label=b)
        ax.set_xticks(ix+.3,[r["channel"] for r in items],rotation=70,fontsize=6)
        ax.set_ylabel("% (0–40 Hz)" if relative else unit+"²")
        ax.legend(fontsize=7)
    add("bandpower","analysis.bandpower","bandpower_bar","频带功率",bars)
    add("bandpower","analysis.bandpower","bandpower_relative","相对频带功率",lambda a:bars(a,True))
    for i,b in enumerate(bands):
        add("topomap","analysis.bandpower recording.read","bandpower_topomap","频带功率头皮分布 "+unit+"²",
            lambda a:_map(a[0],positions,{r["channel"]:r["bands"][b]["power"] for r in items}),
            index=i,label=b,skip=nopos)

    groups = event.get("groups",{})
    noevents = None if groups else ("no_events","没有匹配事件")
    def counts(axes):
        ax = axes[0]
        ix = np.arange(len(groups))
        for i,key in enumerate(["accepted_epochs","rejected_epochs"]):
            ax.bar(ix+i*.4,[g[key] for g in groups.values()],.4,label=key)
        ax.set_xticks(ix+.2,list(groups))
        ax.legend(fontsize=7)
    def erp(axes,labels,binned=False):
        ax = axes[0]
        t = np.asarray(event["time_seconds"])*1000
        for label in labels:
            y = np.asarray(groups[label]["channels"].get(ch,[]))
            if not len(y):
                continue
            if binned:
                bins = np.floor((t-t[0])/50).astype(int)
                ax.plot(t[0]+50*np.unique(bins)+25,[y[bins==j].mean() for j in np.unique(bins)],label=label)
            else:
                ax.plot(t,y,lw=.9,label=label)
        if not ax.lines:
            raise ValueError()
        ax.axvline(0,color="gray",lw=.6)
        ax.set(xlabel="ms",ylabel=f"{ch} ({unit})")
        ax.legend(prop=_font())
    add("erp","analysis.erp","event_counts","事件保留与拒绝",counts,skip=noevents)
    add("erp","analysis.erp","erp_binned","ERP 分箱均值（50 ms）",lambda a:erp(a,groups,True),skip=noevents)
    add("erp","analysis.erp","erp_compare","ERP 条件对比",lambda a:erp(a,groups),skip=noevents)
    for i,label in enumerate(groups):
        add("erp","analysis.erp","erp_waveform","ERP 波形",lambda a:erp(a,[label]),label=label,index=i)

    components = data.get("ica_components",[])
    def component_grid(axes,key):
        for ax in axes[len(components):]:
            ax.axis("off")
        for ax,c in zip(axes,components):
            ax.set_title(f"IC {c['index']+1}  {c['variance_percent']:.2f}%")
            if key=="ica_topomap":
                _map(ax,{p["channel"]:p["topomap_position"] for p in c["weights"]},
                     {p["channel"]:p["value"] for p in c["weights"]})
            elif key=="ica_activity":
                ax.plot(c["activity_times_seconds"],c["activity_mean"],lw=.8)
            else:
                ax.semilogy(c["psd"]["frequencies_hz"],c["psd"]["power"],lw=.8)
                ax.set_xlim(0,40)
    for key,title in [("ica_topomap","ICA 成分分布"),("ica_activity","ICA 平均活动（秒）"),("ica_psd","ICA 功率谱（Hz）")]:
        add("ica","processing.ica",key,title,lambda a:component_grid(a,key),rows=2,cols=4,
            skip=None if components else missing or off)
    return output

