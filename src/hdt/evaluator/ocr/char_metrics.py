# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""Character-level metrics: CER, WER, confusion matrix."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional


def _load_equiv_table(name: str) -> Dict[str, str]:
    """Load a built-in equivalence table by name."""
    table_dir = Path(__file__).parent / "equiv_tables"
    p = table_dir / f"{name}.json"
    if not p.exists():
        return {}
    with p.open("r", encoding="utf-8") as f:
        return json.load(f)


def normalize_text(text: str, equiv_tables: Optional[List[str]] = None) -> str:
    """Apply equivalence tables to normalize characters."""
    if not equiv_tables:
        return text
    mapping: Dict[str, str] = {}
    for name in equiv_tables:
        mapping.update(_load_equiv_table(name))
    return "".join(mapping.get(c, c) for c in text)


def edit_distance(a: str, b: str) -> int:
    """Levenshtein edit distance."""
    if len(a) < len(b):
        return edit_distance(b, a)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a):
        curr = [i + 1]
        for j, cb in enumerate(b):
            cost = 0 if ca == cb else 1
            curr.append(min(curr[j] + 1, prev[j + 1] + 1, prev[j] + cost))
        prev = curr
    return prev[-1]


def cer(gt: str, sample: str) -> float:
    """Character Error Rate = edit_distance / len(gt)."""
    if not gt:
        return 0.0 if not sample else 1.0
    return edit_distance(gt, sample) / len(gt)


def wer(gt: str, sample: str) -> float:
    """Word Error Rate (space-delimited tokens)."""
    gt_words = gt.split()
    sample_words = sample.split()
    if not gt_words:
        return 0.0 if not sample_words else 1.0
    return edit_distance_seq(gt_words, sample_words) / len(gt_words)


def edit_distance_seq(a: list, b: list) -> int:
    """Edit distance on token sequences."""
    if len(a) < len(b):
        return edit_distance_seq(b, a)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ta in enumerate(a):
        curr = [i + 1]
        for j, tb in enumerate(b):
            cost = 0 if ta == tb else 1
            curr.append(min(curr[j] + 1, prev[j + 1] + 1, prev[j] + cost))
        prev = curr
    return prev[-1]


def confusion_matrix(gt: str, sample: str) -> Dict[str, Dict[str, int]]:
    """Build character confusion matrix from aligned chars."""
    import difflib
    sm = difflib.SequenceMatcher(None, gt, sample)
    matrix: Dict[str, Dict[str, int]] = {}
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "replace":
            gt_seg = gt[i1:i2]
            sa_seg = sample[j1:j2]
            for k in range(min(len(gt_seg), len(sa_seg))):
                gc, sc = gt_seg[k], sa_seg[k]
                if gc != sc:
                    matrix.setdefault(gc, {})
                    matrix[gc][sc] = matrix[gc].get(sc, 0) + 1
    return matrix


def compute_metrics(
    gt: str,
    sample: str,
    equiv_tables: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Compute all character-level metrics for a text pair."""
    gt_n = normalize_text(gt, equiv_tables)
    sa_n = normalize_text(sample, equiv_tables)

    gt_clean = gt_n.replace("\n", "").replace(" ", "")
    sa_clean = sa_n.replace("\n", "").replace(" ", "")

    return {
        "cer": round(cer(gt_clean, sa_clean), 6),
        "wer": round(wer(gt_n, sa_n), 6),
        "gt_chars": len(gt_clean),
        "sample_chars": len(sa_clean),
        "edit_distance": edit_distance(gt_clean, sa_clean),
        "confusion_matrix": confusion_matrix(gt_clean, sa_clean),
    }
