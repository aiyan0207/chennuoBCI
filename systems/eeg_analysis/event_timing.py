"""Event timing evidence. Drift fitting is diagnostic only, never a correction."""
import math


def finite(value, field):
    try:
        if type(value) in (int, float) and math.isfinite(value):
            return float(value)
    except OverflowError:
        pass
    raise ValueError(f"{field}必须是有限数字")


def duration(event, legacy=False):
    """Earlier versions collapsed omitted and zero durations. Do not infer either."""
    value = event.get("duration_seconds")
    status = event.get("duration_status")
    if value is not None:
        value = finite(value, "时长")
        if value < 0:
            raise ValueError("时长不能为负")
    if legacy and status is None and value == 0:
        value = None
    inferred = "unknown" if value is None else "instant" if value == 0 else "known"
    if status is not None and status != inferred:
        raise ValueError("时长状态与时长不一致")
    return dict(event, duration_seconds=value, duration_status=inferred)


def map_sample(onset_seconds, sampling_rate, sample_count):
    rate = finite(sampling_rate, "采样率")
    onset = finite(onset_seconds, "校正时间")
    if rate <= 0 or type(sample_count) is not int or sample_count < 1:
        raise ValueError("采样率及样点数必须为正")
    index = round(finite(onset * rate, "样点"))
    if onset < 0 or index >= sample_count:
        raise ValueError("事件越出目标采样范围")
    return {"sample_index": index, "sampling_rate_hz": rate,
            "quantization_error_seconds": index / rate - onset}


def remap_events(events, sampling_rate, sample_count):
    """Project corrected seconds directly onto a new grid, preserving collisions."""
    out = []
    for event in events:
        if not event.get("event_id"):
            raise ValueError("重采样需要原事件 ID")
        projection = map_sample(event["onset_seconds"], sampling_rate, sample_count)
        if (event["onset_seconds"] + (event.get("duration_seconds") or 0)) > sample_count / sampling_rate:
            raise ValueError("事件时长越出目标采样范围")
        out.append({**event, **projection})
    return out


def alignment(points, offset, duration_seconds):
    if not isinstance(points, list):
        raise ValueError("同步点必须为列表")
    results = []
    for i, p in enumerate(points, 1):
        if not isinstance(p, dict) or type(p.get("reliable")) is not bool:
            raise ValueError(f"同步点 {i} 需要明确可信状态")
        x = finite(p.get("source_seconds"), f"同步点 {i} 日志时间")
        y = finite(p.get("eeg_seconds"), f"同步点 {i} EEG 时间")
        if not 0 <= y < duration_seconds:
            raise ValueError(f"同步点 {i} 越出 EEG 范围")
        results.append(dict(source_seconds=x, eeg_seconds=y, reliable=p["reliable"],
                            residual_ms=finite((y - (x + offset)) * 1000, "偏移残差"),
                            fit_residual_ms=None))
    reliable = sorted((p for p in results if p["reliable"]), key=lambda p: p["source_seconds"])
    info = dict(status="insufficient", applied_model="fixed_offset", offset_seconds=offset,
                reliable_count=len(reliable), sync_points=results,
                max_abs_residual_ms=max((abs(p["residual_ms"]) for p in reliable), default=None),
                range_seconds=None, drift_ppm=None, slope=None, intercept_seconds=None,
                max_abs_fit_residual_ms=None)
    if len(reliable) < 2:
        return info
    x = [p["source_seconds"] for p in reliable]
    y = [p["eeg_seconds"] for p in reliable]
    if any(a >= b for vals in (x, y) for a, b in zip(vals, vals[1:])):
        raise ValueError("可信同步点须时间分离，日志与 EEG 的顺序须一致")
    mean_x, mean_y = math.fsum(x) / len(x), math.fsum(y) / len(y)
    denom = finite(math.fsum((t - mean_x)**2 for t in x), "同步点间隔")
    if denom <= 0:
        raise ValueError("同步点间隔过小")
    a = finite(math.fsum((t - mean_x)*(u - mean_y) for t, u in zip(x, y)) / denom, "斜率")
    b = finite(mean_y - a * mean_x, "截距")
    for p in results:
        p["fit_residual_ms"] = finite((p["eeg_seconds"] - (a*p["source_seconds"]+b))*1000, "拟合残差")
    info.update(status="estimated", slope=a, intercept_seconds=b, range_seconds=[x[0], x[-1]],
                drift_ppm=finite((a - 1)*1e6, "漂移"),
                max_abs_fit_residual_ms=max(abs(p["fit_residual_ms"]) for p in reliable))
    return info
