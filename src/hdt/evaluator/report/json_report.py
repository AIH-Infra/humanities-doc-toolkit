# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""JSON report generation."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from ...common.output import format_result


def generate_json_report(
    eval_result: Dict[str, Any],
    output_dir: str = "./eval_reports",
) -> str:
    """Write evaluation result as JSON report. Returns output path."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    envelope = format_result(
        tool="evaluator",
        status="success",
        summary=_build_summary(eval_result),
        data=eval_result,
    )

    path = out / "eval_report.json"
    path.write_text(json.dumps(envelope, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


def _build_summary(result: Dict[str, Any]) -> Dict[str, Any]:
    """Extract key metrics for the summary envelope."""
    s: Dict[str, Any] = {
        "mode": result.get("mode", "unknown"),
        "overall_score": result.get("overall_score"),
        "grade": result.get("grade"),
    }
    if "ocr" in result:
        s["ocr_score"] = result["ocr"].get("score")
    if "structure" in result:
        s["structure_score"] = result["structure"].get("score")
    if "semantic" in result:
        checks = result["semantic"]
        if isinstance(checks, list) and checks:
            s["semantic_avg_score"] = round(
                sum(c.get("score", 0) for c in checks) / len(checks), 4
            )
    return s
