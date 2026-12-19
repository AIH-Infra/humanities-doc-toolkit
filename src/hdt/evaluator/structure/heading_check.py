# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""Heading hierarchy checks."""
from __future__ import annotations

import re
from typing import Any, Dict, List


def extract_headings(text: str) -> List[Dict[str, Any]]:
    """Extract Markdown headings with level and content."""
    results = []
    for m in re.finditer(r'^(#{1,6})\s+(.+)$', text, re.MULTILINE):
        results.append({"level": len(m.group(1)), "text": m.group(2).strip(), "pos": m.start()})
    return results


def check_headings(sample_text: str, gt_text: str = "") -> Dict[str, Any]:
    """Compare heading structure between sample and ground truth."""
    sample_h = extract_headings(sample_text)
    issues: List[Dict[str, str]] = []

    # Level jump check (e.g. # -> ### skipping ##)
    for i in range(1, len(sample_h)):
        if sample_h[i]["level"] > sample_h[i - 1]["level"] + 1:
            issues.append({
                "type": "level_skip",
                "detail": f"标题层级跳跃: H{sample_h[i-1]['level']} -> H{sample_h[i]['level']} at '{sample_h[i]['text'][:30]}'",
            })

    if not gt_text:
        return {"sample_headings": len(sample_h), "issues": issues, "score": max(0, 1.0 - 0.05 * len(issues))}

    gt_h = extract_headings(gt_text)
    gt_texts = [h["text"] for h in gt_h]
    sa_texts = [h["text"] for h in sample_h]

    matched = sum(1 for t in gt_texts if t in sa_texts)
    accuracy = matched / len(gt_texts) if gt_texts else 1.0

    if len(sample_h) != len(gt_h):
        issues.append({"type": "count_mismatch", "detail": f"底本 {len(gt_h)} 个标题, 样本 {len(sample_h)} 个"})

    return {
        "gt_headings": len(gt_h),
        "sample_headings": len(sample_h),
        "matched": matched,
        "accuracy": round(accuracy, 4),
        "issues": issues,
        "score": round(accuracy * max(0, 1.0 - 0.05 * len(issues)), 4),
    }
