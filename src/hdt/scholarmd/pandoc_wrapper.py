# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""Pandoc 子进程封装：compile (md→docx) 与 decompile (docx→md)。"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from docx.text.paragraph import Paragraph


BLOCKQUOTE_MARKER = "[[HDT_BLOCKQUOTE]]"
BODY_ZH_FONT = "\u5b8b\u4f53"
QUOTE_ZH_FONT = "\u4eff\u5b8b"
LATIN_FONT = "Times New Roman"
FONT_COLOR_BLACK = "000000"
BLOCKQUOTE_INDENT_CHARS = 200
BODY_FONT_SIZE_PT = 12
FOOTNOTE_FONT_SIZE_PT = 10.5
BODY_LINE_SPACING = 1.25
FOOTNOTE_LINE_SPACING = 1.0
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


_ROOT_TAG_RE = re.compile(rb"<[A-Za-z_][\w.-]*:[\w.-]+(?:\s[^>]*)?>")


def _parse_xml(xml_bytes: bytes) -> ET.Element:
    """解析 OOXML 并登记原有命名空间前缀，避免序列化时被改写为 ns0:。"""
    for _event, (prefix, uri) in ET.iterparse(BytesIO(xml_bytes), events=("start-ns",)):
        ET.register_namespace(prefix, uri)
    return ET.fromstring(xml_bytes)


def _serialize_xml(root: ET.Element, original: bytes) -> bytes:
    """序列化并还原根元素的全部 xmlns / mc:Ignorable 声明。

    ElementTree 会丢弃未使用的命名空间声明，而 mc:Ignorable 仍引用这些前缀，
    结果是 pandoc 无法解析、Word 报文件损坏。根元素属性本模块从不修改，故直接沿用原始起始标签。
    """
    out = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    old = _ROOT_TAG_RE.search(original)
    new = _ROOT_TAG_RE.search(out)
    if old and new:
        out = out[: new.start()] + old.group(0) + out[new.end():]
    return out


def check_pandoc() -> str:
    """检查 pandoc 是否可用，返回版本字符串。"""
    path = shutil.which("pandoc")
    if not path:
        raise RuntimeError(
            "pandoc not found. Install: winget install JohnMacFarlane.Pandoc"
        )
    r = subprocess.run([path, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.splitlines()[0]


def _data_dir() -> Path:
    """scholarmd 数据目录（reference.docx, lua filters）。"""
    return Path(__file__).resolve().parent / "data"


def _run_pandoc(args: list[str]) -> subprocess.CompletedProcess:
    check_pandoc()
    r = subprocess.run(["pandoc"] + args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"pandoc failed: {r.stderr.strip()}")
    return r


def _add_superscript_to_footnote_runs(docx_path: str | Path) -> None:
    """仅将脚注序号所在 run 设为上标，避免影响脚注正文。"""
    docx = Path(docx_path)

    def _patch_run(match: re.Match[str]) -> str:
        run = match.group(0)
        if 'w:vertAlign w:val="superscript"' in run:
            return run
        if "<w:rPr>" in run:
            return run.replace(
                "<w:rPr>",
                '<w:rPr><w:vertAlign w:val="superscript"/>',
                1,
            )
        return run.replace(
            "<w:r>",
            '<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr>',
            1,
        )

    patterns = {
        "word/document.xml": [
            r"<w:r>(?:(?!</w:r>).)*?<w:footnoteReference\b[^>]*/>(?:(?!</w:r>).)*?</w:r>",
        ],
        "word/footnotes.xml": [
            r"<w:r>(?:(?!</w:r>).)*?<w:footnoteRef\s*/>(?:(?!</w:r>).)*?</w:r>",
            r"<w:r>(?:(?!</w:r>).)*?<w:footnoteRef\b[^>]*>(?:(?!</w:r>).)*?</w:footnoteRef>(?:(?!</w:r>).)*?</w:r>",
        ],
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        with zipfile.ZipFile(docx, "r") as zf:
            zf.extractall(tmp)

        for rel_path, xml_patterns in patterns.items():
            xml_path = tmp / rel_path
            if not xml_path.exists():
                continue
            xml = xml_path.read_text(encoding="utf-8")
            for pattern in xml_patterns:
                xml = re.sub(pattern, _patch_run, xml, flags=re.DOTALL)
            xml_path.write_text(xml, encoding="utf-8")

        with zipfile.ZipFile(docx, "w", zipfile.ZIP_DEFLATED) as zf:
            for file_path in sorted(tmp.rglob("*")):
                if file_path.is_file():
                    zf.write(file_path, file_path.relative_to(tmp))


def _mark_markdown_blockquotes(text: str) -> str:
    """为 Markdown 块引用首行插入内部标记，便于 docx 后处理识别。"""
    out: list[str] = []
    in_quote_paragraph = False

    for line in text.splitlines(keepends=True):
        match = re.match(r"^(\s*>\s?)(.*?)(\r?\n?)$", line)
        if not match:
            in_quote_paragraph = False
            out.append(line)
            continue

        prefix, content, line_end = match.groups()
        if not content.strip():
            in_quote_paragraph = False
            out.append(line)
            continue

        if not in_quote_paragraph:
            content = f"{BLOCKQUOTE_MARKER}{content}"
            in_quote_paragraph = True

        out.append(f"{prefix}{content}{line_end}")

    return "".join(out)


def _normalize_markdown_heading_levels(text: str) -> str:
    """仅允许正文开头区域的第一处一级标题存在，正文中段的一级标题自动降为二级标题。"""
    out: list[str] = []
    in_fence = False
    seen_h1 = False
    seen_body_content = False

    for line in text.splitlines(keepends=True):
        stripped = line.lstrip()
        if re.match(r"^(```|~~~)", stripped):
            in_fence = not in_fence
            out.append(line)
            continue
        if in_fence:
            out.append(line)
            continue

        match = re.match(r"^(#{1,6})([ \t]+)(.*?)(\r?\n?)$", line)
        if not match:
            if stripped and not re.match(r"^\[\^[^\]]+\]:", stripped):
                seen_body_content = True
            out.append(line)
            continue

        hashes, gap, content, line_end = match.groups()
        if len(hashes) == 1:
            if not seen_h1 and not seen_body_content:
                seen_h1 = True
            else:
                hashes = "##"

        out.append(f"{hashes}{gap}{content}{line_end}")

    return "".join(out)


def _set_run_fonts(run, *, east_asia: str, latin: str, size_pt: float) -> None:
    run.font.name = latin
    run.font.size = Pt(size_pt)
    _set_run_color_black(run)
    r_pr = run._element.get_or_add_rPr()
    r_fonts = r_pr.rFonts
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    r_fonts.set(qn("w:ascii"), latin)
    r_fonts.set(qn("w:hAnsi"), latin)
    r_fonts.set(qn("w:cs"), latin)
    r_fonts.set(qn("w:eastAsia"), east_asia)
    sz = r_pr.sz
    if sz is None:
        sz = OxmlElement("w:sz")
        r_pr.append(sz)
    sz.set(qn("w:val"), str(int(size_pt * 2)))
    sz_cs = r_pr.find(qn("w:szCs"))
    if sz_cs is None:
        sz_cs = OxmlElement("w:szCs")
        r_pr.append(sz_cs)
    sz_cs.set(qn("w:val"), str(int(size_pt * 2)))


def _set_run_color_black(run) -> None:
    run.font.color.rgb = RGBColor(0x00, 0x00, 0x00)
    r_pr = run._element.get_or_add_rPr()
    color = r_pr.color
    if color is None:
        color = OxmlElement("w:color")
        r_pr.append(color)
    color.set(qn("w:val"), FONT_COLOR_BLACK)
    if qn("w:themeColor") in color.attrib:
        del color.attrib[qn("w:themeColor")]
    if qn("w:themeTint") in color.attrib:
        del color.attrib[qn("w:themeTint")]
    if qn("w:themeShade") in color.attrib:
        del color.attrib[qn("w:themeShade")]


def _set_run_bold(run, bold: bool = True) -> None:
    run.font.bold = bold
    r_pr = run._element.get_or_add_rPr()
    bold_el = r_pr.b
    if bold_el is None:
        bold_el = OxmlElement("w:b")
        r_pr.append(bold_el)
    bold_el.set(qn("w:val"), "1" if bold else "0")
    bold_cs = r_pr.find(qn("w:bCs"))
    if bold_cs is None:
        bold_cs = OxmlElement("w:bCs")
        r_pr.append(bold_cs)
    bold_cs.set(qn("w:val"), "1" if bold else "0")


def _set_paragraph_char_indents(paragraph, *, left_chars: int, right_chars: int) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    ind = p_pr.ind
    if ind is None:
        ind = OxmlElement("w:ind")
        p_pr.append(ind)
    ind.set(qn("w:leftChars"), str(left_chars))
    ind.set(qn("w:rightChars"), str(right_chars))


def _iter_table_paragraphs(table):
    for row in table.rows:
        for cell in row.cells:
            for paragraph in cell.paragraphs:
                yield paragraph
            for nested_table in cell.tables:
                yield from _iter_table_paragraphs(nested_table)


def _iter_document_paragraphs(doc: Document):
    for paragraph in doc.paragraphs:
        yield paragraph
    for table in doc.tables:
        yield from _iter_table_paragraphs(table)


def _heading_level(paragraph) -> int | None:
    style = paragraph.style.name if paragraph.style is not None else ""
    match = re.fullmatch(r"Heading ([1-9])", style)
    if not match:
        return None
    return int(match.group(1))


def _format_blank_paragraph(paragraph) -> None:
    if not paragraph.runs:
        paragraph.add_run("")
    paragraph.paragraph_format.line_spacing = BODY_LINE_SPACING
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.space_after = Pt(0)
    paragraph.paragraph_format.left_indent = Pt(0)
    paragraph.paragraph_format.first_line_indent = Pt(0)


def _ensure_blank_line_before_headings(doc: Document) -> None:
    paragraphs = list(doc.paragraphs)
    for paragraph in paragraphs:
        level = _heading_level(paragraph)
        if level is None or level < 2:
            continue

        prev = paragraph._p.getprevious()
        if prev is not None and "".join(prev.itertext()).strip() == "":
            continue

        blank_xml = OxmlElement("w:p")
        paragraph._p.addprevious(blank_xml)
        blank = Paragraph(blank_xml, paragraph._parent)
        _format_blank_paragraph(blank)


def _heading_level_from_xml_paragraph(paragraph: ET.Element) -> int | None:
    p_pr = paragraph.find(f"{{{W_NS}}}pPr")
    if p_pr is None:
        return None
    p_style = p_pr.find(f"{{{W_NS}}}pStyle")
    if p_style is None:
        return None
    style_val = p_style.get(f"{{{W_NS}}}val", "")
    match = re.fullmatch(r"Heading([1-9])", style_val)
    if not match:
        return None
    return int(match.group(1))


def _paragraph_text_from_xml(paragraph: ET.Element) -> str:
    return "".join(text.text or "" for text in paragraph.findall(f".//{{{W_NS}}}t"))


def _make_blank_paragraph_xml() -> ET.Element:
    paragraph = ET.Element(f"{{{W_NS}}}p")
    p_pr = ET.SubElement(paragraph, f"{{{W_NS}}}pPr")
    spacing = ET.SubElement(p_pr, f"{{{W_NS}}}spacing")
    spacing.set(f"{{{W_NS}}}line", str(int(BODY_LINE_SPACING * 240)))
    spacing.set(f"{{{W_NS}}}lineRule", "auto")
    spacing.set(f"{{{W_NS}}}before", "0")
    spacing.set(f"{{{W_NS}}}after", "0")
    run = ET.SubElement(paragraph, f"{{{W_NS}}}r")
    ET.SubElement(run, f"{{{W_NS}}}t").text = ""
    return paragraph


def _insert_blank_paragraphs_before_heading_xml(xml_bytes: bytes) -> bytes:
    root = _parse_xml(xml_bytes)
    body = root.find(f"{{{W_NS}}}body")
    if body is None:
        return xml_bytes

    new_children: list[ET.Element] = []
    last_paragraph_text = ""

    for child in list(body):
        if child.tag == f"{{{W_NS}}}p":
            level = _heading_level_from_xml_paragraph(child)
            if level is not None and level >= 2 and last_paragraph_text.strip():
                new_children.append(_make_blank_paragraph_xml())
                last_paragraph_text = ""

            new_children.append(child)
            last_paragraph_text = _paragraph_text_from_xml(child)
            continue

        new_children.append(child)

    body[:] = new_children
    return _serialize_xml(root, xml_bytes)


def _normalize_document_footnote_references(xml_bytes: bytes) -> bytes:
    root = _parse_xml(xml_bytes)
    for run in root.findall(f".//{{{W_NS}}}r"):
        if run.find(f"{{{W_NS}}}footnoteReference") is None:
            continue
        r_pr = run.find(f"{{{W_NS}}}rPr")
        if r_pr is None:
            r_pr = ET.Element(f"{{{W_NS}}}rPr")
            run.insert(0, r_pr)
        _set_xml_run_props(
            r_pr,
            east_asia=BODY_ZH_FONT,
            latin=LATIN_FONT,
            size_pt=FOOTNOTE_FONT_SIZE_PT,
            superscript=True,
        )
    return _serialize_xml(root, xml_bytes)


def _apply_body_and_quote_formatting(docx_path: str | Path) -> None:
    doc = Document(docx_path)
    skip_styles = {"Title", "Subtitle", "TOC Heading"}

    for paragraph in _iter_document_paragraphs(doc):
        is_quote = BLOCKQUOTE_MARKER in paragraph.text
        if is_quote:
            for run in paragraph.runs:
                if BLOCKQUOTE_MARKER in run.text:
                    run.text = run.text.replace(BLOCKQUOTE_MARKER, "")
            _set_paragraph_char_indents(
                paragraph,
                left_chars=BLOCKQUOTE_INDENT_CHARS,
                right_chars=BLOCKQUOTE_INDENT_CHARS,
            )

        style_name = paragraph.style.name if paragraph.style is not None else ""
        if style_name in skip_styles:
            for run in paragraph.runs:
                _set_run_color_black(run)
            continue

        level = _heading_level(paragraph)
        if level is not None:
            paragraph.paragraph_format.line_spacing = BODY_LINE_SPACING
            paragraph.paragraph_format.space_before = Pt(0)
            paragraph.paragraph_format.space_after = Pt(0)
            for run in paragraph.runs:
                _set_run_fonts(
                    run,
                    east_asia=BODY_ZH_FONT,
                    latin=LATIN_FONT,
                    size_pt=BODY_FONT_SIZE_PT,
                )
                _set_run_bold(run, True)
            continue

        paragraph.paragraph_format.line_spacing = BODY_LINE_SPACING
        paragraph.paragraph_format.space_before = Pt(0)
        paragraph.paragraph_format.space_after = Pt(0)
        east_asia_font = QUOTE_ZH_FONT if is_quote else BODY_ZH_FONT
        for run in paragraph.runs:
            _set_run_fonts(
                run,
                east_asia=east_asia_font,
                latin=LATIN_FONT,
                size_pt=BODY_FONT_SIZE_PT,
            )

    doc.save(docx_path)


def _set_xml_run_props(
    r_pr: ET.Element,
    *,
    east_asia: str,
    latin: str,
    size_pt: float,
    superscript: bool = False,
) -> None:
    size_val = str(int(size_pt * 2))

    r_fonts = r_pr.find(f"{{{W_NS}}}rFonts")
    if r_fonts is None:
        r_fonts = ET.Element(f"{{{W_NS}}}rFonts")
        r_pr.insert(0, r_fonts)

    r_fonts.set(f"{{{W_NS}}}ascii", latin)
    r_fonts.set(f"{{{W_NS}}}hAnsi", latin)
    r_fonts.set(f"{{{W_NS}}}cs", latin)
    r_fonts.set(f"{{{W_NS}}}eastAsia", east_asia)

    color = r_pr.find(f"{{{W_NS}}}color")
    if color is None:
        color = ET.Element(f"{{{W_NS}}}color")
        r_pr.append(color)
    color.set(f"{{{W_NS}}}val", FONT_COLOR_BLACK)
    for attr in (
        f"{{{W_NS}}}themeColor",
        f"{{{W_NS}}}themeTint",
        f"{{{W_NS}}}themeShade",
    ):
        if attr in color.attrib:
            del color.attrib[attr]

    sz = r_pr.find(f"{{{W_NS}}}sz")
    if sz is None:
        sz = ET.Element(f"{{{W_NS}}}sz")
        r_pr.append(sz)
    sz.set(f"{{{W_NS}}}val", size_val)

    sz_cs = r_pr.find(f"{{{W_NS}}}szCs")
    if sz_cs is None:
        sz_cs = ET.Element(f"{{{W_NS}}}szCs")
        r_pr.append(sz_cs)
    sz_cs.set(f"{{{W_NS}}}val", size_val)

    if superscript:
        vert_align = r_pr.find(f"{{{W_NS}}}vertAlign")
        if vert_align is None:
            vert_align = ET.Element(f"{{{W_NS}}}vertAlign")
            r_pr.append(vert_align)
        vert_align.set(f"{{{W_NS}}}val", "superscript")


def _ensure_xml_run_fonts_and_color(xml_bytes: bytes, *, east_asia: str, latin: str) -> bytes:
    root = _parse_xml(xml_bytes)
    for run in root.findall(f".//{{{W_NS}}}r"):
        r_pr = run.find(f"{{{W_NS}}}rPr")
        if r_pr is None:
            r_pr = ET.Element(f"{{{W_NS}}}rPr")
            run.insert(0, r_pr)
        _set_xml_run_props(
            r_pr,
            east_asia=east_asia,
            latin=latin,
            size_pt=BODY_FONT_SIZE_PT,
        )

    return _serialize_xml(root, xml_bytes)


def _normalize_footnotes_xml(xml_bytes: bytes) -> bytes:
    root = _parse_xml(xml_bytes)

    for footnote in root.findall(f"{{{W_NS}}}footnote"):
        if footnote.get(f"{{{W_NS}}}type") is not None:
            continue

        for paragraph in footnote.findall(f"{{{W_NS}}}p"):
            p_pr = paragraph.find(f"{{{W_NS}}}pPr")
            if p_pr is None:
                p_pr = ET.Element(f"{{{W_NS}}}pPr")
                paragraph.insert(0, p_pr)

            spacing = p_pr.find(f"{{{W_NS}}}spacing")
            if spacing is None:
                spacing = ET.Element(f"{{{W_NS}}}spacing")
                p_pr.append(spacing)
            spacing.set(f"{{{W_NS}}}line", "240")
            spacing.set(f"{{{W_NS}}}lineRule", "auto")
            spacing.set(f"{{{W_NS}}}before", "0")
            spacing.set(f"{{{W_NS}}}after", "0")

            ind = p_pr.find(f"{{{W_NS}}}ind")
            if ind is None:
                ind = ET.Element(f"{{{W_NS}}}ind")
                p_pr.append(ind)
            ind.set(f"{{{W_NS}}}left", "0")
            ind.set(f"{{{W_NS}}}firstLine", "0")
            ind.set(f"{{{W_NS}}}hanging", "0")

            runs = paragraph.findall(f"{{{W_NS}}}r")
            for idx, run in enumerate(runs):
                r_pr = run.find(f"{{{W_NS}}}rPr")
                if r_pr is None:
                    r_pr = ET.Element(f"{{{W_NS}}}rPr")
                    run.insert(0, r_pr)

                has_footnote_ref = run.find(f"{{{W_NS}}}footnoteRef") is not None
                _set_xml_run_props(
                    r_pr,
                    east_asia=BODY_ZH_FONT,
                    latin=LATIN_FONT,
                    size_pt=FOOTNOTE_FONT_SIZE_PT,
                    superscript=has_footnote_ref,
                )

                if has_footnote_ref:
                    while idx + 1 < len(runs):
                        next_run = runs[idx + 1]
                        texts = next_run.findall(f"{{{W_NS}}}t")
                        if not texts:
                            break
                        joined = "".join(text.text or "" for text in texts)
                        if joined.strip():
                            break
                        paragraph.remove(next_run)
                        runs.pop(idx + 1)

                    if idx + 1 < len(runs):
                        next_run = runs[idx + 1]
                        texts = next_run.findall(f"{{{W_NS}}}t")
                        if texts:
                            first_text = texts[0]
                            first_text.text = f" {(first_text.text or '').lstrip()}"

    return _serialize_xml(root, xml_bytes)


def _apply_footnote_fonts(docx_path: str | Path) -> None:
    docx = Path(docx_path)

    with zipfile.ZipFile(docx, "r") as zf:
        files = {name: zf.read(name) for name in zf.namelist()}

    document_path = "word/document.xml"
    if document_path in files:
        files[document_path] = _insert_blank_paragraphs_before_heading_xml(files[document_path])
        files[document_path] = _normalize_document_footnote_references(files[document_path])

    footnotes_path = "word/footnotes.xml"
    if footnotes_path in files:
        files[footnotes_path] = _normalize_footnotes_xml(files[footnotes_path])

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)

    docx.write_bytes(buffer.getvalue())


def compile_md_to_docx(input_path: str | Path, output_path: str | Path) -> dict:
    """ScholarMD → docx（通过 pandoc）。"""
    inp, out = Path(input_path), Path(output_path)
    source_text = inp.read_text(encoding="utf-8")
    normalized_text = _normalize_markdown_heading_levels(source_text)
    marked_text = _mark_markdown_blockquotes(normalized_text)

    with tempfile.TemporaryDirectory() as tmpdir:
        marked_input = Path(tmpdir) / inp.name
        marked_input.write_text(marked_text, encoding="utf-8")
        args = [str(marked_input), "-o", str(out), "--from=markdown", "--to=docx"]

        # 可选：reference.docx 模板
        ref = _data_dir() / "reference.docx"
        if ref.exists():
            args += [f"--reference-doc={ref}"]

        # 可选：Lua filter
        lua = _data_dir() / "scholarly.lua"
        if lua.exists():
            args += [f"--lua-filter={lua}"]

        _run_pandoc(args)

    _apply_body_and_quote_formatting(out)
    _apply_footnote_fonts(out)
    _add_superscript_to_footnote_runs(out)
    return {"status": "ok", "output": str(out)}


def decompile_docx_to_md(input_path: str | Path, output_path: str | Path) -> dict:
    """docx → ScholarMD（通过 pandoc）。"""
    inp, out = Path(input_path), Path(output_path)
    args = [
        str(inp), "-o", str(out),
        "--from=docx", "--to=markdown",
        "--wrap=none", "--extract-media=."
    ]
    _run_pandoc(args)
    return {"status": "ok", "output": str(out)}
