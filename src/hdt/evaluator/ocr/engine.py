# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""OCR evaluation engine."""
from __future__ import annotations

from typing import Any, Dict, List

from .char_metrics import compute_metrics


class OCREvalEngine:
    """Evaluate OCR accuracy on aligned page pairs."""

    def __init__(self, config: Dict[str, Any]):
        self.equiv_tables = config.get("equiv_tables", {}).get("enabled", [])
        self.weights = config.get("scoring", {}).get("ocr_weights", {
            "cer": 0.50, "wer": 0.30, "proper_noun_accuracy": 0.20,
        })

    def evaluate_pages(
        self, aligned: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Evaluate all aligned page pairs. Returns per-page and aggregate metrics."""
        page_results = []
        total_gt_chars = 0
        total_edit_dist = 0
        all_confusion: Dict[str, Dict[str, int]] = {}

        for page in aligned:
            if not page.get("matched") or not page["gt"]:
                page_results.append({
                    "page_index": page["page_index"],
                    "page_label": page["page_label"],
                    "status": "skipped",
                })
                continue

            m = compute_metrics(page["gt"], page["sample"], self.equiv_tables)
            m["page_index"] = page["page_index"]
            m["page_label"] = page["page_label"]
            m["status"] = "evaluated"
            page_results.append(m)

            total_gt_chars += m["gt_chars"]
            total_edit_dist += m["edit_distance"]
            # merge confusion
            for gc, subs in m.get("confusion_matrix", {}).items():
                all_confusion.setdefault(gc, {})
                for sc, cnt in subs.items():
                    all_confusion[gc][sc] = all_confusion[gc].get(sc, 0) + cnt

        agg_cer = total_edit_dist / total_gt_chars if total_gt_chars else 0.0
        evaluated = [p for p in page_results if p.get("status") == "evaluated"]
        agg_wer = (
            sum(p["wer"] for p in evaluated) / len(evaluated)
            if evaluated else 0.0
        )

        if not evaluated:
            score = 0.0
        else:
            score = max(0.0, 1.0 - (
                self.weights.get("cer", 0.5) * agg_cer
                + self.weights.get("wer", 0.3) * agg_wer
            ))

        return {
            "score": round(score, 4),
            "aggregate": {
                "cer": round(agg_cer, 6),
                "wer": round(agg_wer, 6),
                "total_gt_chars": total_gt_chars,
                "total_edit_distance": total_edit_dist,
                "pages_evaluated": len(evaluated),
                "pages_skipped": len(page_results) - len(evaluated),
            },
            "pages": page_results,
            "confusion_matrix": _top_confusions(all_confusion, 20),
        }

    def find_high_error_regions(
        self, page_results: List[Dict[str, Any]], threshold: float = 0.15,
    ) -> List[Dict[str, Any]]:
        """Find pages/regions where CER exceeds threshold."""
        return [
            p for p in page_results
            if p.get("status") == "evaluated" and p.get("cer", 0) > threshold
        ]


def _top_confusions(matrix: Dict[str, Dict[str, int]], n: int) -> List[Dict[str, Any]]:
    """Extract top-N most frequent character confusions."""
    flat = []
    for gc, subs in matrix.items():
        for sc, cnt in subs.items():
            flat.append({"gt_char": gc, "ocr_char": sc, "count": cnt})
    flat.sort(key=lambda x: x["count"], reverse=True)
    return flat[:n]
