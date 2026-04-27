# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import json
from importlib import resources
from pathlib import Path

from .__about__ import __title__, __version__, __author__, __email__, __github__


_CONFIG_TEMPLATES = {
    "global.yaml": "global.example.yaml",
    "renamer.yaml": "renamer.example.yaml",
    "classifier.yaml": "classifier.example.yaml",
    "sorter.yaml": "sorter.example.yaml",
    "evaluator.yaml": "evaluator.example.yaml",
    "translator.yaml": "translator.example.yaml",
}


def _banner():
    print("=" * 72)
    print(f"{__title__}  v{__version__}")
    print(f"Author: {__author__} | {__email__}")
    print(__github__)
    print("=" * 72)
    print("提示:首次运行请编辑 global.yaml 填入 API key")
    print()


def _read_template(name: str) -> str | None:
    try:
        return resources.files("hdt.resources.configs").joinpath(name).read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError):
        fallback = Path("configs") / name
        if fallback.exists():
            return fallback.read_text(encoding="utf-8")
    return None


def _ensure_config(dst: str, template: str):
    d = Path(dst)
    if d.exists():
        return
    text = _read_template(template)
    if text is not None:
        d.write_text(text, encoding="utf-8")


def _bootstrap_configs():
    for dst, template in _CONFIG_TEMPLATES.items():
        _ensure_config(dst, template)


def _output(result: dict, use_json: bool):
    if use_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        s = result.get("summary", {})
        status = result.get("status", "unknown")
        print(f"\n状态: {status}")
        for k, v in s.items():
            print(f"  {k}: {v}")
        errs = result.get("errors", [])
        if errs:
            print(f"错误 ({len(errs)}):")
            for e in errs[:10]:
                print(f"  {e.get('file','')}: {e.get('error','')}")


# ── Subcommand handlers ──

def _cmd_renamer(args):
    from .renamer.engine import RenamerEngine
    engine = RenamerEngine(args.global_config, args.tool_config or "renamer.yaml")

    if not args.input:
        raise SystemExit(engine.run_interactive())

    result = engine.run(
        input_dir=args.input,
        output_dir=args.output or "./output",
        service=args.service or engine.app.config.get("ai_services", {}).get("active_service", "deepseek"),
        start_page=args.start_page,
        end_page=args.end_page,
        mode=args.mode or "category",
    )
    _output(result, args.json)
    raise SystemExit(0 if result["status"] != "error" else 1)


def _cmd_classifier(args):
    from .classifier.engine import ClassifierEngine
    engine = ClassifierEngine(args.global_config, args.tool_config or "classifier.yaml")

    if not args.input:
        raise SystemExit(engine.run_interactive(dry_run=True))

    result = engine.run(
        input_path=args.input,
        output_path=args.output or "./classified",
        mode=args.mode or "hybrid",
        dry_run=args.dry_run,
    )
    _output(result, args.json)
    raise SystemExit(0 if result["status"] != "error" else 1)


def _cmd_classifier_apply(args):
    from .classifier.engine import ClassifierEngine
    engine = ClassifierEngine(args.global_config, args.tool_config or "classifier.yaml")
    raise SystemExit(engine.apply_moves_from_log(args.log))


def _cmd_scholarmd(args):
    from .scholarmd.engine import ScholarMDEngine
    engine = ScholarMDEngine()
    result = engine.run(
        action=args.action,
        input_path=args.input,
        output_path=args.output,
        keep_pages=getattr(args, "keep_pages", False),
        source=getattr(args, "source", None),
    )
    _output(result, args.json)
    raise SystemExit(0 if result["status"] != "error" else 1)


def _cmd_translator(args):
    from .translator.engine import TranslatorEngine
    engine = TranslatorEngine(args.global_config, args.tool_config or "translator.yaml")
    kw = {}
    if getattr(args, "input", None):
        kw["input_path"] = args.input
    if getattr(args, "output", None):
        kw["output_path"] = args.output
    for attr in (
        "service", "batch", "segments", "glossary", "style", "journal",
        "source_lang", "target_lang", "threshold", "format", "mode",
    ):
        v = getattr(args, attr, None)
        if v is not None:
            kw[attr] = v
    result = engine.run(action=args.sub_action, **kw)
    _output(result, args.json)
    raise SystemExit(0 if result["status"] != "error" else 1)


def _cmd_evaluator(args):
    from .evaluator.engine import EvaluatorEngine
    engine = EvaluatorEngine(args.global_config, args.tool_config or "evaluator.yaml")

    if not args.sample:
        raise SystemExit(engine.run_interactive())

    modules = [m.strip() for m in args.module.split(",")]
    equiv = [e.strip() for e in args.equiv_table.split(",")] if args.equiv_table else None
    kwargs = {
        "modules": modules, "equiv_tables": equiv,
        "semantic_sample_rate": args.sample_rate,
        "report_format": args.report, "report_dir": args.report_dir,
    }

    if args.mode == "spot-check":
        result = engine.spot_check(
            sample=args.sample[0], semantic_sample_rate=args.sample_rate,
            report_format=args.report, report_dir=args.report_dir,
        )
    elif args.mode == "compare":
        result = engine.compare(ground_truth=args.ground_truth, samples=args.sample, **kwargs)
    else:
        result = engine.evaluate(ground_truth=args.ground_truth, samples=args.sample, **kwargs)

    _output(result, args.json)
    raise SystemExit(0 if result.get("overall_score", 0) > 0 else 1)


def _cmd_sorter(args):
    from .sorter.engine import SorterEngine
    engine = SorterEngine(args.global_config, args.tool_config or "sorter.yaml")

    if not args.input or not args.query:
        raise SystemExit(engine.run_interactive())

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


# ── Interactive menu ──

def _prompt_required(label: str) -> str | None:
    value = input(label).strip().strip('"')
    if not value:
        print("路径不能为空。\n")
        return None
    return value


def _interactive_scholarmd() -> int:
    from .scholarmd.engine import ScholarMDEngine

    action = input("操作 migrate/compile/decompile: ").strip() or "migrate"
    if action not in {"migrate", "compile", "decompile"}:
        print("无效操作。")
        return 1
    input_path = _prompt_required("输入文件: ")
    if not input_path:
        return 1
    output_path = _prompt_required("输出文件: ")
    if not output_path:
        return 1
    keep_pages = input("保留页码注释? (y/N): ").strip().lower() == "y"
    source = input("来源类型 pdf/doc/自动(留空): ").strip() or None
    result = ScholarMDEngine().run(
        action=action,
        input_path=input_path,
        output_path=output_path,
        keep_pages=keep_pages,
        source=source,
    )
    _output(result, False)
    return 0 if result.get("status") != "error" else 1


def _interactive_translator() -> int:
    from .translator.engine import TranslatorEngine

    actions = ["init", "translate", "polish", "status", "check", "export", "clean"]
    print("Translator 子命令:")
    for i, action in enumerate(actions, 1):
        print(f"{i}) {action}")
    choice = input("输入选项(1-7): ").strip()
    if not choice.isdigit() or not 1 <= int(choice) <= len(actions):
        print("无效输入。")
        return 1
    action = actions[int(choice) - 1]
    input_path = _prompt_required("输入文件: ")
    if not input_path:
        return 1

    kw = {"input_path": input_path}
    if action in {"init", "export", "clean"}:
        output_path = input("输出文件(留空使用默认): ").strip().strip('"')
        if output_path:
            kw["output_path"] = output_path
    if action == "init":
        kw["source_lang"] = input("源语言(默认 zh): ").strip() or "zh"
        kw["target_lang"] = input("目标语言(默认 en): ").strip() or "en"
        threshold = input("分段阈值(默认 800): ").strip()
        if threshold:
            kw["threshold"] = int(threshold)
    if action in {"translate", "polish"}:
        service = input("AI 服务名(留空使用配置): ").strip()
        if service:
            kw["service"] = service
    if action == "translate":
        mode = input("模式 serial/parallel(默认 serial): ").strip()
        if mode:
            kw["mode"] = mode
    if action == "export":
        fmt = input("导出格式 source-only/interleaved/parallel(默认 source-only): ").strip()
        if fmt:
            kw["format"] = fmt

    result = TranslatorEngine("global.yaml", "translator.yaml").run(action=action, **kw)
    _output(result, False)
    return 0 if result.get("status") != "error" else 1


def _interactive_menu():
    from .renamer.engine import RenamerEngine
    from .classifier.engine import ClassifierEngine
    from .sorter.engine import SorterEngine
    from .evaluator.engine import EvaluatorEngine

    _banner()
    _bootstrap_configs()

    while True:
        print("请选择功能:")
        print("1) Renamer    批量重命名/标准化")
        print("2) Classifier 先 dry-run 生成 JSON,并默认打开 JSON 核对")
        print("3) Sorter     按研究需求智能分拣(默认 copy)")
        print("4) Classifier-Apply  从 JSON 清单执行移动(单独任务)")
        print("5) ScholarMD  学术文档编译/迁移")
        print("6) Translator 学术论文翻译")
        print("7) Evaluator  OCR/结构化提取质量评估")
        print("0) 退出")
        c = input("输入选项(0-7): ").strip()

        if c == "1":
            code = RenamerEngine("global.yaml", "renamer.yaml").run_interactive()
            print(f"\n(已返回主菜单，退出码={code})\n")
        elif c == "2":
            code = ClassifierEngine("global.yaml", "classifier.yaml").run_interactive(dry_run=True)
            print(f"\n(已返回主菜单，退出码={code})\n")
        elif c == "3":
            code = SorterEngine("global.yaml", "sorter.yaml").run_interactive()
            print(f"\n(已返回主菜单，退出码={code})\n")
        elif c == "4":
            log_path = input("请输入 classification_details_*.json 路径: ").strip().strip('"')
            if not log_path:
                print("路径不能为空。\n")
                continue
            code = ClassifierEngine("global.yaml", "classifier.yaml").apply_moves_from_log(log_path)
            print(f"\n(已返回主菜单，退出码={code})\n")
        elif c == "5":
            code = _interactive_scholarmd()
            print(f"\n(已返回主菜单，退出码={code})\n")
        elif c == "6":
            code = _interactive_translator()
            print(f"\n(已返回主菜单，退出码={code})\n")
        elif c == "7":
            code = EvaluatorEngine("global.yaml", "evaluator.yaml").run_interactive()
            print(f"\n(已返回主菜单，退出码={code})\n")
        elif c == "0":
            return 0
        else:
            print("无效输入,请重试。\n")


# ── Argument parser ──

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hdt",
        description=f"{__title__} v{__version__} — CLI 调度器",
    )
    p.add_argument("--global-config", default="global.yaml", help="全局配置路径")
    p.add_argument("--tool-config", default=None, help="工具专用配置路径")
    p.add_argument("--json", action="store_true", help="输出 JSON（供 Agent 解析）")

    sub = p.add_subparsers(dest="command")

    r = sub.add_parser("renamer", help="批量重命名/标准化")
    r.add_argument("-i", "--input", help="输入目录")
    r.add_argument("-o", "--output", help="输出目录")
    r.add_argument("--service", help="AI 服务名")
    r.add_argument("--start-page", type=int, default=None)
    r.add_argument("--end-page", type=int, default=None)
    r.add_argument("--mode", choices=["category", "rename_only"])

    c = sub.add_parser("classifier", help="文献归类")
    c.add_argument("-i", "--input", help="输入目录")
    c.add_argument("-o", "--output", help="输出目录")
    c.add_argument("--mode", choices=["predefined", "dynamic", "hybrid"])
    c.add_argument("--dry-run", action="store_true", default=True)
    c.add_argument("--no-dry-run", dest="dry_run", action="store_false")

    ca = sub.add_parser("classifier-apply", help="按 JSON 清单执行移动")
    ca.add_argument("--log", required=True, help="classification_details_*.json 路径")

    s = sub.add_parser("sorter", help="按研究需求智能分拣")
    s.add_argument("-i", "--input", help="源文件夹")
    s.add_argument("-o", "--output", help="输出目录")
    s.add_argument("-q", "--query", help="研究需求")
    s.add_argument("--service", help="AI 服务名")
    s.add_argument("--mode-key", help="筛选模式 key")
    s.add_argument("--max-threads", type=int, default=None)

    sm = sub.add_parser("scholarmd", help="学术文档编译器")
    sm.add_argument("-i", "--input", required=True, help="输入文件")
    sm.add_argument("-o", "--output", required=True, help="输出文件")
    sm.add_argument("--action", required=True, choices=["migrate", "compile", "decompile"])
    sm.add_argument("--keep-pages", action="store_true", help="migrate 时保留页码注释")
    sm.add_argument("--source", choices=["pdf", "doc"], help="强制指定来源类型（默认自动检测）")

    from .translator.cli import build_parser as _tr_build
    _tr_build(sub)

    ev = sub.add_parser("evaluator", help="OCR/结构化提取质量评估")
    ev.add_argument("--mode", choices=["ground-truth", "spot-check", "compare"], default="ground-truth")
    ev.add_argument("--ground-truth", help="底本文件路径")
    ev.add_argument("--sample", nargs="+", help="样本文件路径")
    ev.add_argument("--module", default="ocr,structure", help="评估模块")
    ev.add_argument("--equiv-table", default=None, help="等价字表")
    ev.add_argument("--sample-rate", type=float, default=None, help="语义抽检抽样率")
    ev.add_argument("--report", choices=["json", "html", "both"], default="both")
    ev.add_argument("--report-dir", default="./eval_reports")

    return p


def main():
    p = _build_parser()
    args = p.parse_args()

    if not args.command:
        return _interactive_menu()

    _bootstrap_configs()
    handlers = {
        "renamer": _cmd_renamer,
        "classifier": _cmd_classifier,
        "classifier-apply": _cmd_classifier_apply,
        "sorter": _cmd_sorter,
        "scholarmd": _cmd_scholarmd,
        "translator": _cmd_translator,
        "evaluator": _cmd_evaluator,
    }
    handlers[args.command](args)


if __name__ == "__main__":
    main()
