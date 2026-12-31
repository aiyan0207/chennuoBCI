"""Synthetic descriptions only, no recordings."""
from io import BytesIO

import pytest

from eeg_analysis.flow_parse import parse_document, parse_text


def test_spoken():
    d = parse_text("首先准备两秒，然后动作提示五百毫秒，再左手运动四秒，最后休息三点五秒。重复实验六十次。")
    assert d["repeats"] == 60
    assert [s["duration"] for s in d["stages"]] == [2,.5,4,3.5]
    assert [s["kind"] for s in d["stages"]] == ["prepare","cue","action","rest"]


def test_arrows():
    d = parse_document("flow.md", "准备（2秒）→动作提示（1秒）→运动想象（4秒）→休息（3秒）→重复实验（60次）".encode())
    assert len(d["stages"]) == 4
    assert d["repeats"] == 60


def test_missing():
    d = parse_text("准备，提示，左手运动，放松")
    assert len(d["stages"]) == 4 and d["repeats"] is None
    assert all(s["duration"] is None for s in d["stages"])
    assert d["warnings"]


def test_formats():
    assert parse_document("A.TXT", "闭眼半分钟".encode("gb18030"))["stages"][0]["duration"] == 30
    assert parse_document("a.csv", "阶段名称,时长(秒),重复次数\n准备,2,10".encode())["repeats"] == 10
    assert parse_document("a.tsv", b"name\tduration_ms\ncue\t200")["stages"][0]["duration"] == .2
    assert parse_document("a.json", b'[{"name":"a","duration":2,"kind":"cue"}]')["stages"][0]["kind"] == "cue"
    from docx import Document
    doc = Document()
    doc.add_paragraph("准备2秒")
    f = BytesIO()
    doc.save(f)
    assert parse_document("a.docx", f.getvalue())["stages"][0]["duration"] == 2


@pytest.mark.parametrize("text",["","未知","准备-2秒","休息2到4秒","准备0秒","运动1分30秒","休息十万秒","提示1秒，重复0次"])
def test_bad(text):
    with pytest.raises(ValueError):
        parse_text(text)


def test_invalid_documents():
    for name, data in [("a.docx",b"bad"),("a.json", b"{}"),("a.csv",b"wrong\nx"),("x.exe",b"x")]:
        with pytest.raises(ValueError):
            parse_document(name,data)
