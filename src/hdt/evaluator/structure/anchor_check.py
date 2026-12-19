# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""Page anchor integrity and accuracy checks."""
from __future__ import annotations

import re
from typing import Any, Dict, List


def check_anchors(text: str, gt_text: str = "") -> Dict[str, Any]:
    """Check page anchor completeness and correctness."""
    machine = re.findall(r'^\{(\d+)\}\s*$', text, re.MULTILINE)
    human = re.findall(r'<!--\s*Page:\s*(.+?)\s*-->', text)

    machine_indices = [int(x) for x in machine]
    issues: List[Dict[str, str]] = []

    # Continuity check
    if machine_indices:
        expected = list(range(machine_indices[0], machine_indices[-1] + 1))
        missing = set(expected) - set(machine_indices)
        duplicates = [x for x in machine_indices if machine_indices.count(x) > 1]
        if missing:
            issues.append({"type": "missing_anchor", "detail": f"缺失机器锚点: {sorted(missing)}"})
        if duplicates:
            issues.append({"type": "duplicate_anchor", "detail": f"重复机器锚点: {sorted(set(duplicates))}"})

    # Human anchor presence
    if machine_indices and not human:
        issues.append({"type": "no_human_anchors", "detail": "有机器锚点但缺少人类可读页码标记"})

    # Count mismatch
    if machine_indices and human and len(machine_indices) != len(human):
        issues.append({
            "type": "count_mismatch",
            "detail": f"机器锚点 {len(machine_indices)} 个, 人类标记 {len(human)} 个",
        })

    # Compare with ground truth if available
    gt_score = 1.0
    if gt_text:
        gt_machine = [int(x) for x in re.findall(r'^\{(\d+)\}\s*$', gt_text, re.MULTILINE)]
        gt_human = re.findall(r'<!--\s*Page:\s*(.+?)\s*-->', gt_text)
        if gt_machine:
            matched = len(set(machine_indices) & set(gt_machine))
            gt_score = matched / len(gt_machine) if gt_machine else 1.0
        if gt_human and human:
            label_matched = sum(1 for a, b in zip(gt_human, human) if a.strip() == b.strip())
            label_acc = label_matched / len(gt_human)
            gt_score = min(gt_score, label_acc)

    return {
        "machine_anchor_count": len(machine_indices),
        "human_anchor_count": len(human),
        "issues": issues,
        "accuracy_vs_gt": round(gt_score, 4),
        "score": round(gt_score * (1.0 - 0.1 * len(issues)), 4),
    }
