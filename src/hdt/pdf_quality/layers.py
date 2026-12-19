# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""PDF text-layer classification and invisible-layer stripping.

``PDFQualityEngine`` scores whether a PDF has text; it cannot tell a real text layer from the
invisible OCR layer that scanners and OCR tools stack on a page image (PDF text render mode 3),
nor see a page that carries both a visible layer and such an OCR layer. Extractors that read
every layer then emit the page text twice. This module answers that question per page and can
write a normalized copy with the invisible text removed.

It never modifies or moves the input. ``strip_invisible_layer`` refuses to write over its source.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    try:
        import pymupdf as fitz  # PyMuPDF >= 1.24.3; avoids the deprecated 'fitz' alias warning
    except ImportError:
        import fitz  # older PyMuPDF
    HAS_FITZ = True
except ImportError:  # pragma: no cover
    HAS_FITZ = False

# Same cut-off the downstream evaluation uses: more than 5 % invisible characters is a layer, not noise.
INVISIBLE_FRACTION = 0.05

PAGE_KINDS = ("native", "ocr_invisible_only", "mixed_layers", "image_only", "empty")


def classify_page(page) -> Dict[str, Any]:
    visible = invisible = 0
    for trace in page.get_texttrace():
        count = len(trace.get("chars", ()))
        if trace.get("type") == 0 and float(trace.get("opacity", 1.0)) > 0:
            visible += count
        else:
            invisible += count
    total = visible + invisible
    if total == 0:
        kind = "image_only" if page.get_images() else "empty"
    elif invisible / total <= INVISIBLE_FRACTION:
        kind = "native"
    elif visible / total <= INVISIBLE_FRACTION:
        kind = "ocr_invisible_only"
    else:
        kind = "mixed_layers"
    return {"kind": kind, "visible_chars": visible, "invisible_chars": invisible}


def classify_pdf_layers(pdf_path: Path, max_pages: Optional[int] = None) -> Dict[str, Any]:
    """Per-page layer kind plus a document verdict (the most common page kind)."""
    if not HAS_FITZ:
        raise ImportError("需要安装 PyMuPDF: pip install PyMuPDF")
    pages: List[Dict[str, Any]] = []
    with fitz.open(str(pdf_path)) as doc:
        limit = doc.page_count if max_pages is None else min(max_pages, doc.page_count)
        step = max(1, doc.page_count // limit) if limit else 1
        for index in range(0, doc.page_count, step):
            if len(pages) >= limit:
                break
            info = classify_page(doc[index])
            info["page"] = index
            pages.append(info)
        page_count = doc.page_count
    counts = {kind: sum(1 for page in pages if page["kind"] == kind) for kind in PAGE_KINDS}
    verdict = max(counts, key=lambda kind: counts[kind]) if pages else "empty"
    return {
        "file": str(pdf_path),
        "page_count": page_count,
        "pages_checked": len(pages),
        "page_kinds": counts,
        "verdict": verdict,
        "has_invisible_layer": counts["ocr_invisible_only"] + counts["mixed_layers"] > 0,
        "pages": pages,
    }


# ----------------------------------------------------------------- content stream rewrite

_WHITESPACE = b" \t\r\n\x0c\x00"
_DELIMITERS = b"()<>[]{}/%"


def _skip_string(data: bytes, i: int) -> int:
    depth = 0
    while i < len(data):
        byte = data[i]
        if byte == 0x5C:  # backslash escapes the next byte
            i += 2
            continue
        if byte == 0x28:
            depth += 1
        elif byte == 0x29:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return i


def _tokens(data: bytes):
    """Yield (kind, start, end). kind is 'op' for operators, 'operand' for everything else."""
    i, n = 0, len(data)
    while i < n:
        byte = data[i]
        if byte in _WHITESPACE:
            i += 1
        elif byte == 0x25:  # comment
            while i < n and data[i] not in b"\r\n":
                i += 1
        elif byte == 0x28:
            end = _skip_string(data, i)
            yield "operand", i, end
            i = end
        elif data[i:i + 2] == b"<<":
            depth, j = 0, i
            while j < n:
                if data[j:j + 2] == b"<<":
                    depth += 1
                    j += 2
                elif data[j:j + 2] == b">>":
                    depth -= 1
                    j += 2
                    if depth == 0:
                        break
                else:
                    j += 1
            yield "operand", i, j
            i = j
        elif byte == 0x3C:
            j = data.find(b">", i)
            j = n if j < 0 else j + 1
            yield "operand", i, j
            i = j
        elif byte == 0x5B:  # array, possibly containing strings with brackets
            depth, j = 0, i
            while j < n:
                if data[j] == 0x28:
                    j = _skip_string(data, j)
                    continue
                if data[j] == 0x5B:
                    depth += 1
                elif data[j] == 0x5D:
                    depth -= 1
                    if depth == 0:
                        j += 1
                        break
                j += 1
            yield "operand", i, j
            i = j
        elif byte == 0x2F:  # name
            j = i + 1
            while j < n and data[j] not in _WHITESPACE and data[j] not in _DELIMITERS:
                j += 1
            yield "operand", i, j
            i = j
        elif byte in b"{}":
            i += 1
        else:
            j = i
            while j < n and data[j] not in _WHITESPACE and data[j] not in _DELIMITERS:
                j += 1
            word = data[i:j]
            is_number = word.replace(b".", b"", 1).lstrip(b"+-").isdigit()
            yield ("operand" if is_number else "op"), i, j
            i = j


def strip_render_mode_3(content: bytes) -> Dict[str, Any]:
    """Remove text-showing operators executed while text render mode is 3 (invisible).

    Returns {"content", "removed_ops", "shift_risk"}. ``shift_risk`` is true when visible text
    follows removed invisible text inside the same text object, whose glyph advance would have
    moved it; callers should not use the rewritten stream in that case.
    """
    out = bytearray()
    cursor = 0
    mode = 0
    mode_stack: List[int] = []
    operands: List[tuple] = []
    removed = 0
    removed_in_text_object = False
    shift_risk = False
    in_text_object = False
    pending_inline_image_end = -1

    for kind, start, end in _tokens(content):
        if start < pending_inline_image_end:
            continue
        if kind == "operand":
            operands.append((start, end))
            continue
        op = content[start:end]
        if op == b"BI":
            marker = content.find(b"EI", end)
            pending_inline_image_end = len(content) if marker < 0 else marker + 2
            operands = []
            continue
        if op == b"q":
            mode_stack.append(mode)
        elif op == b"Q":
            mode = mode_stack.pop() if mode_stack else 0
        elif op == b"BT":
            in_text_object, removed_in_text_object = True, False
        elif op == b"ET":
            in_text_object = False
        elif op == b"Tr" and operands:
            try:
                mode = int(content[operands[-1][0]:operands[-1][1]])
            except ValueError:
                pass
        elif op in (b"Tj", b"TJ", b"'", b'"') and operands:
            if mode == 3:
                first = operands[-3][0] if op == b'"' and len(operands) >= 3 else operands[-1][0]
                out += content[cursor:first]
                out += b"T* " if op in (b"'", b'"') else b""
                cursor = end
                removed += 1
                removed_in_text_object = in_text_object
            elif removed_in_text_object:
                shift_risk = True
        operands = []
    out += content[cursor:]
    return {"content": bytes(out), "removed_ops": removed, "shift_risk": shift_risk}


def strip_invisible_layer(src: Path, dst: Path, pages: Optional[List[int]] = None) -> Dict[str, Any]:
    """Write ``dst`` with invisible (render mode 3) text removed from page content streams.

    Returns a report with per-page results and a re-check of what remains, so a page whose text
    sits somewhere this rewrite does not reach (e.g. inside a form XObject) shows up as
    ``invisible_chars_after > 0`` rather than being assumed clean.
    """
    if not HAS_FITZ:
        raise ImportError("需要安装 PyMuPDF: pip install PyMuPDF")
    src, dst = Path(src), Path(dst)
    if src.resolve() == dst.resolve():
        raise ValueError("拒绝覆盖原文件: dst 必须与 src 不同")
    report_pages: List[Dict[str, Any]] = []
    with fitz.open(str(src)) as doc:
        targets = range(doc.page_count) if pages is None else pages
        for index in targets:
            page = doc[index]
            before = classify_page(page)
            entry = {"page": index, "kind_before": before["kind"], "invisible_chars_before": before["invisible_chars"]}
            if before["invisible_chars"] == 0:
                entry["action"] = "unchanged"
                report_pages.append(entry)
                continue
            page.clean_contents()
            xrefs = page.get_contents()
            if len(xrefs) != 1:
                entry["action"] = "skipped_multiple_content_streams"
                report_pages.append(entry)
                continue
            result = strip_render_mode_3(doc.xref_stream(xrefs[0]))
            if result["shift_risk"]:
                entry["action"] = "skipped_position_shift_risk"
                report_pages.append(entry)
                continue
            doc.update_stream(xrefs[0], result["content"])
            after = classify_page(doc[index])
            entry.update(
                action="stripped",
                removed_ops=result["removed_ops"],
                invisible_chars_after=after["invisible_chars"],
                visible_chars_before=before["visible_chars"],
                visible_chars_after=after["visible_chars"],
                kind_after=after["kind"],
            )
            report_pages.append(entry)
        dst.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(dst), garbage=3, deflate=True)
    stripped = [page for page in report_pages if page["action"] == "stripped"]
    return {
        "source": str(src),
        "output": str(dst),
        "pages_stripped": len(stripped),
        "pages_skipped": sum(1 for page in report_pages if page["action"].startswith("skipped")),
        "visible_text_preserved": all(page["visible_chars_after"] == page["visible_chars_before"] for page in stripped),
        "invisible_chars_remaining": sum(page.get("invisible_chars_after", 0) for page in stripped),
        "pages": report_pages,
    }
