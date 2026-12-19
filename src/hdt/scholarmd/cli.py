# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""ScholarMD CLI 子命令。"""
from __future__ import annotations

import argparse


def build_parser(sub: argparse._SubParsersAction):
    p = sub.add_parser("scholarmd", help="学术文档编译器")
    p.add_argument("-i", "--input", required=True, help="输入文件")
    p.add_argument("-o", "--output", required=True, help="输出文件")
    p.add_argument("--action", required=True,
                   choices=["migrate", "compile", "decompile"])
    p.add_argument("--keep-pages", action="store_true",
                   help="migrate 时保留页码为 <!-- p:N --> 注释")
    p.add_argument("--source", choices=["pdf", "doc"],
                   help="强制指定来源类型（默认自动检测）")


def main():
    """独立入口: hdt-scholarmd"""
    import json
    p = argparse.ArgumentParser(prog="hdt-scholarmd")
    p.add_argument("-i", "--input", required=True)
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--action", required=True,
                   choices=["migrate", "compile", "decompile"])
    p.add_argument("--keep-pages", action="store_true")
    p.add_argument("--source", choices=["pdf", "doc"])
    p.add_argument("--json", action="store_true")
    args = p.parse_args()

    from .engine import ScholarMDEngine
    engine = ScholarMDEngine()
    result = engine.run(
        action=args.action,
        input_path=args.input,
        output_path=args.output,
        keep_pages=args.keep_pages,
        source=args.source,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"状态: {result.get('status')}")
        print(f"输出: {result.get('output')}")
