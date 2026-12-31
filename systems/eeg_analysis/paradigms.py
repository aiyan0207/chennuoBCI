"""Research task checks on recording metadata and an immutable event selection.

All times are seconds. The example schedules are editable design parameters,
never measured event durations. Trial counts precede artifact rejection.
"""
import json
from math import ceil, floor, isfinite


def _motor(key, name):
    return dict(id=key, name=name, conditions=["左手", "右手"],
                stages=[dict(name="准备", duration=2), dict(name="动作提示", duration=1),
                        dict(name=name, duration=4), dict(name="休息", duration=3)])


TEMPLATES = [
    dict(id="rest", name="静息态", conditions=["睁眼", "闭眼"],
         stages=[dict(name="静息", duration=60)]),
    _motor("execution", "运动执行"),
    _motor("imagery", "运动想象"),
]


def _number(value):
    return type(value) in (int, float) and abs(value) <= 1e308 and isfinite(value)


def _name(value):
    return isinstance(value, str) and bool(value) and value == value.strip()


def _interval(value, title):
    if (not isinstance(value, list) or len(value) != 2 or not all(map(_number, value))
            or value[0] >= value[1]):
        raise ValueError(title + "须为开始秒数和结束秒数，且开始早于结束")
    return value


def validate_editor(config, *, draft=False):
    """Check the JSON envelope. Only drafts may contain unfinished inputs."""
    if not isinstance(config, dict):
        raise ValueError("请提供范式配置")
    if config.get("template") not in [t["id"] for t in TEMPLATES] + ["custom"]:
        raise ValueError("请选择支持的范式模板")
    if config.get("goal") not in ("continuous", "erp", "erd"):
        raise ValueError("请选择连续分析、ERP 或 ERD/ERS")
    if config.keys() - {"name", "template", "goal", "repeats", "stages", "lock_stage",
                        "expected", "channels", "mapping", "confirmed", "epoch", "baseline"}:
        raise ValueError("范式配置包含未识别字段")
    if not isinstance(config.get("name", ""), str) or len(config.get("name", "")) > 120:
        raise ValueError("方案名称最多 120 个字符")
    if ("confirmed" in config or not draft) and type(config.get("confirmed")) is not bool:
        raise ValueError("实验确认状态必须是布尔值")
    repeats = config.get("repeats", 1)
    if not (draft and repeats is None) and (type(repeats) is not int or not 1 <= repeats <= 1000000):
        raise ValueError("流程重复次数应为 1 至 1000000 的整数")
    stages = config.get("stages")
    if not isinstance(stages, list) or len(stages) > 128 or (not draft and not stages):
        raise ValueError("正式方案需要 1 至 128 个实验阶段")
    for i, stage in enumerate(stages, 1):
        if (not isinstance(stage, dict) or stage.keys() - {"kind", "name", "duration"}
                or stage.get("kind", "custom") not in ("prepare", "cue", "action", "rest", "custom")):
            raise ValueError(f"第 {i} 个阶段类型无效")
        name, duration = stage.get("name", ""), stage.get("duration")
        if not isinstance(name, str) or len(name) > 120 or (not draft and not _name(name)):
            raise ValueError(f"第 {i} 个阶段需要名称，最多 120 个字符")
        if not (draft and duration is None) and (not _number(duration) or not 0 < duration <= 86400):
            raise ValueError(f"第 {i} 个阶段时长必须为正数且不超过 86400 秒")
    lock = config.get("lock_stage")
    if not (draft and lock is None) and (type(lock) is not int or not 0 <= lock < max(1, len(stages))):
        raise ValueError("锁定阶段无效")
    expected = config.get("expected")
    if expected is not None and (type(expected) is not int or not 1 <= expected <= 2**53-1):
        raise ValueError("预计试次应为空或正整数")
    channels = config.get("channels", [] if draft else None)
    if (not isinstance(channels, list) or not all(isinstance(c, str) for c in channels)
            or not draft and (not all(map(_name, channels)) or len(set(channels)) != len(channels))):
        raise ValueError("关键通道必须是无重复的通道名列表")
    mapping = config.get("mapping", {} if draft else None)
    if not isinstance(mapping, dict) or any(
            not _name(k) or not isinstance(v, str) or (not draft and v and not _name(v))
            for k, v in mapping.items()):
        raise ValueError("条件映射需使用文本编码和条件名")
    for key in ("epoch", "baseline"):
        values = config.get(key)
        if values is not None and (not isinstance(values, list) or len(values) != 2 or
                                   not all(_number(v) or (draft and v is None) for v in values)):
            raise ValueError("分段和基线必须分别提供开始和结束秒数")
    if len(json.dumps(config, ensure_ascii=False).encode()) > 512 * 1024:
        raise ValueError("实验流程配置超过 512 KiB")
    if not draft and config["goal"] != "continuous":
        start, stop = _interval(config.get("epoch"), "分段")
        b0, b1 = _interval(config.get("baseline"), "基线")
        if b0 < start or b1 > stop:
            raise ValueError("基线必须位于分段范围内")


def _timeline(config):
    stages = config["stages"]
    zero = config["lock_stage"]
    edges = [0]
    for stage in stages:
        edges.append(edges[-1] + stage["duration"])
    return [dict(name=s["name"], start=edges[i]-edges[zero], end=edges[i+1]-edges[zero])
            for i, s in enumerate(stages)]


def evaluate(config, metadata, events, quality=None):
    """Evaluate one design without altering the original channels or events.

    metadata comes from Recording.metadata() for a channels × samples signal.
    events must be the confirmed version with zero-based sample_index. Each
    mapped mark denotes one trial; no onset pairing or duration inference.
    quality is optional and must not be supplied without quality.read.
    """
    validate_editor(config)
    blocked, review, process, notes = [], [], [], []
    rate, samples = metadata.get("sampling_rate_hz"), metadata.get("samples")
    channels, units = metadata.get("channels"), metadata.get("units")
    if (not _number(rate) or rate <= 0 or type(samples) is not int or samples <= 0
            or not channels or not units or len(channels) != len(units)):
        raise ValueError("缺少有效采样率、采样点数或通道单位")
    if len(set(u.lower().strip() for u in units)) != 1:
        blocked.append("通道单位不一致，需先统一单位")
    elif units[0].lower().strip() not in ("uv", "µv", "μv", "mv", "v"):
        review.append("需核对电压单位及幅值阈值")
    missing = [c for c in config["channels"] if c not in channels]
    if missing:
        blocked.append("缺少指定关键通道 " + "、".join(missing))
    if not config["confirmed"]:
        review.append("请依据实验记录核对并确认范式和阶段参数")
    if quality:
        for item in quality.get("items", []):
            if item["id"] == "flat_channels" and item.get("channels"):
                process.append("存在平坦通道，请核对 " + "、".join(item["channels"]))
        coverage = quality.get("coverage_percent")
        if coverage is not None and coverage < 100:
            notes.append(f"初筛覆盖率 {coverage:g}%，其余指标需复核")
    notes.append(f"{rate:g} Hz，{samples} 个采样点，{len(channels)} 个 EEG 通道")
    timeline = _timeline(config)
    expected = config.get("expected")
    actual = usable = None
    counts = {}
    if config["goal"] == "continuous":
        notes.append("连续分析无需事件，不推断试次数或静息状态")
    else:
        mapping = {k: v for k, v in config["mapping"].items() if v}
        counts = dict.fromkeys(mapping.values(), 0)
        first, last = config["epoch"]
        b0, b1 = config["baseline"]
        if not all(_number(t * rate) for t in (first, last, b0, b1)):
            raise ValueError("分段时间超出计算范围")
        lo, hi = round(first * rate), round(last * rate)
        if hi <= lo or max(lo, ceil(b0*rate)) > min(hi, floor(b1*rate)):
            blocked.append("当前采样率下分段过短或基线不含采样点")
        if any((stage["kind"] == "cue" if "kind" in stage else
                "提示" in s["name"] or "cue" in s["name"].lower())
               and b0 < s["end"] and b1 > s["start"]
               for stage, s in zip(config["stages"], timeline)):
            process.append("基线与提示阶段重叠，请核对基线选择")
        actual = usable = 0
        seen = set()
        for event in events:
            label = event["label"]
            if label not in mapping:
                continue
            center = event.get("sample_index")
            if type(center) is not int or not 0 <= center < samples:
                raise ValueError("确认事件缺少有效采样点，请重新核对")
            seen.add(label)
            counts[mapping[label]] += 1
            actual += 1
            # Match the inclusive interval in core.preprocess_event_related.
            if center + lo >= 0 and center + hi < samples:
                usable += 1
        if not events:
            blocked.append("事件锁定任务需要已确认事件，可先做连续分析")
        elif not actual:
            blocked.append("没有匹配的锁定标记，请将事件编码映射到条件")
        elif not usable:
            blocked.append("全部分段越出记录范围，请核对锁定点和分段")
        elif actual != usable:
            process.append(f"{actual-usable} 个分段越出记录范围")
        if mapping.keys() - seen:
            review.append("请核对本次未出现的编码 " + "、".join(sorted(mapping.keys() - seen)))
        if actual < len(events):
            notes.append(f"{len(events)-actual} 条未映射事件不计入试次")
        if expected is not None and expected != actual:
            process.append(f"预计 {expected} 次，实际匹配 {actual} 次，请核对试次数")
        notes.append("每个映射标记计一次，边界内试次尚未经过伪迹拒绝")
        if config["goal"] == "erd":
            notes.append("ERD/ERS 仅评估时间范围，未计算时频功率")
    status = "blocked" if blocked else "review" if review else "process" if process else "ready"
    return dict(status=status, reasons=blocked+review+process+notes, expected=expected,
                actual=actual, usable=usable, counts=counts, timeline=timeline,
                rule_version="s2-2")
