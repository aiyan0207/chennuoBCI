"""中文 EEG 报告模板（基于 MNE-Python 的 mne.Report）。

本模块只负责把已有的处理结果组织成报告，不执行滤波、坏导处理或统计分析。
MNE 的 Raw 数据以伏特保存；本模块根据 Recording.units 显式换算，不推断未知单位。

基本用法：
    from systems.eeg_analysis.core import load_recording, filter_recording
    from systems.eeg_analysis.report_template import build_chinese_report

    source = load_recording("recording.bdf")
    processed = filter_recording(source, low_hz=0.5, high_hz=45, notch_hz=50)
    build_chinese_report(
        processed,
        "output/eeg_report.html",
        quality={"质量评分": "待校准", "坏导": []},
        analysis={"功率谱密度": "已计算", "频带功率": "已计算"},
    )

epochs、evokeds、ica 是可选的 MNE 对象；仅当相应分析已经完成时再传入。
"""
from __future__ import annotations

import html
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from .core import Recording


_UNIT_TO_VOLT = {
    "v": 1.0,
    "mv": 1e-3,
    "uv": 1e-6,
    "µv": 1e-6,
    "μv": 1e-6,
}


def _display(value: Any) -> str:
    if value is None or (isinstance(value, str) and value == ""):
        return "未提供"
    if isinstance(value, np.ndarray):
        value = value.tolist()
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)
    if isinstance(value, (float, np.floating)):
        return f"{float(value):.6g}"
    return str(value)


def _table(title: str, rows: Sequence[tuple[str, Any]]) -> str:
    body = "".join(
        "<tr><th>{}</th><td>{}</td></tr>".format(
            html.escape(str(key)), html.escape(_display(value))
        )
        for key, value in rows
    )
    return (
        '<div class="eeg-report-block"><h3>{}</h3>'
        '<table class="eeg-report-table"><tbody>{}</tbody></table></div>'
    ).format(html.escape(title), body or "<tr><td>未提供</td></tr>")


def _recording_to_mne_raw(recording: Recording):
    """Create an MNE RawArray while explicitly converting each EEG channel to V."""
    import mne

    factors = []
    unsupported = []
    for channel, unit in zip(recording.channels, recording.units):
        key = str(unit).strip().lower().replace("μ", "μ")
        factor = _UNIT_TO_VOLT.get(key)
        if factor is None:
            unsupported.append(f"{channel}: {unit or '单位未知'}")
        factors.append(factor)
    if unsupported:
        raise ValueError("无法生成波形图，以下通道单位不受支持或未确认：" + "；".join(unsupported))

    data_volts = recording.data * np.asarray(factors, dtype=float)[:, None]
    info = mne.create_info(
        ch_names=list(recording.channels),
        sfreq=float(recording.sampling_rate),
        ch_types=["eeg"] * len(recording.channels),
    )
    raw = mne.io.RawArray(data_volts, info, verbose="ERROR")

    positions = {
        name: np.asarray(position, dtype=float)
        for name, position in recording.channel_positions.items()
        if name in recording.channels and len(position) == 3
    }
    if positions:
        montage = mne.channels.make_dig_montage(ch_pos=positions, coord_frame="head")
        raw.set_montage(montage, on_missing="ignore", verbose="ERROR")
    return raw


def build_chinese_report(
    recording: Recording,
    output_html: str | Path,
    *,
    quality: Mapping[str, Any] | None = None,
    analysis: Mapping[str, Any] | None = None,
    events: np.ndarray | None = None,
    event_id: Mapping[str, int] | None = None,
    epochs: Any | None = None,
    evokeds: Any | None = None,
    ica: Any | None = None,
    report_author: str | None = None,
) -> Path:
    """Build a Chinese MNE HTML report from an already processed Recording.

    Args:
        recording: 预处理后的数据。输入值和单位必须与 Recording.units 一致。
        output_html: 报告目标路径，扩展名建议使用 .html。
        quality: 已有质量检查结果；不会在报告函数内重新计算评分。
        analysis: 已有分析结果，例如 PSD、频带功率或 ERP 摘要。
        events: 可选的 MNE events 数组，形状为 (n_events, 3)。
        event_id: 事件名称到事件码的映射。
        epochs: 可选的 MNE Epochs，用于添加试次/分段视图。
        evokeds: 可选的 MNE Evoked 或 Evoked 列表，用于添加 ERP 图。
        ica: 可选的已拟合 MNE ICA 对象，用于添加成分属性图。
        report_author: 报告作者/操作者名称。

    Returns:
        保存后的 HTML 报告路径。
    """
    import mne

    destination = Path(output_html)
    if destination.suffix.lower() not in {".html", ".htm"}:
        raise ValueError("MNE Report 模板输出为 HTML，请使用 .html 文件扩展名")
    destination.parent.mkdir(parents=True, exist_ok=True)

    metadata = recording.metadata()
    generated_at = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    report = mne.Report(
        title="脑电预处理与分析报告",
        subject=recording.source or "未命名 EEG 记录",
        raw_psd=False,
    )
    report.add_custom_css(
        """
        body { font-family: "Microsoft YaHei", "Noto Sans CJK SC", sans-serif; }
        .eeg-report-block { margin: 12px 0 24px; }
        .eeg-report-table { width: 100%; border-collapse: collapse; }
        .eeg-report-table th, .eeg-report-table td {
          border-bottom: 1px solid #e8e3f0; padding: 9px 12px; text-align: left;
          vertical-align: top; white-space: pre-wrap; overflow-wrap: anywhere;
        }
        .eeg-report-table th { width: 24%; color: #51466b; background: #f8f6fb; }
        .eeg-report-note { padding: 12px 16px; background: #f8f6fb;
          border-left: 4px solid #8053f5; color: #504765; }
        """
    )

    overview = [
        ("数据文件", metadata.get("source")),
        ("分析版本", metadata.get("version")),
        ("采样率", f"{metadata.get('sampling_rate_hz')} Hz" if metadata.get("sampling_rate_hz") else None),
        ("通道数", len(recording.channels)),
        ("通道名称", "、".join(recording.channels)),
        ("数据单位", "、".join(sorted(set(recording.units)))),
        ("记录时长", f"{recording.duration:.3f} 秒"),
        ("参考方式", metadata.get("reference")),
        ("电极位置", metadata.get("montage")),
        ("事件标签", "、".join(metadata.get("annotation_labels") or []) or "未提供"),
        ("记录时间", metadata.get("recorded_at")),
        ("SHA-256", metadata.get("checksum_sha256")),
        ("报告生成时间", generated_at),
        ("处理结果标识", "示例/模拟数据" if recording.simulated else "实测数据"),
        ("报告作者", report_author),
    ]
    intro = (
        '<p class="eeg-report-note">本报告整理已生成的 EEG 处理与分析结果，'
        "不在导出阶段重新处理信号。用途为科研与工程分析，不用于临床诊断。</p>"
        + _table("数据与记录信息", overview)
    )
    report.add_html(intro, title="报告概览", section="报告概览")

    provenance = recording.provenance or []
    processing_rows = [(f"步骤 {index + 1}", item) for index, item in enumerate(provenance)]
    if not processing_rows:
        processing_rows = [("处理记录", "未提供")]
    report.add_html(
        _table("处理步骤与参数", processing_rows),
        title="处理流程与参数",
        section="处理流程与参数",
    )

    quality_rows = list((quality or {}).items()) or [("质量评估", "未提供")]
    report.add_html(
        _table("质量评估结果", quality_rows),
        title="质量评估",
        section="质量评估",
    )

    analysis_rows = list((analysis or {}).items()) or [("分析结果", "未提供")]
    report.add_html(
        _table("分析结果摘要", analysis_rows),
        title="分析结果摘要",
        section="分析结果",
    )

    try:
        raw = _recording_to_mne_raw(recording)
        report.add_raw(
            raw,
            title="预处理后 EEG 数据",
            psd=True,
            butterfly=False,
            scalings={"eeg": 20e-6},
        )
    except ValueError as exc:
        raw = None
        report.add_html(
            '<p class="eeg-report-note">{}</p>'.format(html.escape(str(exc))),
            title="波形图未生成",
            section="信号与图表",
        )

    if events is not None:
        report.add_events(
            events,
            title="事件分布",
            event_id=dict(event_id) if event_id is not None else None,
            sfreq=float(recording.sampling_rate),
        )
    if epochs is not None:
        report.add_epochs(epochs, title="事件分段与试次", psd=True)
    if evokeds is not None:
        evoked_list = evokeds if isinstance(evokeds, (list, tuple)) else [evokeds]
        evoked_titles = [
            f"ERP：{getattr(evoked, 'comment', None) or f'条件 {index + 1}'}"
            for index, evoked in enumerate(evoked_list)
        ]
        report.add_evokeds(evokeds, titles=evoked_titles)
    if ica is not None:
        if raw is None:
            report.add_html(
                '<p class="eeg-report-note">单位未确认，无法生成 ICA 属性图。</p>',
                title="ICA 图未生成",
                section="ICA",
            )
        else:
            report.add_ica(ica, title="ICA 成分属性", inst=raw)

    report.add_sys_info(title="软件环境")
    saved = report.save(destination, open_browser=False, overwrite=True)
    return Path(saved)

