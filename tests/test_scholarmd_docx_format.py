# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
from __future__ import annotations

import shutil
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from docx import Document

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hdt.scholarmd.pandoc_wrapper import (
    BLOCKQUOTE_MARKER,
    BODY_FONT_SIZE_PT,
    BODY_LINE_SPACING,
    BODY_ZH_FONT,
    FOOTNOTE_FONT_SIZE_PT,
    FOOTNOTE_LINE_SPACING,
    FONT_COLOR_BLACK,
    LATIN_FONT,
    QUOTE_ZH_FONT,
    compile_md_to_docx,
)


def test_compile_docx_applies_body_quote_and_footnote_fonts(tmp_path):
    if shutil.which("pandoc") is None:
        return

    source = tmp_path / "paper.md"
    output = tmp_path / "paper.docx"
    source.write_text(
        "# 标题\n\n"
        "## 小节标题\n\n"
        "### 三级标题\n\n"
        "正文中文 English body[^1]\n\n"
        "> 引用中文 English quote\n\n"
        "# 结论标题\n\n"
        "[^1]: 脚注中文 English footnote\n",
        encoding="utf-8",
    )

    compile_md_to_docx(source, output)

    doc = Document(output)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    heading_para = next(p for p in doc.paragraphs if p.text == "标题")
    subheading_para = next(p for p in doc.paragraphs if p.text == "小节标题")
    level3_para = next(p for p in doc.paragraphs if p.text == "三级标题")
    conclusion_para = next(p for p in doc.paragraphs if p.text == "结论标题")
    body_para = next(p for p in doc.paragraphs if "English body" in p.text)
    quote_para = next(p for p in doc.paragraphs if "English quote" in p.text)

    assert heading_para.style.name == "Heading 1"
    assert heading_para.paragraph_format.line_spacing == BODY_LINE_SPACING
    assert heading_para.paragraph_format.space_after.pt == 0
    heading_color = heading_para.runs[0]._element.rPr.color
    assert heading_color.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val") == FONT_COLOR_BLACK
    heading_fonts = heading_para.runs[0]._element.rPr.rFonts
    assert heading_fonts.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}ascii") == LATIN_FONT
    assert heading_fonts.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}eastAsia") == BODY_ZH_FONT
    heading_size = heading_para.runs[0]._element.rPr.sz
    assert heading_size.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val") == str(int(BODY_FONT_SIZE_PT * 2))
    assert heading_para.runs[0].bold is True

    assert subheading_para.style.name == "Heading 2"
    assert subheading_para.paragraph_format.line_spacing == BODY_LINE_SPACING
    assert subheading_para.paragraph_format.space_after.pt == 0
    subheading_fonts = subheading_para.runs[0]._element.rPr.rFonts
    assert subheading_fonts.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}ascii") == LATIN_FONT
    assert subheading_fonts.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}eastAsia") == BODY_ZH_FONT
    subheading_size = subheading_para.runs[0]._element.rPr.sz
    assert subheading_size.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val") == str(int(BODY_FONT_SIZE_PT * 2))
    assert subheading_para.runs[0].bold is True

    assert level3_para.style.name == "Heading 3"
    level3_size = level3_para.runs[0]._element.rPr.sz
    assert level3_size.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val") == str(int(BODY_FONT_SIZE_PT * 2))
    assert level3_para.runs[0].bold is True

    assert conclusion_para.style.name == "Heading 2"
    conclusion_size = conclusion_para.runs[0]._element.rPr.sz
    assert conclusion_size.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val") == str(int(BODY_FONT_SIZE_PT * 2))
    assert conclusion_para.runs[0].bold is True

    body_fonts = body_para.runs[0]._element.rPr.rFonts
    assert body_fonts.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}ascii") == LATIN_FONT
    assert body_fonts.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}eastAsia") == BODY_ZH_FONT
    body_size = body_para.runs[0]._element.rPr.sz
    assert body_size.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val") == str(int(BODY_FONT_SIZE_PT * 2))
    body_color = body_para.runs[0]._element.rPr.color
    assert body_color.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val") == FONT_COLOR_BLACK
    assert body_para.paragraph_format.line_spacing == BODY_LINE_SPACING
    assert body_para.paragraph_format.space_before.pt == 0
    assert body_para.paragraph_format.space_after.pt == 0
    body_footnote_ref_run = next(run for run in body_para.runs if run._element.find(".//w:footnoteReference", ns) is not None)
    body_ref_rpr = body_footnote_ref_run._element.rPr
    assert body_ref_rpr.sz.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val") == str(int(FOOTNOTE_FONT_SIZE_PT * 2))
    assert body_ref_rpr.vertAlign.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val") == "superscript"

    quote_fonts = quote_para.runs[0]._element.rPr.rFonts
    assert quote_fonts.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}ascii") == LATIN_FONT
    assert quote_fonts.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}eastAsia") == QUOTE_ZH_FONT
    quote_size = quote_para.runs[0]._element.rPr.sz
    assert quote_size.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val") == str(int(BODY_FONT_SIZE_PT * 2))
    quote_color = quote_para.runs[0]._element.rPr.color
    assert quote_color.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val") == FONT_COLOR_BLACK
    assert BLOCKQUOTE_MARKER not in quote_para.text
    assert quote_para.paragraph_format.line_spacing == BODY_LINE_SPACING
    assert quote_para.paragraph_format.space_before.pt == 0
    assert quote_para.paragraph_format.space_after.pt == 0

    quote_ind = quote_para._p.pPr.ind
    assert quote_ind.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}leftChars") == "200"
    assert quote_ind.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}rightChars") == "200"

    with zipfile.ZipFile(output) as zf:
        footnotes_root = ET.fromstring(zf.read("word/footnotes.xml"))

    footnote = next(
        fn
        for fn in footnotes_root.findall("w:footnote", ns)
        if "脚注中文" in "".join(t.text or "" for t in fn.findall(".//w:t", ns))
    )
    footnote_rfonts = footnote.find(".//w:rFonts", ns)
    assert footnote_rfonts is not None
    assert footnote_rfonts.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}ascii") == LATIN_FONT
    assert footnote_rfonts.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}eastAsia") == BODY_ZH_FONT
    footnote_size = footnote.find(".//w:sz", ns)
    assert footnote_size is not None
    assert footnote_size.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val") == str(int(FOOTNOTE_FONT_SIZE_PT * 2))
    footnote_color = footnote.find(".//w:color", ns)
    assert footnote_color is not None
    assert footnote_color.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val") == FONT_COLOR_BLACK
    footnote_spacing = footnote.find(".//w:pPr/w:spacing", ns)
    assert footnote_spacing is not None
    assert footnote_spacing.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}line") == str(int(FOOTNOTE_LINE_SPACING * 240))
    assert footnote_spacing.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}before") == "0"
    assert footnote_spacing.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}after") == "0"
    footnote_ind = footnote.find(".//w:pPr/w:ind", ns)
    assert footnote_ind is not None
    assert footnote_ind.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}left") == "0"
    assert footnote_ind.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}firstLine") == "0"

    footnote_runs = footnote.findall(".//w:p[1]/w:r", ns)
    ref_index = next(i for i, run in enumerate(footnote_runs) if run.find("w:footnoteRef", ns) is not None)
    assert ref_index + 1 < len(footnote_runs)
    next_text = "".join(t.text or "" for t in footnote_runs[ref_index + 1].findall(".//w:t", ns))
    assert next_text.startswith(" ")
    assert not next_text.startswith("  ")

    heading_indexes = {p.text: i for i, p in enumerate(doc.paragraphs) if p.text in {"小节标题", "三级标题", "结论标题"}}
    for text, idx in heading_indexes.items():
        assert idx > 0
        assert doc.paragraphs[idx - 1].text == "", text


def test_first_h1_inside_body_is_demoted_to_heading2(tmp_path):
    if shutil.which("pandoc") is None:
        return

    source = tmp_path / "body_first_heading.md"
    output = tmp_path / "body_first_heading.docx"
    source.write_text(
        "导言段落。\n\n"
        "# 结论标题\n\n"
        "后续正文。\n",
        encoding="utf-8",
    )

    compile_md_to_docx(source, output)

    doc = Document(output)
    conclusion_para = next(p for p in doc.paragraphs if p.text == "结论标题")
    assert conclusion_para.style.name == "Heading 2"
    conclusion_size = conclusion_para.runs[0]._element.rPr.sz
    assert conclusion_size.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val") == str(int(BODY_FONT_SIZE_PT * 2))
