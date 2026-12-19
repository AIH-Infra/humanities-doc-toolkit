# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""PDF Quality Checker CLI."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .engine import PDFQualityEngine


def main(args=None):
    """CLI 入口。"""
    parser = argparse.ArgumentParser(description="PDF OCR 质量检查工具")
    parser.add_argument("-i", "--input", required=True, help="输入目录")
    parser.add_argument("-o", "--output", help="输出目录（用于移动问题文件）")
    parser.add_argument("--move", action="store_true", help="移动问题文件到子文件夹")
    parser.add_argument("--json", action="store_true", help="JSON 格式输出")

    parsed = parser.parse_args(args)

    engine = PDFQualityEngine()
    result = engine.scan_directory(
        input_dir=Path(parsed.input),
        output_dir=Path(parsed.output) if parsed.output else Path(parsed.input),
        move_files=parsed.move
    )

    if parsed.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("\n扫描完成:")
        print(f"  总文件数: {result['total_files']}")
        print(f"  问题文件: {result['problem_files']}")
        if parsed.move:
            print(f"  已移动: {result['moved_files']}")

        if result.get("results"):
            print("\n问题文件详情:")
            for r in result["results"]:
                if r["should_move"]:
                    print(f"\n  {Path(r['file']).name}")
                    print(f"    质量分数: {r['quality_score']:.1f}")
                    for issue in r["quality_issues"]:
                        print(f"    - {issue}")


if __name__ == "__main__":
    main()
