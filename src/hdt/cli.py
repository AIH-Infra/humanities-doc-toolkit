# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from importlib import resources
from pathlib import Path

from .__about__ import __title__, __version__, __author__, __email__, __github__


_PACKAGE_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _PACKAGE_DIR.parents[1]


def _resolve_config_dir() -> Path:
    """配置目录优先级：HDT_CONFIG_DIR > 源码树 configs/（可编辑安装）> 用户目录。

    普通 pip 安装时包位于 site-packages，其上级不是项目目录，配置不能写进去。
    """
    env = os.environ.get("HDT_CONFIG_DIR")
    if env:
        return Path(env).expanduser()
    if (_PROJECT_ROOT / "pyproject.toml").is_file():
        return _PROJECT_ROOT / "configs"
    base = os.environ.get("APPDATA") if os.name == "nt" else os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / "hdt"


_CONFIG_DIR = _resolve_config_dir()
_DEFAULT_GLOBAL_CONFIG = str(_CONFIG_DIR / "global.yaml")
_DEFAULT_TOOL_CONFIGS = {
    "renamer": str(_CONFIG_DIR / "renamer.yaml"),
    "classifier": str(_CONFIG_DIR / "classifier.yaml"),
    "sorter": str(_CONFIG_DIR / "sorter.yaml"),
    "evaluator": str(_CONFIG_DIR / "evaluator.yaml"),
    "translator": str(_CONFIG_DIR / "translator.yaml"),
}

_CONFIG_TEMPLATES = {
    str(_CONFIG_DIR / "global.yaml"): "global.example.yaml",
    str(_CONFIG_DIR / "renamer.yaml"): "renamer.example.yaml",
    str(_CONFIG_DIR / "classifier.yaml"): "classifier.example.yaml",
    str(_CONFIG_DIR / "sorter.yaml"): "sorter.example.yaml",
    str(_CONFIG_DIR / "evaluator.yaml"): "evaluator.example.yaml",
    str(_CONFIG_DIR / "translator.yaml"): "translator.example.yaml",
}


def _banner():
    print("=" * 72)
    print(f"{__title__}  v{__version__}")
    print(f"Author: {__author__} | {__email__}")
    print(__github__)
    print("=" * 72)
    print(f"提示:首次运行请编辑 {_DEFAULT_GLOBAL_CONFIG} 填入 API key")
    print()


def _read_template(name: str) -> str | None:
    try:
        return resources.files("hdt.resources.configs").joinpath(name).read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError):
        fallback = _CONFIG_DIR / name
        if fallback.exists():
            return fallback.read_text(encoding="utf-8")
    return None


def _ensure_config(dst: str, template: str):
    d = Path(dst)
    if d.exists():
        return
    text = _read_template(template)
    if text is not None:
        d.parent.mkdir(parents=True, exist_ok=True)
        d.write_text(text, encoding="utf-8")


def _bootstrap_configs():
    for dst, template in _CONFIG_TEMPLATES.items():
        _ensure_config(dst, template)


# --json 模式下，子命令运行期间的一切打印（横幅、日志、统计）都被转到 stderr，
# 真正的 stdout 只留给最终那份 JSON，供 Agent / 服务端直接解析。
_JSON_STDOUT = None


def _output(result: dict, use_json: bool):
    if use_json:
        out = _JSON_STDOUT or sys.stdout
        output = json.dumps(result, ensure_ascii=False, indent=2, default=str)
        try:
            print(output, file=out)
        except UnicodeEncodeError:
            # Windows终端编码问题，使用ASCII转义
            print(json.dumps(result, ensure_ascii=True, indent=2, default=str), file=out)
        out.flush()
    else:
        s = result.get("summary", {})
        status = result.get("status") or ("ok" if "overall_score" in result else "unknown")
        print(f"\n状态: {status}")
        if "overall_score" in result:
            print(f"  overall_score: {result['overall_score']}  grade: {result.get('grade', '')}")
        if result.get("semantic_skipped"):
            print(f"  semantic_skipped: {result['semantic_skipped']}")
        for k, v in s.items():
            print(f"  {k}: {v}")
        errs = result.get("errors", [])
        if errs:
            print(f"错误 ({len(errs)}):")
            for e in errs[:10]:
                print(f"  {e.get('file','')}: {e.get('error','')}")


# ── Subcommand handlers ──

def _cmd_renamer(args):
    if getattr(args, "undo", None):
        from .renamer.engine import undo_from_journal
        result = undo_from_journal(args.undo, dry_run=args.dry_run)
        _output(result, getattr(args, "json", False))
        raise SystemExit(0 if result["status"] != "error" else 1)

    from .renamer.engine import RenamerEngine
    engine = RenamerEngine(args.global_config, args.tool_config or _DEFAULT_TOOL_CONFIGS["renamer"])

    if not args.input and not args.input_list:
        raise SystemExit(engine.run_interactive())

    result = engine.run(
        input_dir=args.input or ".",
        output_dir=args.output or "./output",
        service=args.service or engine.app.config.get("ai_services", {}).get("active_service", "deepseek"),
        start_page=args.start_page,
        end_page=args.end_page,
        mode=args.mode or "category",
        index_path=args.index,
        input_list_path=args.input_list,
        manifest_path=args.manifest,
        dry_run=args.dry_run,
        max_workers=args.max_workers,
        journal_path=args.journal,
    )
    _output(result, getattr(args, "json", False))
    raise SystemExit(0 if result["status"] != "error" else 1)


def _cmd_classifier(args):
    from .classifier.engine import ClassifierEngine
    engine = ClassifierEngine(args.global_config, args.tool_config or _DEFAULT_TOOL_CONFIGS["classifier"])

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
    engine = ClassifierEngine(args.global_config, args.tool_config or _DEFAULT_TOOL_CONFIGS["classifier"])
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
    engine = TranslatorEngine(args.global_config, args.tool_config or _DEFAULT_TOOL_CONFIGS["translator"])
    kw = {}
    if getattr(args, "input", None):
        kw["input_path"] = args.input
    if getattr(args, "output", None):
        kw["output_path"] = args.output
    for attr in (
        "service", "batch", "segments", "glossary", "style", "journal",
        "source_lang", "target_lang", "threshold", "format", "mode", "force", "workers",
    ):
        v = getattr(args, attr, None)
        if v is not None:
            kw[attr] = v
    result = engine.run(action=args.sub_action, **kw)
    _output(result, args.json)
    raise SystemExit(0 if result["status"] != "error" else 1)


def _cmd_evaluator(args):
    from .evaluator.engine import EvaluatorEngine
    engine = EvaluatorEngine(args.global_config, args.tool_config or _DEFAULT_TOOL_CONFIGS["evaluator"])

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


def _cmd_pdf_quality(args):
    from .pdf_quality.engine import PDFQualityEngine
    engine = PDFQualityEngine()
    result = engine.scan_directory(
        input_dir=args.input,
        output_dir=args.output or args.input,
        move_files=args.move,
    )
    _output(result, args.json)
    raise SystemExit(0 if result["status"] != "error" else 1)


def _cmd_pdf_layers(args):
    from pathlib import Path
    from .pdf_quality.layers import classify_pdf_layers, strip_invisible_layer

    source = Path(args.input)
    files = [source] if source.is_file() else sorted(source.rglob("*.pdf"))
    results = []
    for pdf in files:
        try:
            info = classify_pdf_layers(pdf, max_pages=args.max_pages)
        except Exception as exc:  # unreadable PDF: report it, keep going
            results.append({"file": str(pdf), "error": str(exc)})
            continue
        info.pop("pages")
        if args.strip and info["has_invisible_layer"]:
            target = Path(args.strip) / pdf.name
            if target.exists():
                info["strip"] = {"skipped": "目标已存在，不覆盖", "output": str(target)}
            else:
                report = strip_invisible_layer(pdf, target)
                report.pop("pages")
                info["strip"] = report
        results.append(info)
    summary = {}
    for item in results:
        key = item.get("verdict", "error")
        summary[key] = summary.get(key, 0) + 1
    result = {"status": "success", "total_files": len(results), "verdicts": summary, "results": results}
    if args.json:
        _output(result, True)
    else:
        print(f"\n文件数: {len(results)}  判定分布: {summary}")
        for item in results:
            if "error" in item:
                print(f"  [读取失败] {Path(item['file']).name}: {item['error']}")
                continue
            note = ""
            if "strip" in item and "pages_stripped" in item["strip"]:
                note = f"  -> 已写出清洗副本，清洗 {item['strip']['pages_stripped']} 页"
            print(f"  [{item['verdict']}] {Path(item['file']).name}{note}")
    raise SystemExit(0)


def _cmd_sorter(args):
    from .sorter.engine import SorterEngine
    engine = SorterEngine(args.global_config, args.tool_config or _DEFAULT_TOOL_CONFIGS["sorter"])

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

    actions = ["init", "translate", "polish", "status", "qa", "check", "export", "clean"]
    print("Translator 子命令:")
    for i, action in enumerate(actions, 1):
        print(f"{i}) {action}")
    choice = input(f"输入选项(1-{len(actions)}): ").strip()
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
        source_lang = input("源语言(留空使用配置): ").strip()
        target_lang = input("目标语言(留空使用配置): ").strip()
        if source_lang:
            kw["source_lang"] = source_lang
        if target_lang:
            kw["target_lang"] = target_lang
        threshold = input("分段阈值(留空使用配置): ").strip()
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

    result = TranslatorEngine(_DEFAULT_GLOBAL_CONFIG, _DEFAULT_TOOL_CONFIGS["translator"]).run(action=action, **kw)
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
        print("8) PDF Quality PDF OCR 质量检查")
        print("0) 退出")
        c = input("输入选项(0-8): ").strip()

        if c == "1":
            code = RenamerEngine(_DEFAULT_GLOBAL_CONFIG, _DEFAULT_TOOL_CONFIGS["renamer"]).run_interactive()
            print(f"\n(已返回主菜单，退出码={code})\n")
        elif c == "2":
            code = ClassifierEngine(_DEFAULT_GLOBAL_CONFIG, _DEFAULT_TOOL_CONFIGS["classifier"]).run_interactive(dry_run=True)
            print(f"\n(已返回主菜单，退出码={code})\n")
        elif c == "3":
            code = SorterEngine(_DEFAULT_GLOBAL_CONFIG, _DEFAULT_TOOL_CONFIGS["sorter"]).run_interactive()
            print(f"\n(已返回主菜单，退出码={code})\n")
        elif c == "4":
            log_path = input("请输入 classification_details_*.json 路径: ").strip().strip('"')
            if not log_path:
                print("路径不能为空。\n")
                continue
            code = ClassifierEngine(_DEFAULT_GLOBAL_CONFIG, _DEFAULT_TOOL_CONFIGS["classifier"]).apply_moves_from_log(log_path)
            print(f"\n(已返回主菜单，退出码={code})\n")
        elif c == "5":
            code = _interactive_scholarmd()
            print(f"\n(已返回主菜单，退出码={code})\n")
        elif c == "6":
            code = _interactive_translator()
            print(f"\n(已返回主菜单，退出码={code})\n")
        elif c == "7":
            code = EvaluatorEngine(_DEFAULT_GLOBAL_CONFIG, _DEFAULT_TOOL_CONFIGS["evaluator"]).run_interactive()
            print(f"\n(已返回主菜单，退出码={code})\n")
        elif c == "8":
            from .pdf_quality.engine import PDFQualityEngine
            input_dir = input("输入目录: ").strip().strip('"')
            if not input_dir:
                print("路径不能为空。\n")
                continue
            move = input("是否移动问题文件? (y/N): ").strip().lower() == "y"
            engine = PDFQualityEngine()
            result = engine.scan_directory(input_dir, input_dir, move)
            _output(result, False)
            print("\n(已返回主菜单)\n")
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
    p.add_argument("--global-config", default=_DEFAULT_GLOBAL_CONFIG, help="全局配置路径")
    p.add_argument("--tool-config", default=None, help="工具专用配置路径")
    p.add_argument("--json", action="store_true", help="输出 JSON（供 Agent 解析）")

    sub = p.add_subparsers(dest="command")

    r = sub.add_parser("renamer", help="批量重命名/标准化")
    r.add_argument("-i", "--input", help="输入目录")
    r.add_argument("--input-list", help="输入 CSV 清单，字段可为 current_path/path/final_path/v2_assessment_path")
    r.add_argument("-o", "--output", help="输出目录")
    r.add_argument("--service", help="AI 服务名")
    r.add_argument("--start-page", type=int, default=None)
    r.add_argument("--end-page", type=int, default=None)
    r.add_argument("--mode", choices=["category", "rename_only"])
    r.add_argument("--index", help="冻结索引 CSV，用于 stable_id/分类/原路径追溯")
    r.add_argument("--manifest", help="输出重命名 manifest CSV")
    r.add_argument("--dry-run", action="store_true", help="只生成计划和 manifest，不移动/重命名文件")
    r.add_argument("--max-workers", type=int, help="覆盖 renamer.yaml 的最大工作线程数")
    r.add_argument("--journal", help="逐条移动记录 JSONL 路径（默认写到输出目录 renamer_journal_<时间>.jsonl）")
    r.add_argument("--undo", metavar="JOURNAL", help="按 journal 撤销一次运行的改名/移动（可配合 --dry-run 先预览）")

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

    pq = sub.add_parser("pdf-quality", help="PDF OCR 质量检查")
    pq.add_argument("-i", "--input", required=True, help="输入目录")
    pq.add_argument("-o", "--output", help="输出目录（用于移动问题文件）")
    pq.add_argument("--move", action="store_true", help="移动问题文件到子文件夹")

    pl = sub.add_parser("pdf-layers", help="判定 PDF 文字层类型（原生/不可见 OCR 层/叠加层/纯图像），可输出清洗副本")
    pl.add_argument("-i", "--input", required=True, help="PDF 文件或目录（只读）")
    pl.add_argument("--max-pages", type=int, default=20, help="每个文件最多检查的页数（均匀抽样），默认 20")
    pl.add_argument("--strip", metavar="OUTDIR", help="为含不可见文字层的 PDF 在 OUTDIR 写出去除该层的副本；原文件不动，不覆盖已有文件")

    # --json 在子命令前后都可写；子命令侧默认 SUPPRESS，避免覆盖子命令前给出的全局值
    for name, sp in sub.choices.items():
        if name != "translator" and not any("--json" in a.option_strings for a in sp._actions):
            sp.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="JSON 格式输出")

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
        "pdf-quality": _cmd_pdf_quality,
        "pdf-layers": _cmd_pdf_layers,
    }
    if getattr(args, "json", False):
        global _JSON_STDOUT
        _JSON_STDOUT = sys.stdout
        with contextlib.redirect_stdout(sys.stderr):
            handlers[args.command](args)
    else:
        handlers[args.command](args)


if __name__ == "__main__":
    main()
