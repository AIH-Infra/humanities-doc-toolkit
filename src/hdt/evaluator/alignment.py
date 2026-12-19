# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""Text alignment between ground truth and OCR output."""
from __future__ import annotations

import difflib
from typing import Any, Dict, List, Tuple

from .loaders.loader import split_by_pages


def align_by_pages(gt_text: str, sample_text: str) -> List[Dict[str, Any]]:
    """Align ground truth and sample by page anchors. Falls back to sequential."""
    gt_pages = split_by_pages(gt_text)
    sample_pages = split_by_pages(sample_text)

    if gt_pages and sample_pages:
        return _anchor_align(gt_pages, sample_pages)
    return _sequential_align(gt_text, sample_text)


def _anchor_align(
    gt_pages: List[Dict[str, Any]],
    sample_pages: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Align pages by matching page index/label."""
    sample_map = {}
    for sp in sample_pages:
        sample_map[sp["index"]] = sp
        sample_map[sp["label"]] = sp

    aligned = []
    for gp in gt_pages:
        match = sample_map.get(gp["index"]) or sample_map.get(gp["label"])
        aligned.append({
            "page_index": gp["index"],
            "page_label": gp["label"],
            "gt": gp["content"],
            "sample": match["content"] if match else "",
            "matched": match is not None,
        })
    return aligned


def _sequential_align(gt_text: str, sample_text: str) -> List[Dict[str, Any]]:
    """Fallback: treat entire texts as single page pair."""
    return [{
        "page_index": 0,
        "page_label": "full",
        "gt": gt_text,
        "sample": sample_text,
        "matched": True,
    }]


def align_paragraphs(gt: str, sample: str) -> List[Tuple[str, str]]:
    """Align paragraphs between two texts using SequenceMatcher."""
    gt_paras = [p.strip() for p in gt.split("\n\n") if p.strip()]
    sample_paras = [p.strip() for p in sample.split("\n\n") if p.strip()]

    sm = difflib.SequenceMatcher(None, gt_paras, sample_paras)
    pairs = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for k in range(i2 - i1):
                pairs.append((gt_paras[i1 + k], sample_paras[j1 + k]))
        elif op == "replace":
            gt_chunk = "\n\n".join(gt_paras[i1:i2])
            sa_chunk = "\n\n".join(sample_paras[j1:j2])
            pairs.append((gt_chunk, sa_chunk))
        elif op == "delete":
            pairs.append(("\n\n".join(gt_paras[i1:i2]), ""))
        elif op == "insert":
            pairs.append(("", "\n\n".join(sample_paras[j1:j2])))
    return pairs
