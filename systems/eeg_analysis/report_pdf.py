"""按分析完成时的快照排版，导出时不重新读取 EEG 或计算频谱。"""
from datetime import datetime, timezone
from io import BytesIO
from threading import Lock
from textwrap import wrap

import numpy as np
from matplotlib import font_manager
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure


_pdf_lock = Lock()  # Matplotlib 字体和渲染缓存不能并发写入
_ink = "#251643"
_purple = "#6736d8"
_gray = "#645e76"


def _font():
    for name in ("SimHei", "Microsoft YaHei", "Noto Sans CJK SC", "Source Han Sans SC", "PingFang SC"):
        try:
            return font_manager.FontProperties(fname=font_manager.findfont(name, fallback_to_default=False))
        except ValueError:
            continue
    raise RuntimeError("生成报告需要中文字体，请安装黑体或思源黑体")


def render_pdf(row, result):
    with _pdf_lock, BytesIO() as buf:
        with PdfPages(buf, metadata={"Title": "脑电预处理与分析报告"}) as pdf:
            _write(pdf, row, result)
        return buf.getvalue()


def _write(pdf, row, result):
    font = _font()
    meta, pre, erp = (result[k] for k in ("source_metadata", "preprocessing", "event_related"))
    spec, quality = result.get("spectrum"), result.get("quality")
    channel = spec["channel"] if spec else result.get("selected_channel", meta["channels"][0])
    unit = meta["units"][meta["channels"].index(channel)]
    page = 0

    def label(x, y, value, size=10, color=_ink, align="left"):
        fig.text(x, y, str(value), fontsize=size, color=color, ha=align,
                 fontproperties=font, parse_math=False, va="center")

    def start(title):
        nonlocal fig, page
        page += 1
        fig = Figure(figsize=(8.27, 11.69))
        label(.075, .95, "EEG LAB   /   脑电预处理与分析报告", 11, _purple)
        label(.925, .95, "模拟数据" if meta.get("simulated") else "科研与工程用途", 10, _gray, "right")
        label(.075, .895, title, 19)
        label(.075, .045, "模板 1.0   /   任务 " + row["job_id"], 8, _gray)
        label(.925, .045, f"第 {page} 页", 9, _purple, "right")

    def save():
        pdf.savefig(fig)
        fig.clear()

    def details(title, rows):
        start(title)
        y = .833
        for key, value in rows:
            for i, line in enumerate(wrap(str(value), width=35) or ["未提供"]):
                if y < .095:
                    save()
                    start(title + "（续）")
                    y = .833
                label(.075, y, key if not i else "", 10, _gray)
                label(.32, y, line)
                y -= .027
            y -= .009
        save()

    fig = None
    filt = next(step["parameters"] for step in result["provenance"] if step.get("step") == "filter")
    ica = pre.get("ica")
    refs = {"average": "平均参考", "recorded": "保留采集参考", "linked_mastoids": "双乳突参考"}
    names = lambda values: "、".join(values) or "无"
    hz = lambda key: f"{filt[key]} Hz" if filt[key] is not None else "关闭"
    finished = datetime.fromtimestamp(row["finished_at"], timezone.utc)
    details("记录与处理参数", [
        ("数据文件", row["name"]), ("记录编号", row["file_id"]),
        ("完成时间", finished.strftime("%Y-%m-%d %H:%M:%S UTC")),
        ("处理版本", row["derived_version"]),
        ("采样率 / 时长", f"{meta['sampling_rate_hz']} Hz / {meta['duration_seconds']:.3f} 秒"),
        ("通道及单位", names([f"{c} ({u})" for c, u in zip(meta["channels"], meta["units"])])),
        ("电极布局", pre["layout"]), ("插值通道", names(pre["interpolated_channels"])),
        ("高通 / 低通 / 陷波", " / ".join(map(hz, ("low_hz", "high_hz", "notch_hz")))),
        ("滤波阶数 / 相位", f"{filt['order']} / {filt['phase']}"),
        ("重参考", refs.get(pre["reference"], pre["reference"]) + " " + "、".join(pre["reference_channels"])),
        *([("独立成分分析", f"{ica['method']} · {ica['components']} 个成分 · 拟合高通 {ica['fit_highpass_hz']} Hz"),
        ("排除成分", names([f"IC {i+1}" for i in ica["excluded_components"]]))] if ica else []),
        ("源文件 SHA-256", meta.get("checksum_sha256") or "未提供"),
    ])
    labels = dict(completeness="数据完整性", flat_channels="平直通道", extreme_amplitude="极端幅值",
                  amplitude_outliers="幅值离群", line_noise="工频干扰", high_frequency_noise="高频噪声")
    rows = []
    if quality:
        rows = [("初筛评分", f"{quality['score']} / 100，已评估权重 {quality['coverage_percent']}%"),
                ("规则版本", quality["config_version"])]
        for item in quality["items"]:
            score = item["score"]
            value = f"{score:.2f} 分" if score is not None else "无法评估 · " + item["reason"]
            rows.append((labels.get(item["id"], item["id"]), value))
        rows.append(("评分说明", quality["interpretation"]))
    if "groups" in erp:
        rows.extend([("事件偏移", erp.get("offset_seconds", "未记录")),
                     ("分段 / 基线（秒）", f"{erp['epoch_seconds']} / {erp['baseline_seconds']}"),
                     ("峰峰值拒绝阈值", f"{erp['rejection_peak_to_peak']} {erp['rejection_unit']}"),
                     ("事件分段", erp.get("message") or "未提供")])
        for name, group in erp["groups"].items():
            rows.append(("事件条件", f"{name} · 保留 {group['accepted_epochs']}，拒绝 {group['rejected_epochs']}"))
    if rows:
        details("原始数据质量与事件分段", rows)

    def plot(y, x, values, xlabel, ylabel):
        ax = fig.add_axes([.17, y, .72, .235])
        ax.plot(x, values, lw=1, color=_purple)
        ax.set_xlabel(xlabel, fontproperties=font)
        ax.set_ylabel(ylabel, fontproperties=font, parse_math=False)
        ax.grid(color="#eae6f2")
        ax.spines[["top", "right"]].set_visible(False)
        ax.tick_params(labelsize=8)
        ax.margins(x=0)
        return ax

    panels = 0
    if spec:
        start("预处理后信号分析")
        label(.075, .83, f"功率谱密度  /  {channel[:20]}    Welch · {spec['window_seconds']} 秒窗 · 重叠 {spec['overlap']:.0%}")
        freq = np.asarray(spec["frequencies_hz"])
        keep = freq <= 40
        plot(.535, freq[keep], np.asarray(spec["psd"])[keep], "频率 (Hz)", spec["unit"])
        panels += 1
    for name, group in erp.get("groups", {}).items():
        if not group["accepted_epochs"]:
            continue
        if panels % 2 == 0:
            if panels:
                save()
            start("事件相关电位（ERP）")
        top = .43 if panels % 2 else .83
        label(.075, top, f"ERP  /  {channel[:20]} · {name[:18]} · {group['accepted_epochs']} 个试次")
        ax = plot(top-.295, np.asarray(erp["time_seconds"])*1000, group["channels"][channel],
                  "相对事件时间 (ms)", unit)
        ax.axvline(0, color=_gray, lw=.7, ls="--")
        panels += 1
    if panels:
        save()

    items = [item for item in result.get("channel_bandpower", []) if "bands" in item]
    if not items:
        return
    bands = list(items[0]["bands"])
    for offset in range(0, len(items), 25):
        start("各通道频带功率")
        for x, name in zip((.075, .29, .47, .65, .83), ["通道"] + bands):
            label(x, .826, name, 11, _purple)
            if name in bands:
                lo, hi = items[0]["bands"][name]["range_hz"]
                label(x, .803, f"{lo}–{hi} Hz", 9, _gray)
        for i, item in enumerate(items[offset:offset+25]):
            y = .767 - .027*i
            name = item["channel"]
            u = meta["units"][meta["channels"].index(name)]
            label(.075, y, f"{name[:12]} ({u}²)", 8)
            for x, band in zip((.29, .47, .65, .83), bands):
                power = item["bands"][band]["power"]
                label(x, y, "无法计算" if power is None else f"{power:.5g}", 9)
        save()
