# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
from __future__ import annotations

import argparse
import json
from pathlib import Path

_CONFIG_DIR = Path(__file__).resolve().parents[2] / "configs"
_DEFAULT_GLOBAL_CONFIG = str(_CONFIG_DIR / "global.yaml")
_DEFAULT_TOOL_CONFIG = str(_CONFIG_DIR / "classifier.yaml")

def _output(result: dict, use_json: bool):
    if use_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        s = result.get("summary", {})
        print(f"\n状态: {result.get('status', 'unknown')}")
        for k, v in s.items():
            print(f"  {k}: {v}")


def main():
    p = argparse.ArgumentParser(
        prog="hdt-classifier",
        description="人文学科文献归类(CLI) - 默认 dry-run"
    )
    p.add_argument("--global-config", default=_DEFAULT_GLOBAL_CONFIG)
    p.add_argument("--config", default=_DEFAULT_TOOL_CONFIG)
    p.add_argument("-i", "--input", help="输入目录")
    p.add_argument("-o", "--output", help="输出目录")
    p.add_argument("--mode", choices=["predefined", "dynamic", "hybrid"])
    p.add_argument("--dry-run", action="store_true", default=True)
    p.add_argument("--no-dry-run", dest="dry_run", action="store_false")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    args = p.parse_args()

    from .engine import ClassifierEngine
    engine = ClassifierEngine(args.global_config, args.config)

    if args.input:
        result = engine.run(
            input_path=args.input,
            output_path=args.output or "./classified",
            mode=args.mode or "hybrid",
            dry_run=args.dry_run,
        )
        _output(result, args.json)
        raise SystemExit(0 if result["status"] != "error" else 1)

    raise SystemExit(engine.run_interactive(dry_run=True))


def apply_main():
    p = argparse.ArgumentParser(
        prog="hdt-classifier-apply",
        description="按 JSON 日志执行移动"
    )
    p.add_argument("--global-config", default=_DEFAULT_GLOBAL_CONFIG)
    p.add_argument("--config", default=_DEFAULT_TOOL_CONFIG)
    p.add_argument("--log", required=True, help="classification_details_*.json 路径")
    args = p.parse_args()

    from .engine import ClassifierEngine
    engine = ClassifierEngine(args.global_config, args.config)
    raise SystemExit(engine.apply_moves_from_log(args.log))


if __name__ == "__main__":
    main()
