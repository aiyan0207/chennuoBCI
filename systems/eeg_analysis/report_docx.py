"""Strict DOCX vocabulary and isolated document converter (no application imports)."""
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile

FIELDS = {
    "cover": "title report_no generated_at report_type template_name template_version project_name experiment_name institution subject_code age sex group device recorded_at paradigm eyes_state event_types analyst notes",
    "report": "report_id job_id file_id generated_at",
    "snapshot": "finished_at derived_version",
    "basic": "sampling_rate_hz duration_seconds channel_count channels units layout interpolated_channels checksum_sha256 simulated",
    "preproc": "filter_low_hz filter_high_hz filter_notch_hz filter_order filter_phase reference reference_channels bad_channels ica_used ica_method ica_fit_highpass_hz excluded_components",
    "quality": "score coverage_percent interpretation",
    "erp": "offset_seconds epoch_tmin epoch_tmax baseline_tmin baseline_tmax reject_peak_to_peak",
    "bandpower": "bands",
}
ROWS = {
    "quality.rows": "name score reason",
    "erp.groups": "label accepted_epochs rejected_epochs",
    "erp.peak_rows": "label channel kind amplitude latency_ms",
    "bandpower.rows": "channel delta theta alpha beta unit",
}
BLOCKS = {
    "basic": "basic electrode_map", "quality": "quality", "bad_channel_map": "quality bad_channel_map",
    "preprocessing_params": "preprocessing", "raw_waveform": "preprocessing raw_waveform",
    "preproc_overview": "preprocessing overall_comparison", "filter": "preprocessing filter_comparison",
    "reference": "preprocessing reref_waveform reref_comparison", "ica_comparison": "ica ica_comparison",
    "ica": "ica ica_topomap ica_activity ica_psd", "erp": "erp event_counts erp_binned erp_waveform erp_compare",
    "erp_peak_table": "erp", "psd": "psd psd_overlay", "bandpower": "bandpower bandpower_bar bandpower_relative",
    "topomap": "topomap bandpower_topomap", "notes": "notes",
}
SLOTS = {"chart_"+slot: b for b, row in BLOCKS.items() for slot in row.split()[1:]}
SIZE = 5 * 1024**2


def environment():
    from jinja2.sandbox import SandboxedEnvironment
    env = SandboxedEnvironment(autoescape=True)
    env.globals.clear()
    env.filters.clear()
    env.tests.clear()
    return env


def scan(blob):
    from lxml import etree
    from jinja2 import nodes
    env = environment()
    fields, blocks, slots = set(), set(), set()

    def path(n):
        if isinstance(n, nodes.Name):
            return n.name
        if isinstance(n, nodes.Getattr) and isinstance(n.node, nodes.Name):
            return n.node.name+"."+n.attr
        raise ValueError("仅支持白名单变量和固定区块")

    def validate(body, scope=(), loop=None):
        for n in body:
            if isinstance(n, nodes.If) and not (n.else_ or n.elif_):
                block = path(n.test)
                if block not in BLOCKS:
                    raise ValueError("未知条件区块 "+block)
                blocks.add(block)
                validate(n.body, scope+(block,), loop)
            elif isinstance(n, nodes.For) and not (loop or n.test or n.recursive or n.else_):
                source, alias = path(n.iter), path(n.target)
                guard = "erp_peak_table" if source == "erp.peak_rows" else source.split(".")[0]
                if source not in ROWS or guard not in scope or alias not in {"row","g","group"}:
                    raise ValueError("循环集合、变量或所属区块无效")
                validate(n.body, scope, (alias, source))
            elif isinstance(n, nodes.Output):
                for var in n.nodes:
                    if isinstance(var, nodes.TemplateData):
                        continue
                    key = path(var)
                    root, _, attr = key.partition(".")
                    if key in SLOTS and SLOTS[key] in scope:
                        slots.add(key)
                    elif loop and root == loop[0] and attr in ROWS[loop[1]].split():
                        fields.add(key)
                    elif attr in FIELDS.get(root, "").split() and (
                            root in {"report","cover","snapshot"} or
                            ("preprocessing_params" if root == "preproc" else root) in scope):
                        fields.add(key)
                    else:
                        raise ValueError("未知字段或缺少对应区块 "+key)
            else:
                raise ValueError("不支持的模板语法")

    with ZipFile(BytesIO(blob)) as z:
        names = z.namelist()
        if not blob.startswith(b"PK\x03\x04") or len(names)>5000 or len(set(names))!=len(names) or sum(i.file_size for i in z.infolist())>10*SIZE:
            raise ValueError("文档包大小、条目数或格式不符合要求")
        if not {"word/document.xml","[Content_Types].xml","_rels/.rels"}.issubset(names):
            raise ValueError("不是完整的 Word 文档")
        for i in z.infolist():
            name = i.filename.lower()
            if (name.startswith("/") or "\\" in name or ":" in name or ".." in name.split("/")
                or i.flag_bits & 1 or i.file_size > max(1, i.compress_size)*250
                or any(x in name for x in ("vbaproject","embeddings/","activex/","altchunk"))):
                raise ValueError("文档包含不支持的文件或压缩比例过高")
            if not name.endswith((".xml",".rels")):
                if not name.endswith((".jpeg",".jpg",".png",".gif",".bmp",".emf",".wmf",".odttf","/")):
                    raise ValueError("不支持的附件 "+name)
                continue
            root = etree.fromstring(z.read(i), etree.XMLParser(resolve_entities=False, no_network=True))
            xml = etree.tostring(root, encoding="unicode")
            if root.getroottree().docinfo.doctype or re.search(r"macroEnabled|vbaProject|:altChunk|:oleObject|:instrText|:fldSimple",xml,re.I):
                raise ValueError(name+" 含宏、动态域或嵌入对象")
            if name=="[content_types].xml" and "wordprocessingml.document.main+xml" not in xml:
                raise ValueError("文档内容类型不支持")
            if name.endswith(".rels"):
                for rel in root:
                    target = rel.get("Target","")
                    if rel.get("TargetMode","Internal")!="Internal" or re.search(r":|\\|^//",target):
                        raise ValueError(name+" 禁止外部资源")
            if not any(x in xml or x in "".join(root.itertext()) for x in ("{{","{%","{#")):
                continue
            if not re.fullmatch(r"word/(document|header\d+|footer\d+|footnotes|endnotes)\.xml",name):
                raise ValueError(name+" 不允许模板标记")
            texts = []
            for para in root.xpath('//*[local-name()="p"]'):
                value = "".join(para.xpath('.//*[local-name()="t"]/text()'))
                if ("{{" in value or "{%" in value) and para.xpath('ancestor::*[local-name()="txbxContent"]'):
                    raise ValueError(name+" 不支持文本框占位符")
                if re.search(r"\{\{\s*chart_",value) and not re.fullmatch(r"\s*\{\{\s*chart_\w+\s*\}\}\s*",value):
                    raise ValueError(name+" 图表槽位需单独成段")
                texts.append(value)
            source = "\n".join(texts)
            if any(xml.count(k)!=source.count(k) for k in ("{{","{%","{#")):
                raise ValueError(name+" 标记请置于独立文本段")
            try:
                validate(env.parse(re.sub(r"{%(p|tr|tc|r)\s+", "{% ",source)).body)
            except Exception as exc:
                raise ValueError(f"{name} 模板语法错误 {exc}") from exc
    return dict(fields=sorted(fields), blocks=sorted(blocks), slots=sorted(slots),
                sections_supported=sorted({"basic"} | {BLOCKS[b].split()[0] for b in blocks}))


def convert():
    from docxtpl import DocxTemplate, InlineImage
    from docx.shared import Mm
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from pypdf import PdfReader
    ctx = json.loads(Path("context.json").read_text(encoding="utf8"))
    template = DocxTemplate("input.docx")
    class ImageGroup:
        def __init__(self, paths):
            self.paths = paths

        def __html__(self):
            return "<w:br/>".join(str(InlineImage(template, str(p), width=Mm(145))) for p in self.paths)

    for key in SLOTS:
        images = sorted(Path(".").glob(key+"-*.png"))
        ctx[key] = ImageGroup(images) if images else ""
    template.render(ctx, jinja_env=environment(), autoescape=True)
    doc = template.docx
    c = ctx["cover"]
    title = doc.paragraphs[0] if doc.paragraphs else doc.add_paragraph()
    if doc.tables:
        doc._element.body.insert(0, doc.add_paragraph()._p)
        title = doc.paragraphs[0]
    title.insert_paragraph_before(c["title"])
    caption = f'{c["report_no"]}   {c["template_name"]} v{c["template_version"]}'
    title.insert_paragraph_before(caption+"   "+c["generated_at"]+"   "+c["report_type"])
    title.insert_paragraph_before(("模拟数据   " if ctx["simulated"] else "")+"仅供科研与工程分析，不用于临床诊断")
    for section in doc.sections:
        for footer in (section.footer,section.first_page_footer,section.even_page_footer):
            if footer.is_linked_to_previous and footer != section.footer:
                continue
            p = footer.add_paragraph(caption+"    ")
            page = OxmlElement("w:fldSimple")
            page.set(qn("w:instr"),"PAGE")
            p._p.append(page)
    doc.save("filled.docx")
    subprocess.run([sys.argv[1], "-env:UserInstallation="+Path("profile").resolve().as_uri(),
                    "--headless","--norestore","--convert-to","pdf","filled.docx"],check=True)
    pdf = PdfReader("filled.pdf")
    warnings = set()
    for page in pdf.pages:
        for ref in page["/Resources"].get("/Font",{}).values():
            font = ref.get_object()
            for item in font.get("/DescendantFonts",[ref]):
                desc = item.get_object().get("/FontDescriptor")
                if not desc or not any(k.startswith("/FontFile") for k in desc.get_object()):
                    warnings.add("存在未嵌入字体")
    if not pdf.pages:
        raise ValueError("空报告")
    Path("warnings.json").write_text(json.dumps(sorted(warnings)),encoding="utf8")


if __name__ == "__main__":
    convert()

