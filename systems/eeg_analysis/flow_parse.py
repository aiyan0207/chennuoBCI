"""Bounded, local conversion of protocol descriptions to editable candidates."""
import csv
import io
import json
import math
from pathlib import Path
import re
import unicodedata
import zipfile

from lxml import etree

from .paradigms import validate_editor

MAX_BYTES = 8 * 1024 * 1024
MAX_TEXT = 64000
DIGITS = "零一二三四五六七八九"
NUM = r"(?:[0-9]{1,10}(?:\.[0-9]{1,8})?|[零〇一二两三四五六七八九十百千万点半]{1,16})"
UNIT = r"(?:毫秒|分钟|秒钟|秒|分|ms|sec|min|s)"
DURATION = re.compile(rf"({NUM})\s*({UNIT})", re.I)
REPEAT = re.compile(rf"(?:重复|循环|共计|一共|共|进行|做)\s*(?:以上|整个|该|此)?(?:实验流程|流程|实验|动作|试次|次数)?\s*[:为]?\s*\(?({NUM})\s*(?:个试次|次|遍|轮)\)?")
KINDS = [
    ("cue", r"提示|指令|信号|cue|提示音"),
    ("prepare", r"准备|注视|预备|prepare|倒计时"),
    ("rest", r"休息|放松|静息|睁眼|闭眼|rest"),
    ("action", r"运动|想象|任务|动作|左手|右手|握拳|抬手|抬臂|伸手|执行|刺激|action"),
]


def _number(token):
    token = token.replace("两", "二").replace("〇", "零")
    if token == "半":
        return 0.5
    if token.isascii():
        return float(token)
    whole, dot, frac = token.partition("点")
    if dot:
        if not frac or not all(c in DIGITS for c in frac):
            raise ValueError("请核对中文小数")
        return _number(whole) + float("0." + "".join(str(DIGITS.index(c)) for c in frac))
    if not whole:
        raise ValueError("缺少数字")
    if all(c in DIGITS for c in whole):
        return int("".join(str(DIGITS.index(c)) for c in whole))
    value, digit, previous = 0, None, 100000
    for c in whole:
        if c in DIGITS:
            if digit:
                raise ValueError("请核对中文数字")
            digit = DIGITS.index(c)
        else:
            unit = {"十":10, "百":100, "千":1000, "万":10000}.get(c)
            if not unit or unit >= previous or (digit is None and (value or unit != 10)):
                raise ValueError("请用阿拉伯数字注明时长及次数")
            value += (1 if digit is None else digit) * unit
            digit, previous = None, unit
    if digit and previous > 10 and not whole[-2] == "零":
        raise ValueError("请用阿拉伯数字注明不完整的中文数词")
    return value + (digit or 0)


def _seconds(token, unit):
    n = _number(token)
    if unit.lower() in ("毫秒", "ms"):
        n /= 1000
    elif unit.lower() in ("分", "分钟", "min"):
        n *= 60
    if not math.isfinite(n) or not 0 < n <= 86400:
        raise ValueError("阶段时长必须大于零且不超过 86400 秒")
    return n


def _kind(name):
    return next((k for k, pat in KINDS if re.search(pat, name, re.I)), "custom")


def _stage(name, duration, kind=None):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("阶段缺少名称")
    name = name.strip()
    return dict(name=name, duration=duration, kind=kind or _kind(name))


def _result(text, stages, repeats, warnings):
    if not stages:
        raise ValueError("未识别出实验阶段。请提供如“准备两秒，左手运动四秒，休息三秒”的描述。")
    validate_editor(dict(template="custom", goal="continuous", stages=stages,
                         repeats=repeats, lock_stage=None), draft=True)
    if any(s["duration"] is None for s in stages):
        warnings.append("部分阶段缺少明确时长，请补填。")
    if repeats is None:
        warnings.append("未确定完整流程重复次数，请填写。")
    if len(text) > 4000:
        warnings.append("原文预览只展示前 4000 个字符。")
    warnings.append("请核对阶段类型、顺序和时间。识别结果不代表实际脑电事件。")
    return dict(stages=stages, repeats=repeats, warnings=warnings, text=text[:4000])


def parse_text(text: str) -> dict:
    if not isinstance(text, str) or len(text) > MAX_TEXT or "\x00" in text:
        raise ValueError("请提供不超过 64000 字的流程文本")
    source = unicodedata.normalize("NFKC", text)
    counts = {_number(m[1]) for m in REPEAT.finditer(source)}
    if any(n != int(n) or not 1 <= n <= 1000000 for n in counts):
        raise ValueError("重复次数应为 1 至 1000000 的整数")
    warnings, stages = [], []
    if len(counts) > 1:
        warnings.append("检测到多种重复次数，无法确定整套流程的重复次数。")
    repeats = int(next(iter(counts))) if len(counts) == 1 else None
    source = REPEAT.sub("，", source)
    source = re.sub(r"(?<=秒)(?=然后|接着|再|最后|准备|左手|右手|休息|动作提示)", "，", source)
    ignored = 0
    for part in re.split(r"->|=>|[→↓➡,，、。;；！!\n]", source):
        part = re.sub(r"^[\s#*•]+|[\s#*]+$", "", part)
        part = re.sub(r"^(?:(?:实验流程|实验开始|开始实验|首先|先|然后|接下来|接着|之后|再|最后|请|进行|被试|受试者|\d+[.)](?!\d))[:\s]*)+", "", part)
        if not part or part in ("实验结束","结束实验","结束","开始"):
            continue
        hits = list(DURATION.finditer(part))
        if len(hits) > 1 or re.search(rf"{NUM}\s*[-~至到]\s*{NUM}|约|随机|不超过|至少|[-−]\s*{NUM}|秒半", part):
            raise ValueError("存在范围、复合时长或不确定时长，请将每个阶段写为一个确定的秒数")
        if hits:
            hit = hits[0]
            name = (part[:hit.start()] + part[hit.end():]).strip(" ()[]:。.\t")
            name = re.sub(r"(持续时间|持续|时长|保持|时间为|时间|为|的|钟)$", "", name).strip(" ()[]:")
            duration = _seconds(hit[1], hit[2])
            if not name and stages and stages[-1]["duration"] is None:
                stages[-1]["duration"] = duration
                continue
            if name in ("总时长","总计","合计","单次","每次","共","总"):
                continue
        else:
            name, duration = part, None
            if _kind(name) == "custom" or len(name) > 40:
                ignored += 1
                continue
        if name:
            stages.append(_stage(name, duration))
        if len(stages) > 128:
            raise ValueError("阶段数量超过 128 个，请仅导入单个流程")
    if ignored:
        warnings.append(f"有 {ignored} 段文字未作为阶段导入，请核对原文。")
    return _result(text, stages, repeats, warnings)


def _table(text, rows):
    if not rows:
        raise ValueError("表格为空")
    header = [unicodedata.normalize("NFKC", h).strip().lower() for h in rows[0]]
    def column(*names):
        return next((i for i, col in enumerate(header) if col in names), None)
    name = column("阶段", "阶段名称", "名称", "name", "stage")
    duration = column("时长","时长(秒)","时长(s)","时长(ms)","时长(毫秒)","duration","duration_s","duration_ms","duration_seconds")
    repeat = column("重复次数","repeats","重复")
    if name is None or duration is None:
        raise ValueError("表头需要包含阶段名称、时长(秒)，可选重复次数")
    stages, counts, warnings = [], set(), []
    unit = "ms" if "ms" in header[duration] or "毫秒" in header[duration] else "s"
    if header[duration] in ("时长","duration"):
        warnings.append("时长列未标明单位，纯数字按秒预览，请核对。")
    for row in rows[1:]:
        if not any(cell.strip() for cell in row):
            continue
        if len(row) != len(header):
            raise ValueError("表格各行列数不一致")
        raw = row[duration].strip()
        match = DURATION.fullmatch(raw)
        seconds = None
        if match:
            seconds = _seconds(match[1], match[2])
        elif raw:
            if not re.fullmatch(NUM, raw):
                raise ValueError("无法识别表格中的时长")
            seconds = _seconds(raw, unit)
        stages.append(_stage(row[name], seconds))
        if repeat is not None and row[repeat].strip():
            counts.add(int(row[repeat].strip()))
    if len(counts) > 1:
        raise ValueError("同一套流程仅支持一种重复次数")
    return _result(text, stages, next(iter(counts), None), warnings)


def _docx(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        info = archive.getinfo("word/document.xml")
        if info.file_size > MAX_BYTES or info.file_size > info.compress_size * 200:
            raise ValueError("Word 正文过大或压缩比异常")
        xml = archive.read(info)
    root = etree.fromstring(xml, etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    body = root.find(ns+"body")
    if body is None:
        raise ValueError("未找到 Word 正文")
    def content(el):
        return "".join(t.text or "" for t in el.iter(ns+"t"))
    if len(body.findall(ns+"tbl")) == 1 and not any(content(p).strip() for p in body.findall(ns+"p")):
        rows = [[content(cell) for cell in row.findall(ns+"tc")] for row in body.find(ns+"tbl").findall(ns+"tr")]
        return _table("\n".join("\t".join(row) for row in rows), rows)
    return parse_text("\n".join(content(p) for p in body.iter(ns+"p")))


def parse_document(filename: str, data: bytes) -> dict:
    if not data or len(data) > MAX_BYTES:
        raise ValueError("请上传非空文件，最大 8 MiB")
    ext = Path(filename).suffix.lower()
    if ext == ".docx":
        try:
            return _docx(data)
        except (KeyError, zipfile.BadZipFile, RuntimeError, etree.XMLSyntaxError, OSError) as exc:
            raise ValueError("无法读取 Word 正文，请上传有效的 DOCX 文件") from exc
    if ext not in (".txt", ".md", ".csv", ".tsv", ".json"):
        raise ValueError("支持 TXT、MD、CSV、TSV、JSON 和 DOCX")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("gb18030")
        except UnicodeDecodeError as exc:
            raise ValueError("请将文本另存为 UTF-8") from exc
    if len(text) > MAX_TEXT or "\x00" in text:
        raise ValueError("请提供不超过 64000 字的流程文本")
    if ext == ".json":
        try:
            obj = json.loads(text)
        except (json.JSONDecodeError, RecursionError) as exc:
            raise ValueError("JSON 格式无效") from exc
        if isinstance(obj, list):
            obj = {"stages":obj}
        if not isinstance(obj, dict) or not isinstance(obj.get("stages"), list):
            raise ValueError("JSON 应包含 stages 数组")
        stages = []
        for s in obj["stages"]:
            if not isinstance(s, dict):
                raise ValueError("阶段必须是 JSON 对象")
            stages.append(_stage(s.get("name"), s.get("duration"), s.get("kind")))
        return _result(text, stages, obj.get("repeats"), ["JSON 只导入阶段及重复次数，duration 单位为秒。"])
    if ext in (".csv",".tsv"):
        try:
            rows = list(csv.reader(io.StringIO(text), delimiter="," if ext == ".csv" else "\t", strict=True))
        except csv.Error as exc:
            raise ValueError("无法读取表格") from exc
        return _table(text, rows)
    return parse_text(text)
