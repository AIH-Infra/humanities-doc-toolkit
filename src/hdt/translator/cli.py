# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""Translator CLI 子命令。"""
from __future__ import annotations

import argparse
import json


def _register_subcommands(sp: argparse._SubParsersAction):
    """注册所有子命令（共享逻辑，避免重复定义）。"""
    # init
    i = sp.add_parser("init", help="分段+生成状态文件")
    i.add_argument("-i", "--input", required=True)
    i.add_argument("-o", "--output")
    i.add_argument("--glossary")
    i.add_argument("--style")
    i.add_argument("--journal")
    i.add_argument("--source-lang", help="默认取 translator.yaml，再缺省为 zh")
    i.add_argument("--target-lang", help="默认取 translator.yaml，再缺省为 en")
    i.add_argument("--threshold", type=int, help="每批 token 上限，默认取 translator.yaml")
    i.add_argument("--force", action="store_true", default=None, help="已有译文时仍重新初始化（丢弃译文）")
    i.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="JSON 格式输出")

    # translate
    t = sp.add_parser("translate", help="执行翻译")
    t.add_argument("-i", "--input", required=True)
    t.add_argument("--service")
    t.add_argument("--batch", type=int)
    t.add_argument("--segments", help="逗号分隔段落号")
    t.add_argument("--glossary", help="覆盖 init 时的术语表路径")
    t.add_argument("--style", help="覆盖 init 时的文风配置路径")
    t.add_argument("--mode", default="serial", choices=["serial", "parallel"],
                   help="serial=学术论文（串行+滑动窗口），parallel=批量文档（并行+无上下文）")
    t.add_argument("--workers", type=int, help="parallel 模式并发数")
    t.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="JSON 格式输出")

    # polish
    po = sp.add_parser("polish", help="二次润色审校")
    po.add_argument("-i", "--input", required=True)
    po.add_argument("--service")
    po.add_argument("--batch", type=int)
    po.add_argument("--glossary", help="覆盖 init 时的术语表路径")
    po.add_argument("--style", help="覆盖 init 时的文风配置路径")
    po.add_argument("--workers", type=int, help="并发数")
    po.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="JSON 格式输出")

    # status
    s = sp.add_parser("status", help="查看翻译进度")
    s.add_argument("-i", "--input", required=True)
    s.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="JSON 格式输出")

    # qa
    q = sp.add_parser("qa", help="按当前规则与术语表重新质检已有译文（不调用模型）")
    q.add_argument("-i", "--input", required=True)
    q.add_argument("--glossary", help="覆盖 init 时的术语表路径")
    q.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="JSON 格式输出")

    # check
    c = sp.add_parser("check", help="术语一致性校验")
    c.add_argument("-i", "--input", required=True)
    c.add_argument("--glossary")
    c.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="JSON 格式输出")

    # export
    e = sp.add_parser("export", help="导出最终文件")
    e.add_argument("-i", "--input", required=True)
    e.add_argument("-o", "--output")
    e.add_argument("--format", default="source-only",
                   choices=["interleaved", "parallel", "source-only"])
    e.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="JSON 格式输出")

    # clean
    cl = sp.add_parser("clean", help="过滤段落标记注释")
    cl.add_argument("-i", "--input", required=True)
    cl.add_argument("-o", "--output")
    cl.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="JSON 格式输出")


def build_parser(sub: argparse._SubParsersAction):
    p = sub.add_parser("translator", help="学术论文翻译")
    sp = p.add_subparsers(dest="sub_action")
    _register_subcommands(sp)


def _dispatch(args: argparse.Namespace):
    """统一分发逻辑。"""
    from .engine import TranslatorEngine
    engine = TranslatorEngine()
    kw = {k: v for k, v in vars(args).items()
          if k not in ("sub_action", "json") and v is not None}
    # normalize arg names
    if "source_lang" in kw:
        kw["source_lang"] = kw.pop("source_lang")
    if "target_lang" in kw:
        kw["target_lang"] = kw.pop("target_lang")
    if "input" in kw:
        kw["input_path"] = kw.pop("input")
    if "output" in kw:
        kw["output_path"] = kw.pop("output")

    result = engine.run(action=args.sub_action, **kw)

    if getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        status = result.get("status", "unknown")
        print(f"状态: {status}")
        for k, v in result.get("summary", {}).items():
            print(f"  {k}: {v}")
        # 显示 issues 详情（check 命令）
        for issue in result.get("issues", []):
            parts = [f"  line {issue.get('line', '?')}"]
            if issue.get("term"):
                parts.append(f"{issue['term']} → {issue.get('expected', '?')}")
            if issue.get("text"):
                parts.append(issue["text"][:50])
            print(" | ".join(parts))


def main():
    """独立入口: hdt-translator"""
    p = argparse.ArgumentParser(
        prog="hdt-translator",
        description="HDT 学术论文翻译模块",
    )
    sp = p.add_subparsers(dest="sub_action")
    _register_subcommands(sp)
    args = p.parse_args()

    if not args.sub_action:
        p.print_help()
        return

    _dispatch(args)


if __name__ == "__main__":
    main()
