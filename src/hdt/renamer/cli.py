# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import json

def _output(result: dict, use_json: bool):
    if use_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        s = result.get("summary", {})
        print(f"\n状态: {result.get('status', 'unknown')}")
        for k, v in s.items():
            print(f"  {k}: {v}")


def main():
    p = argparse.ArgumentParser(prog="hdt-renamer", description="人文学科文献重命名（AI辅助）- CLI")
    p.add_argument("--global-config", default="global.yaml", help="全局配置")
    p.add_argument("--config", default="renamer.yaml", help="Renamer 专用配置")
    p.add_argument("-i", "--input", dest="input_dir", help="输入目录")
    p.add_argument("-o", "--output", dest="output_dir", help="输出目录")
    p.add_argument("--service", help="AI 服务名")
    p.add_argument("--start-page", type=int, default=None)
    p.add_argument("--end-page", type=int, default=None)
    p.add_argument("--mode", choices=["category", "rename_only"])
    p.add_argument("--json", action="store_true", help="输出 JSON")
    args = p.parse_args()

    from .engine import RenamerEngine
    engine = RenamerEngine(args.global_config, args.config)

    # Non-interactive mode when --service is provided with -i
    if args.input_dir and args.service:
        result = engine.run(
            input_dir=args.input_dir,
            output_dir=args.output_dir or "./output",
            service=args.service,
            start_page=args.start_page,
            end_page=args.end_page,
            mode=args.mode or "category",
        )
        _output(result, args.json)
        raise SystemExit(0 if result["status"] != "error" else 1)

    # Interactive fallback
    raise SystemExit(engine.run_interactive(input_dir=args.input_dir, output_dir=args.output_dir))


if __name__ == "__main__":
    main()
