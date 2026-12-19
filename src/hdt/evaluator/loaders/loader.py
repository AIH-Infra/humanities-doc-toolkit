# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""Load ground truth and sample files from various formats."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Tuple


def load_text(path: str) -> Tuple[str, Dict[str, Any]]:
    """Load text content from .txt, .md, or .pdf. Returns (text, metadata)."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"文件不存在: {path}")

    meta: Dict[str, Any] = {"source": str(p), "format": p.suffix.lower()}

    if p.suffix.lower() == ".pdf":
        return _load_pdf(p, meta)
    else:
        text = p.read_text(encoding="utf-8")
        return text, meta


def _load_pdf(p: Path, meta: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    """Extract embedded text layer from PDF using PyMuPDF."""
    try:
        import pymupdf as fitz  # PyMuPDF >= 1.24.3; avoids the deprecated 'fitz' alias warning
    except ImportError:
        import fitz  # older PyMuPDF
    doc = fitz.open(str(p))
    meta["page_count"] = len(doc)
    pages = []
    for i, page in enumerate(doc):
        pages.append(page.get_text())
    doc.close()
    return "\n".join(pages), meta


def split_by_pages(text: str) -> List[Dict[str, Any]]:
    """Split text by page anchors {n} or <!-- Page: X -->. Returns list of page dicts."""
    machine_anchor = re.compile(r'^\{(\d+)\}\s*$', re.MULTILINE)
    human_anchor = re.compile(r'<!--\s*Page:\s*(.+?)\s*-->')

    pages: List[Dict[str, Any]] = []
    parts = machine_anchor.split(text)

    if len(parts) <= 1:
        # No machine anchors, try splitting by human anchors
        return _split_by_human_anchors(text)

    # parts = [before_first_anchor, idx0, content0, idx1, content1, ...]
    for i in range(1, len(parts), 2):
        page_idx = int(parts[i])
        content = parts[i + 1] if i + 1 < len(parts) else ""
        human_match = human_anchor.search(content)
        pages.append({
            "index": page_idx,
            "label": human_match.group(1).strip() if human_match else str(page_idx),
            "content": content.strip(),
        })
    return pages


def _split_by_human_anchors(text: str) -> List[Dict[str, Any]]:
    """Fallback: split by <!-- Page: X --> only."""
    pattern = re.compile(r'<!--\s*Page:\s*(.+?)\s*-->')
    parts = pattern.split(text)
    pages: List[Dict[str, Any]] = []
    for i in range(1, len(parts), 2):
        label = parts[i].strip()
        content = parts[i + 1] if i + 1 < len(parts) else ""
        pages.append({"index": i // 2, "label": label, "content": content.strip()})
    return pages


def load_contexture_meta(text: str) -> Dict[str, Any]:
    """Extract Contexture metadata from YAML front matter or embedded comments."""
    meta: Dict[str, Any] = {}
    # YAML front matter
    fm = re.match(r'^---\s*\n(.*?)\n---\s*\n', text, re.DOTALL)
    if fm:
        import yaml
        try:
            meta["front_matter"] = yaml.safe_load(fm.group(1)) or {}
        except Exception:
            pass
    # Contexture processing comments
    for m in re.finditer(r'<!--\s*contexture:(\w+):\s*(.+?)\s*-->', text):
        meta.setdefault("contexture", {})[m.group(1)] = m.group(2)
    return meta
