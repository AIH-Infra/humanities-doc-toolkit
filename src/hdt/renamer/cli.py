# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path

_CONFIG_DIR = Path(__file__).resolve().parents[2] / "configs"
_DEFAULT_GLOBAL_CONFIG = str(_CONFIG_DIR / "global.yaml")
_DEFAULT_TOOL_CONFIG = str(_CONFIG_DIR / "renamer.yaml")

def _output(result: dict, use_json: bool, out=None):
    if use_json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str), file=out or sys.stdout)
    else:
        s = result.get("summary", {})
        print(f"\n状态: {result.get('status', 'unknown')}")
        for k, v in s.items():
            print(f"  {k}: {v}")


def main():
    p = argparse.ArgumentParser(prog="hdt-renamer", description="人文学科文献重命名（AI辅助）- CLI")
    p.add_argument("--global-config", default=_DEFAULT_GLOBAL_CONFIG, help="全局配置")
    p.add_argument("--config", default=_DEFAULT_TOOL_CONFIG, help="Renamer 专用配置")
    p.add_argument("-i", "--input", dest="input_dir", help="输入目录")
    p.add_argument("-o", "--output", dest="output_dir", help="输出目录")
    p.add_argument("--service", help="AI 服务名")
    p.add_argument("--start-page", type=int, default=None)
    p.add_argument("--end-page", type=int, default=None)
    p.add_argument("--mode", choices=["category", "rename_only"])
    p.add_argument("--json", action="store_true", help="输出 JSON")
    args = p.parse_args()

    from .engine import RenamerEngine

    # Non-interactive mode when --service is provided with -i
    if args.input_dir and args.service:
        real_stdout = sys.stdout
        # --json 时横幅/日志/统计都转到 stderr，stdout 只留最终 JSON
        ctx = contextlib.redirect_stdout(sys.stderr) if args.json else contextlib.nullcontext()
        with ctx:
            engine = RenamerEngine(args.global_config, args.config)
            result = engine.run(
                input_dir=args.input_dir,
                output_dir=args.output_dir or "./output",
                service=args.service,
                start_page=args.start_page,
                end_page=args.end_page,
                mode=args.mode or "category",
            )
        _output(result, args.json, real_stdout)
        raise SystemExit(0 if result["status"] != "error" else 1)

    engine = RenamerEngine(args.global_config, args.config)

    # Interactive fallback
    raise SystemExit(engine.run_interactive(input_dir=args.input_dir, output_dir=args.output_dir))


if __name__ == "__main__":
    main()
