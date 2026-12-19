# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
from __future__ import annotations

from hdt.evaluator.engine import EvaluatorEngine


GLOBAL_CONFIG = """
ai_services:
  active_service: dummy
  services:
    dummy:
      enabled: false
      name: dummy
      base_url: "https://example.invalid/v1/chat/completions"
      model: dummy
      api_keys:
        - name: dummy
          key: "YOUR_API_KEY_HERE"
          enabled: true
"""

EVALUATOR_CONFIG = """
scoring:
  overall_weights:
    ocr_score: 0.6
    structure_score: 0.4
  grades:
    A: 0.95
    B: 0.85
    C: 0.70
    D: 0.50
    F: 0.0
semantic:
  sample_rate: 0
  error_threshold: 1.1
equiv_tables:
  enabled: []
"""


def test_evaluator_ground_truth_smoke(tmp_path):
    gt = tmp_path / "gt.md"
    sample = tmp_path / "sample.md"
    gt.write_text("{1}\n# 标题\n\n正文内容。\n", encoding="utf-8")
    sample.write_text("{1}\n# 标题\n\n正文内容。\n", encoding="utf-8")
    global_cfg = tmp_path / "global.yaml"
    tool_cfg = tmp_path / "evaluator.yaml"
    global_cfg.write_text(GLOBAL_CONFIG, encoding="utf-8")
    tool_cfg.write_text(EVALUATOR_CONFIG, encoding="utf-8")

    engine = EvaluatorEngine(str(global_cfg), str(tool_cfg))
    result = engine.evaluate(
        ground_truth=str(gt),
        samples=[str(sample)],
        modules=["ocr", "structure"],
        semantic_sample_rate=0,
        report_format="json",
        report_dir=str(tmp_path / "reports"),
    )

    assert result["overall_score"] > 0
    assert (tmp_path / "reports" / "eval_report.json").exists()
