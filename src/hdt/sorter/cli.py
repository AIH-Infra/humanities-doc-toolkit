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
_DEFAULT_TOOL_CONFIG = str(_CONFIG_DIR / "sorter.yaml")

def _output(result: dict, use_json: bool):
    if use_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        s = result.get("summary", {})
        print(f"\n状态: {result.get('status', 'unknown')}")
        for k, v in s.items():
            print(f"  {k}: {v}")


def main():
    p = argparse.ArgumentParser(prog="hdt-sorter", description="智能文档分拣（两轮筛选）- CLI")
    p.add_argument("--global-config", default=_DEFAULT_GLOBAL_CONFIG)
    p.add_argument("--config", default=_DEFAULT_TOOL_CONFIG)
    p.add_argument("-i", "--input", help="源文件夹")
    p.add_argument("-o", "--output", help="输出目录")
    p.add_argument("-q", "--query", help="研究需求")
    p.add_argument("--service", help="AI 服务名")
    p.add_argument("--mode-key", help="筛选模式 key")
    p.add_argument("--max-threads", type=int, default=None)
    p.add_argument("--json", action="store_true", help="输出 JSON")
    args = p.parse_args()

    from .engine import SorterEngine
    engine = SorterEngine(args.global_config, args.config)

    if args.input and args.query:
        result = engine.run(
            source_dir=args.input,
            output_dir=args.output or "./output",
            query=args.query,
            service=args.service,
            mode_key=args.mode_key,
            max_threads=args.max_threads,
        )
        _output(result, args.json)
        raise SystemExit(0 if result["status"] != "error" else 1)

    raise SystemExit(engine.run_interactive())


if __name__ == "__main__":
    main()
