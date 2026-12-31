"""Local-only conversion of an uploaded protocol to an unconfirmed editor preview."""
import io
import json
import os
from pathlib import Path
from functools import lru_cache
from threading import BoundedSemaphore

from .flow_parse import parse_document, parse_text

FORMATS = {".wav":"wav", ".mp3":"mp3", ".m4a":"mov", ".flac":"flac",
           ".ogg":"ogg", ".aac":"aac", ".webm":"matroska", ".opus":"ogg", ".wma":"asf"}
VOCAB = ("准备 预备 动作 提示 左手 右手 运动 执行 想象 握拳 抬 手 臂 伸 手 睁眼 闭眼 放松 休息 静 息 "
         "注视 任务 刺激 秒 钟 毫 秒 分钟 重复 次 遍 循环 共 轮 一共 开始 实验 结束 然后 再 请 先 持续 "
         "保持 进行 现在 信号 指令 阶段 点 半 零 一 二 两 三 四 五 六 七 八 九 十 百 千 [unk]")
MAX_SECONDS = 1800
_slot = BoundedSemaphore(1)


@lru_cache(maxsize=1)
def _model():
    import vosk
    path = Path(os.environ.get("EEG_VOSK_MODEL", Path(__file__).resolve().parents[1] /
                               "data" / "vosk-model-small-cn-0.22"))
    if not (path / "am" / "final.mdl").is_file():
        raise RuntimeError("未安装中文离线模型，请配置 EEG_VOSK_MODEL 或改用文字稿。")
    try:
        return vosk.Model(str(path))
    except Exception as exc:
        raise RuntimeError("无法加载中文语音模型，请检查模型文件。") from exc


def transcribe(data, fmt):
    try:
        import av
        import vosk
    except (ImportError, OSError) as exc:
        raise RuntimeError("本机缺少语音识别组件，请安装 vosk 和 av。") from exc
    rec = vosk.KaldiRecognizer(_model(), 16000, json.dumps([VOCAB], ensure_ascii=False))
    parts = []
    samples = 0

    def accept(result):
        text = ''.join(json.loads(result).get("text", "").split())
        if text:
            parts.append(text)

    def feed(frame):
        nonlocal samples
        samples += frame.samples
        if samples > MAX_SECONDS * 16000:
            raise ValueError("录音超过 30 分钟，请分段上传。")
        if rec.AcceptWaveform(bytes(frame.planes[0])[:frame.samples * 2]):
            accept(rec.Result())

    try:
        with av.open(io.BytesIO(data), format=fmt, options={"protocol_whitelist":"pipe"}) as source:
            if not source.streams.audio:
                raise ValueError("文件没有音轨。")
            if source.duration and source.duration > MAX_SECONDS * av.time_base:
                raise ValueError("录音超过 30 分钟，请分段上传。")
            resampler = av.AudioResampler(format="s16", layout="mono", rate=16000, frame_size=4000)
            for frame in source.decode(audio=0):
                for chunk in resampler.resample(frame):
                    feed(chunk)
            for chunk in resampler.resample(None):
                feed(chunk)
    except (av.FFmpegError, EOFError, OSError) as exc:
        raise ValueError("音频无法解码，请检查文件或转为 WAV。") from exc
    accept(rec.FinalResult())
    if not parts or not "".join(parts).replace("[unk]", ""):
        raise ValueError("未识别到中文语音，请使用清晰的普通话录音或上传文字稿。")
    return "，".join(parts)


def recognize(filename, data):
    fmt = FORMATS.get(Path(filename).suffix.lower())
    if not fmt:
        return parse_document(filename, data)
    if not _slot.acquire(blocking=False):
        raise RuntimeError("正在识别其他录音，请稍后重试。")
    try:
        text = transcribe(data, fmt)
    finally:
        _slot.release()
    try:
        result = parse_text(text)
    except ValueError:
        result = dict(stages=[], repeats=None, warnings=["未提取出阶段，请核对转写内容后修改文字稿。"], text=text[:4000])
    result["warnings"].insert(0, "使用中文实验词表，可能听错或漏词。请核对数字、单位和动作，毫秒可能误识别为秒，录音间隔不会作为脑电事件时间。")
    return result
