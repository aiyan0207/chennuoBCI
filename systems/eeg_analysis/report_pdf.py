"""按分析完成时的快照排版，导出时不重新读取 EEG 或计算频谱。"""
import json

from datetime import datetime, timezone
from io import BytesIO
from threading import Lock
from textwrap import wrap

import numpy as np
from matplotlib import font_manager, rc_context
from PIL import Image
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
        rows = [("初筛评分", (f"{quality['score']} / 100" if quality.get("score") is not None else "未校准，不显示总分")+f"，已评估权重 {quality['coverage_percent']}%"),
                ("规则版本", quality["config_version"])]
        for item in quality["items"]:
            score = item["score"]
            value = f"{score:.2f} 分" if score is not None else "无法评估 · " + item["reason"]
            rows.append((labels.get(item["id"], item["id"]), value))
        rows.append(("评分说明", quality["interpretation"]))
    if "groups" in erp:
        if result.get("event_context", {}).get("event_version_id"):
            rows.append(("事件版本", str(result["event_context"]["event_version_id"])))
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


def _field(report, key, default):
    value = report.get(key, report.get(key + "_json", default))
    return json.loads(value) if isinstance(value, str) else value


def _date(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M %z")
    return value or "—"


def _text(fig, font, x, y, value, size=10, color=_ink, **kwargs):
    fig.text(x, y, str(value), fontsize=size, color=color, va="center",
             fontproperties=font, parse_math=False, **kwargs)


def _footer(fig, font, report, page):
    cover = _field(report, "cover", {})
    template = cover.get("template_name") or report.get("template_name") or "内置科研版"
    version = cover.get("template_version") or report.get("template_version") or "1.0"
    number = report.get("report_no") or "预览版·未生成正式报告"
    _text(fig, font, .075, .045, f"{number}    /    {template[:26]} v{version}", 8, _gray)
    _text(fig, font, .925, .045, f"第 {page} 页", 9, _purple, ha="right")


class _ResearchPages:
    def __init__(self, pdf, report, result, grants):
        self.pdf = pdf
        self.report = report
        self.meta = result.get("source_metadata") or {}
        self.cover = _field(report, "cover", {})
        self.sections = set(_field(report, "sections", []))
        self.grants = grants
        self.font = _font()
        self.page = 0

    def text(self, *args, **kwargs):
        _text(self.fig, self.font, *args, **kwargs)

    def start(self, title):
        self.page += 1
        self.fig = Figure(figsize=(8.27, 11.69))
        self.text(.075, .945, "EEG LAB   /   脑电科研分析", 11, _purple)
        self.text(.925, .945, "模拟数据" if self.meta.get("simulated") else "科研与工程用途",
                  10, _gray, ha="right")
        self.text(.075, .886, title, 18)
        _footer(self.fig, self.font, self.report, self.page)

    def save(self):
        self.pdf.savefig(self.fig)
        self.fig.clear()

    def info(self, title, rows):
        self.start(title)
        y = .81
        for key, value in rows:
            value = "—" if value is None or value == "" else str(value)
            first = True
            for paragraph in value.splitlines():
                for line in wrap(paragraph, width=33) or [""]:
                    if y < .108:
                        self.save()
                        self.start(title + "（续）")
                        y = .81
                    if first:
                        self.text(.075, y, key, 10, _gray)
                        first = False
                    self.text(.32, y, line)
                    y -= .026
            y -= .007
        self.save()

    def front(self):
        c = self.cover
        self.start(c.get("report_type") or "脑电分析报告")
        for i, line in enumerate(wrap(c.get("title") or "脑电预处理与分析报告", 24)):
            self.text(.075, .805 - .039*i, line, 19, _purple)
        rows = [
            ("受试者编号", c.get("subject_code")),
            ("项目", c.get("project_name")), ("实验", c.get("experiment_name")),
            ("研究机构", c.get("institution")), ("分析人员", c.get("analyst")),
            ("生成时间", _date(c.get("generated_at") or self.report.get("created_at"))),
            ("算法版本", c.get("algorithm_version") or self.report.get("derived_version")),
        ]
        y = .61
        for label, value in rows:
            self.text(.075, y, label, 10, _gray)
            for line in wrap(str(value or "—"), 33):
                self.text(.32, y, line)
                y -= .026
            y -= .012
        self.text(.075, .114, "仅供科研与工程分析，不用于临床诊断", 12, _purple)
        self.save()
        notes = self.report.get("notes") or c.get("notes")
        if notes:
            self.info("研究人员备注", [("备注", notes)])

    def chapters(self, result, charts):
        m, c, g = self.meta, self.cover, self.grants
        pre = result.get("preprocessing") or {}
        erp = result.get("event_related") or {}
        quality = result.get("quality") or {}
        spec = result.get("spectrum") or {}
        chapters = [
            ("basic", "记录与实验信息", "recording.read"),
            ("quality", "数据质量评估", "quality.read"),
            ("preprocessing", "预处理过程", "processing.read"),
            ("ica", "独立成分分析", "processing.ica"),
            ("erp", "事件相关电位", "analysis.erp"),
            ("psd", "功率谱密度", "analysis.psd"),
            ("bandpower", "各通道频带功率", "analysis.bandpower"),
            ("topomap", "频带功率脑地形图", "analysis.bandpower"),
        ]
        for section, title, grant in chapters:
            if section not in self.sections or grant not in g:
                continue
            if section == "topomap" and "recording.read" not in g:
                continue
            rows = []
            if section == "basic":
                channels = m.get("channels", [])
                rows = [(label, c.get(key)) for label, key in (
                    ("年龄", "age"), ("性别", "sex"), ("分组", "group"), ("采集设备", "device"),
                    ("实验范式", "paradigm"), ("睁闭眼状态", "eyes_state"))]
                if "analysis.erp" in g and "erp" in self.sections:
                    rows.append(("事件类型", c.get("event_types")))
                rows.extend([("采集时间", m.get("recorded_at") or c.get("recorded_at")),
                             ("采样率 (Hz)", m.get("sampling_rate_hz")), ("时长 (秒)", m.get("duration_seconds")),
                             ("通道数", len(channels)), ("通道及单位", "、".join(
                                 f"{ch} ({u})" for ch, u in zip(channels, m.get("units", [])))),
                             ("电极布局", pre.get("layout")), ("源文件 SHA-256", m.get("checksum_sha256"))])
            elif section == "quality" and quality:
                rows = [("初筛评分", quality.get("score")), ("覆盖率 (%)", quality.get("coverage_percent")),
                        ("规则版本", quality.get("config_version")), ("评分说明", quality.get("interpretation"))]
                names = dict(completeness="数据完整性", flat_channels="平直通道", extreme_amplitude="极端幅值",
                             amplitude_outliers="幅值离群", line_noise="工频干扰", high_frequency_noise="高频噪声")
                for item in quality.get("items", []):
                    rows.append((names.get(item["id"], item["id"]), item["score"] if item["score"] is not None
                                 else item.get("reason") or "无法评估"))
            elif section == "preprocessing":
                rows.append(("插值通道", "、".join(pre.get("interpolated_channels", [])) or "无"))
                if "processing.filter" in g:
                    filt = next((step["parameters"] for step in result.get("provenance", [])
                                 if step.get("step") == "filter"), {})
                    if filt:
                        rows.extend([("高通 / 低通 / 陷波", " / ".join(
                            f"{filt[k]} Hz" if filt.get(k) is not None else "关闭"
                            for k in ("low_hz", "high_hz", "notch_hz"))),
                            ("阶数 / 相位", f"{filt.get('order')} / {filt.get('phase')}")])
                if "processing.reference" in g:
                    rows.extend([("重参考方式", pre.get("reference")),
                                 ("参考通道", "、".join(pre.get("reference_channels", [])))])
            elif section == "ica":
                ica = pre.get("ica") or erp.get("ica") or {}
                if ica:
                    rows = [("方法", ica.get("method")), ("成分数", ica.get("components")),
                            ("拟合高通 (Hz)", ica.get("fit_highpass_hz")),
                            ("排除成分", "、".join(f"IC {idx+1}" for idx in ica.get("excluded_components", [])) or "无")]
            elif section == "erp":
                context = result.get("event_context") or {}
                rows = [("事件版本", str(context.get("event_version_id") or "历史版本未知")),
                        ("筛选后事件数", context.get("selected_count", "未记录")),
                        ("已过滤事件数", context.get("filtered_count","未记录")),
                        ("外部或手动偏移 (秒)", context.get("external_offset_seconds",erp.get("offset_seconds"))),
                        ("分段 (秒)", erp.get("epoch_seconds")),
                        ("基线 (秒)", erp.get("baseline_seconds")), ("峰峰值拒绝阈值",
                         f"{erp.get('rejection_peak_to_peak', '—')} {erp.get('rejection_unit', '')}"),
                        ("事件分段", erp.get("message"))]
                for name, group in erp.get("groups", {}).items():
                    rows.append(("事件条件", f"{name} · 保留 {group['accepted_epochs']}，拒绝 {group['rejected_epochs']}"))
                from .report_charts import erp_peaks
                for peak in erp_peaks(result):
                    rows.append((peak["peak_type"], "{label} · {channel} · {amplitude:.4g} µV · "
                                 "{latency_ms:.4g} ms · 搜索窗 {window_ms} ms".format(**peak)))
            elif section == "psd" and spec:
                rows = [("分析通道", spec.get("channel")), ("单位", spec.get("unit")),
                        ("Welch 窗长 (秒)", spec.get("window_seconds")), ("重叠比例", spec.get("overlap"))]
            elif section == "bandpower":
                for item in result.get("channel_bandpower", []):
                    ch = item["channel"]
                    unit = dict(zip(m.get("channels", []), m.get("units", []))).get(ch)
                    for name, band in item.get("bands", {}).items():
                        power = band.get("power")
                        value = f"{power:.5g} {unit}²" if power is not None and unit else "无法计算或单位缺失"
                        rows.append((ch[:12], f"{name} · {band['range_hz']} Hz · {value}"))
            images = []
            for chart in charts:
                if chart.get("section") != section:
                    continue
                png = chart.get("files", {}).get("png")
                if chart.get("available") and png:
                    images.append((chart, png))
                else:
                    rows.append((chart["name"][:12], chart.get("reason") or "缺少图表数据"))
            if rows:
                self.info(title, rows)
            for offset in range(0, len(images), 2):
                self.start(title)
                for i, (chart, png) in enumerate(images[offset:offset+2]):
                    y = .83 - .39*i
                    self.text(.075, y, (chart["name"] + "  " + (chart.get("variant_label") or ""))[:42], 11, _purple)
                    ax = self.fig.add_axes([.075, y-.35, .85, .325])
                    with Image.open(BytesIO(png)) as image:
                        ax.imshow(image, interpolation="none")
                    ax.set_axis_off()
                self.save()


def render_research(report, result, grants, charts):
    with _pdf_lock, rc_context({"pdf.fonttype": 42}), BytesIO() as buf:
        with PdfPages(buf, metadata={"Title": "脑电科研分析报告"}) as pdf:
            pages = _ResearchPages(pdf, report, result, grants)
            pages.front()
            pages.chapters(result, charts)
        return buf.getvalue()


def _merge_pages(pdf_bytes, front=None, report=None):
    from pypdf import PdfReader, PdfWriter, Transformation

    writer = PdfWriter()
    if front:
        writer.append(PdfReader(BytesIO(front)))
    source = PdfReader(BytesIO(pdf_bytes))
    font = _font()
    if not source.pages:
        raise ValueError("PDF 缺少页面")
    for page in source.pages:
        if page.rotation:
            page.transfer_rotation_to_content()
        w, h = float(page.mediabox.width), float(page.mediabox.height)
        if not (1 <= w <= 14400 and 1 <= h <= 14400):
            raise ValueError("PDF 页面尺寸无效")
        fig = Figure(figsize=(w / 72, h / 72))
        if report is None:
            _text(fig, font, .5, .5, "仅供预览", min(w, h) / 9, _purple,
                  rotation=32, ha="center", alpha=.22)
        else:
            _footer(fig, font, report, len(writer.pages) + 1)
        overlay_buf = BytesIO()
        fig.savefig(overlay_buf, format="pdf", transparent=True)
        fig.clear()
        overlay = PdfReader(overlay_buf).pages[0]
        if report is not None:
            # Reserve a footer margin even when the uploaded template has none.
            framed = writer.add_blank_page(width=w, height=h)
            placement = Transformation().translate(-float(page.mediabox.left), -float(page.mediabox.bottom))
            framed.merge_transformed_page(page, placement.scale(.92).translate(.04*w, .08*h))
            framed.merge_page(overlay)
        else:
            page.merge_page(overlay)
            writer.add_page(page)
    with BytesIO() as output:
        writer.write(output)
        return output.getvalue()


def frame_custom(pdf_bytes, report, result, grants):
    with _pdf_lock, rc_context({"pdf.fonttype": 42}), BytesIO() as buf:
        with PdfPages(buf) as pdf:
            _ResearchPages(pdf, report, result, grants).front()
        return _merge_pages(pdf_bytes, front=buf.getvalue(), report=report)


def watermark_pdf(pdf_bytes):
    with _pdf_lock, rc_context({"pdf.fonttype": 42}):
        return _merge_pages(pdf_bytes)
