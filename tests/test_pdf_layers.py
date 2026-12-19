# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
from __future__ import annotations

import pytest

fitz = pytest.importorskip("fitz")

from hdt.pdf_quality.layers import classify_pdf_layers, strip_invisible_layer, strip_render_mode_3

TEXT = "The quick brown fox jumps over the lazy dog while the committee reads the long report."


def make_pdf(path, *, visible=True, invisible=False):
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    if visible:
        page.insert_text((50, 100), TEXT, fontsize=9)
    if invisible:
        page.insert_text((50, 300), TEXT, fontsize=9, render_mode=3)
    doc.save(str(path))
    doc.close()
    return path


def test_classifies_native_scan_layer_and_mixed(tmp_path):
    assert classify_pdf_layers(make_pdf(tmp_path / "a.pdf"))["verdict"] == "native"
    scan = classify_pdf_layers(make_pdf(tmp_path / "b.pdf", visible=False, invisible=True))
    assert scan["verdict"] == "ocr_invisible_only" and scan["has_invisible_layer"]
    mixed = classify_pdf_layers(make_pdf(tmp_path / "c.pdf", visible=True, invisible=True))
    assert mixed["verdict"] == "mixed_layers" and mixed["has_invisible_layer"]


def test_strip_keeps_visible_text_and_removes_only_invisible(tmp_path):
    src = make_pdf(tmp_path / "mixed.pdf", visible=True, invisible=True)
    dst = tmp_path / "out" / "mixed.pdf"
    report = strip_invisible_layer(src, dst)
    assert report["pages_stripped"] == 1
    assert report["visible_text_preserved"] is True
    assert report["invisible_chars_remaining"] == 0
    with fitz.open(str(dst)) as doc:
        assert doc[0].get_text().split() == TEXT.split()
    assert classify_pdf_layers(dst)["verdict"] == "native"


def test_strip_never_overwrites_source_and_leaves_it_unchanged(tmp_path):
    src = make_pdf(tmp_path / "mixed.pdf", visible=True, invisible=True)
    before = src.read_bytes()
    with pytest.raises(ValueError):
        strip_invisible_layer(src, src)
    strip_invisible_layer(src, tmp_path / "copy.pdf")
    assert src.read_bytes() == before


def test_content_stream_rewrite_handles_state_strings_and_quote_operators():
    stream = (
        b"BT /F1 9 Tf 10 10 Td (visible) Tj ET\n"
        b"q BT 3 Tr (hidden \\) with paren) Tj [(a) -20 (b)] TJ (c) ' ET Q\n"
        b"BT (after Q is visible again) Tj ET"
    )
    result = strip_render_mode_3(stream)
    text = result["content"]
    assert b"visible" in text and b"after Q is visible again" in text
    assert b"hidden" not in text and b"(a)" not in text and b"(c)" not in text
    assert result["removed_ops"] == 3 and result["shift_risk"] is False


def test_visible_text_after_removed_text_in_same_object_is_flagged():
    stream = b"BT 3 Tr (hidden) Tj 0 Tr (shown) Tj ET"
    assert strip_render_mode_3(stream)["shift_risk"] is True
