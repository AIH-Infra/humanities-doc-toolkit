# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""CLI entry point for hdt-evaluator."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_CONFIG_DIR = Path(__file__).resolve().parents[2] / "configs"
_DEFAULT_GLOBAL_CONFIG = str(_CONFIG_DIR / "global.yaml")
_DEFAULT_TOOL_CONFIG = str(_CONFIG_DIR / "evaluator.yaml")


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hdt-evaluator",
        description="HDT Evaluator — OCR 与结构化提取质量评估",
    )
    p.add_argument("--mode", choices=["ground-truth", "spot-check", "compare"],
                    default="ground-truth", help="评估模式")
    p.add_argument("--ground-truth", help="底本文件路径")
    p.add_argument("--sample", nargs="+", help="样本文件路径（可多个）")
    p.add_argument("--module", default="ocr,structure",
                    help="评估模块，逗号分隔 (ocr,structure)")
    p.add_argument("--pages", help="页码范围，如 1-50")
    p.add_argument("--equiv-table", default=None,
                    help="等价字表，逗号分隔 (cjk,punct,gothic)")
    p.add_argument("--sample-rate", type=float, default=None,
                    help="语义抽检抽样率")
    p.add_argument("--report", choices=["json", "html", "both"],
                    default="both", help="报告格式")
    p.add_argument("--report-dir", default="./eval_reports",
                    help="报告输出目录")
    p.add_argument("--json", action="store_true",
                    help="JSON stdout（API 模式）")
    p.add_argument("--config", default=_DEFAULT_TOOL_CONFIG,
                    help="工具配置路径")
    p.add_argument("--global-config", default=_DEFAULT_GLOBAL_CONFIG,
                    help="全局配置路径")
    return p


def main():
    p = _build_parser()
    args = p.parse_args()

    from .engine import EvaluatorEngine
    engine = EvaluatorEngine(args.global_config, args.config)

    if not args.sample:
        sys.exit(engine.run_interactive())

    modules = [m.strip() for m in args.module.split(",")]
    equiv = [e.strip() for e in args.equiv_table.split(",")] if args.equiv_table else None

    kwargs = {
        "modules": modules,
        "equiv_tables": equiv,
        "semantic_sample_rate": args.sample_rate,
        "report_format": args.report,
        "report_dir": args.report_dir,
    }

    if args.mode == "spot-check":
        result = engine.spot_check(
            sample=args.sample[0],
            semantic_sample_rate=args.sample_rate,
            report_format=args.report,
            report_dir=args.report_dir,
        )
    elif args.mode == "compare":
        if not args.ground_truth:
            p.error("compare 模式需要 --ground-truth")
        result = engine.compare(
            ground_truth=args.ground_truth,
            samples=args.sample,
            **kwargs,
        )
    else:
        if not args.ground_truth:
            p.error("ground-truth 模式需要 --ground-truth")
        result = engine.evaluate(
            ground_truth=args.ground_truth,
            samples=args.sample,
            **kwargs,
        )

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        score = result.get("overall_score", 0)
        grade = result.get("grade", "?")
        print(f"\n评估完成 — 总分: {score*100:.1f}%  等级: {grade}")
        if result.get("ocr"):
            print(f"  OCR: {result['ocr'].get('score',0)*100:.1f}%")
        if result.get("structure"):
            print(f"  结构: {result['structure'].get('score',0)*100:.1f}%")

    sys.exit(0 if result.get("overall_score", 0) > 0 else 1)


if __name__ == "__main__":
    main()
