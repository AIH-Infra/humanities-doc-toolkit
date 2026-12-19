# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""Annotation checks: marginal notes, inline notes, footnotes."""
from __future__ import annotations

import re
from typing import Any, Dict, List


# Marginal note patterns (from Contexture spec)
MARGINAL_PATTERNS = {
    "版心叶码": re.compile(r'[卷叶第页]'),
    "stephanus": re.compile(r'^\d{3,4}[a-e]\d*$'),
    "bekker": re.compile(r'^\d{4}[ab]\d+$'),
    "line_number": re.compile(r'^\d{1,4}$'),
}


def extract_footnotes(text: str) -> List[str]:
    """Extract Markdown footnote definitions."""
    return re.findall(r'^\[\^(\w+)\]:', text, re.MULTILINE)


def extract_footnote_refs(text: str) -> List[str]:
    """Extract Markdown footnote references."""
    return re.findall(r'\[\^(\w+)\](?!:)', text)


def check_annotations(sample_text: str, gt_text: str = "") -> Dict[str, Any]:
    """Check footnote integrity and annotation markers."""
    sa_defs = set(extract_footnotes(sample_text))
    sa_refs = set(extract_footnote_refs(sample_text))
    issues: List[Dict[str, str]] = []

    # Orphan refs (referenced but not defined)
    orphans = sa_refs - sa_defs
    if orphans:
        issues.append({"type": "orphan_refs", "detail": f"引用但未定义的脚注: {sorted(orphans)}"})

    # Unused defs
    unused = sa_defs - sa_refs
    if unused:
        issues.append({"type": "unused_defs", "detail": f"定义但未引用的脚注: {sorted(unused)}"})

    result: Dict[str, Any] = {
        "footnote_defs": len(sa_defs),
        "footnote_refs": len(sa_refs),
        "issues": issues,
    }

    if gt_text:
        gt_defs = set(extract_footnotes(gt_text))
        matched = len(sa_defs & gt_defs)
        result["gt_footnote_defs"] = len(gt_defs)
        result["matched_defs"] = matched
        result["accuracy"] = round(matched / len(gt_defs), 4) if gt_defs else 1.0
    else:
        result["accuracy"] = max(0, 1.0 - 0.1 * len(issues))

    result["score"] = round(result["accuracy"] * max(0, 1.0 - 0.05 * len(issues)), 4)
    return result
