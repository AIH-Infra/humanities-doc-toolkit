# -*- coding: utf-8 -*-
"""TranslatorEngine — 统一入口。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from ..config.loader import load_merged_config
from .state import TranslatorState, PENDING, _hash


class TranslatorEngine:

    def __init__(self, global_config="global.yaml",
                 tool_config="translator.yaml"):
        self.config = load_merged_config(global_config, tool_config)

    def run(self, *, action: str, input_path: str, **kwargs) -> dict:
        input_abs = Path(input_path).expanduser().resolve()
        if action != "clean" and not input_abs.exists():
            return {"status": "error", "errors": [{"error": f"输入文件不存在: {input_abs}"}]}
        state_path = input_abs.parent / ".translator-state.yaml"
        return self._run(action=action, input_path=input_abs, state_path=state_path, **kwargs)

    def _run(self, *, action: str, input_path: Path, state_path: Path, **kwargs) -> dict:
        dispatch = {
            "init": self._init,
            "translate": self._translate,
            "polish": self._polish,
            "status": self._status,
            "check": self._check,
            "export": self._export,
            "clean": self._clean,
        }
        fn = dispatch.get(action)
        if not fn:
            raise ValueError(f"Unknown action: {action}")
        return fn(input_path=input_path, state_path=state_path, **kwargs)

    # ── profile resolution ──

    def _resolve(self, key: str, cli_val: str = None) -> Optional[str]:
        """CLI 参数 > translator.yaml 配置 > None"""
        return cli_val or self.config.get("translator", {}).get(key)

    @staticmethod
    def _resolve_output_path(input_path: Path, output_path: str | None, suffix: str) -> Path:
        if output_path:
            return Path(output_path).expanduser().resolve()
        return input_path.with_name(input_path.stem + suffix)

    # ── init ──

    def _init(self, *, input_path: Path, state_path: Path, output_path: str = None,
              source_lang: str = "zh", target_lang: str = "en",
              glossary: str = None, style: str = None,
              journal: str = None,
              threshold: int = 800, **_kw) -> dict:
        from .segmenter import classify_lines, build_batches

        glossary = self._resolve("glossary", glossary)
        style = self._resolve("style", style)
        journal = self._resolve("journal", journal)

        src = input_path
        text = src.read_text(encoding="utf-8")
        classified = classify_lines(text)
        batches = build_batches(classified, threshold)

        seg_id = 0
        segments: Dict[int, Dict] = {}
        for b in batches:
            for cl in b.segments:
                seg_id += 1
                segments[seg_id] = {
                    "status": PENDING,
                    "batch": b.batch_id,
                    "type": cl.kind,
                    "source_hash": _hash(cl.text),
                    "version": 0,
                    "line": cl.index,
                }

        out = self._resolve_output_path(src, output_path, "_bilingual.md")
        state = TranslatorState(state_path)
        state.init(str(src), str(out), source_lang, target_lang, segments,
                   glossary=glossary, style=style, journal=journal,
                   threshold=threshold)

        return {
            "status": "ok",
            "summary": {
                "segments": seg_id,
                "batches": len(batches),
                "source": src.name,
                "state": str(state_path),
            },
        }

    # ── status ──

    def _status(self, *, input_path: Path, state_path: Path, **_kw) -> dict:
        state = TranslatorState(state_path)
        if not state.exists():
            return {"status": "error", "errors": [{"error": "未初始化，请先运行 init"}]}
        state.load()
        summary = state.summary()
        summary["state"] = str(state_path)
        return {"status": "ok", "summary": summary}

    # ── translate ──

    def _translate(self, *, input_path: Path, state_path: Path,
                   service: str = None, batch: int = None,
                   segments: str = None,
                   glossary: str = None, style: str = None,
                   mode: str = "serial",
                   **_kw) -> dict:
        from .segmenter import classify_lines, build_batches
        from .runner import run_translation

        state = TranslatorState(state_path)
        if not state.exists():
            return {"status": "error", "errors": [{"error": "未初始化"}]}
        state.load()

        src = input_path
        text = src.read_text(encoding="utf-8")
        classified = classify_lines(text)
        threshold = state.data.get("threshold", 800)
        batches = build_batches(classified, threshold)

        svc = service or self.config.get("ai_services", {}).get(
            "active_service", "deepseek")

        target_batches = batches
        if batch is not None:
            target_batches = [b for b in batches if b.batch_id == batch]
        seg_filter = None
        if segments:
            seg_filter = {int(x) for x in segments.split(",")}

        result = run_translation(
            self.config, target_batches, state, svc,
            seg_filter=seg_filter,
            glossary=glossary or state.data.get("glossary"),
            style=style or state.data.get("style"),
            mode=mode,
        )
        state.save()
        return result

    # ── polish ──

    def _polish(self, *, input_path: Path, state_path: Path,
                service: str = None, batch: int = None,
                glossary: str = None, style: str = None,
                **_kw) -> dict:
        from .segmenter import classify_lines, build_batches
        from .polish import run_polish

        state = TranslatorState(state_path)
        if not state.exists():
            return {"status": "error", "errors": [{"error": "未初始化"}]}
        state.load()

        src = input_path
        text = src.read_text(encoding="utf-8")
        classified = classify_lines(text)
        batches = build_batches(classified, state.data.get("threshold", 800))

        svc = service or self.config.get("ai_services", {}).get(
            "active_service", "deepseek")

        target_batches = batches
        if batch is not None:
            target_batches = [b for b in batches if b.batch_id == batch]

        result = run_polish(
            self.config, target_batches, state, svc,
            glossary=glossary or state.data.get("glossary"),
            style=style or state.data.get("style"),
        )
        state.save()
        return result

    # ── check ──

    def _check(self, *, input_path: Path, state_path: Path,
               glossary: str = None, **_kw) -> dict:
        from .checker import check_consistency
        state = TranslatorState(state_path)
        if not glossary and state.exists():
            state.load()
            glossary = state.data.get("glossary")
        text = input_path.read_text(encoding="utf-8")
        return check_consistency(text, glossary)

    # ── export ──

    def _export(self, *, input_path: Path, state_path: Path, output_path: str = None,
                format: str = "source-only", **_kw) -> dict:
        from .merger import merge_bilingual, export_file
        src = input_path

        state = TranslatorState(state_path)
        if not state.exists():
            return {"status": "error", "errors": [{"error": "未初始化"}]}
        state.load()

        out = Path(output_path).expanduser().resolve() if output_path else Path(
            state.data.get("output") or src.with_name(src.stem + "_final.md")
        )
        if not out.is_absolute():
            out = out.resolve()

        bilingual = merge_bilingual(src, state)
        bilingual_path = src.with_name(src.stem + "_bilingual.md")
        bilingual_path.write_text(bilingual, encoding="utf-8")

        source_lang = state.data.get("source_lang", "zh")
        return export_file(bilingual_path, out, format, source_lang=source_lang)

    # ── clean ──

    def _clean(self, *, input_path: Path, state_path: Path,
               output_path: str = None, **_kw) -> dict:
        from .merger import clean_markers
        src = input_path
        out = Path(output_path).expanduser().resolve() if output_path else src
        return clean_markers(src, out)
