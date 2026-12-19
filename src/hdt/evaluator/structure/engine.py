# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""Structure evaluation engine."""
from __future__ import annotations

from typing import Any, Dict

from .anchor_check import check_anchors
from .heading_check import check_headings
from .annotation_check import check_annotations
from .format_check import check_format


class StructureEvalEngine:
    """Evaluate structural extraction quality."""

    def __init__(self, config: Dict[str, Any]):
        self.weights = config.get("scoring", {}).get("structure_weights", {
            "anchor_integrity": 0.35,
            "heading_accuracy": 0.25,
            "annotation_accuracy": 0.25,
            "format_compliance": 0.15,
        })

    def evaluate(self, sample_text: str, gt_text: str = "") -> Dict[str, Any]:
        """Run all structure checks and return weighted score."""
        anchors = check_anchors(sample_text, gt_text)
        headings = check_headings(sample_text, gt_text)
        annotations = check_annotations(sample_text, gt_text)
        fmt = check_format(sample_text)

        score = (
            self.weights.get("anchor_integrity", 0.35) * anchors["score"]
            + self.weights.get("heading_accuracy", 0.25) * headings["score"]
            + self.weights.get("annotation_accuracy", 0.25) * annotations["score"]
            + self.weights.get("format_compliance", 0.15) * fmt["score"]
        )

        all_issues = (
            anchors["issues"] + headings["issues"]
            + annotations["issues"] + fmt["issues"]
        )

        return {
            "score": round(score, 4),
            "anchors": anchors,
            "headings": headings,
            "annotations": annotations,
            "format": fmt,
            "all_issues": all_issues,
        }
