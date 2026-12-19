# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""TranslatorEngine — 统一入口。

每个动作都按**当前原文**重新分段，并用 ``state.resync`` 把状态对齐到当前段落：
原文改动、行号漂移后，没变的段落保留译文，变了的回到待译，不会张冠李戴。

状态文件按文档区分：``.<文件名>.translator-state.yaml``。
同一目录下原有的 ``.translator-state.yaml`` 只要记录的源文件就是本文件，仍会继续使用。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..config.loader import load_merged_config
from .segmenter import Batch, ClassifiedLine, build_batches, classify_lines
from .doclock import DocLock, LockBusy
from .state import TranslatorState

_DEFAULTS = {"source_lang": "zh", "target_lang": "en", "threshold": 2048}


def state_path_for(input_abs: Path) -> Path:
    legacy = input_abs.parent / ".translator-state.yaml"
    if legacy.exists():
        try:
            st = TranslatorState(legacy)
            st.load()
            if Path(str(st.data.get("source", ""))).resolve() == input_abs:
                return legacy
        except Exception:
            pass
    return input_abs.parent / f".{input_abs.name}.translator-state.yaml"


class TranslatorEngine:

    def __init__(self, global_config="global.yaml",
                 tool_config="translator.yaml"):
        self.config = load_merged_config(global_config, tool_config)

    def run(self, *, action: str, input_path: str, **kwargs) -> dict:
        input_abs = Path(input_path).expanduser().resolve()
        if action != "clean" and not input_abs.exists():
            return {"status": "error", "errors": [{"error": f"输入文件不存在: {input_abs}"}]}
        state_path = kwargs.pop("state_path", None) or state_path_for(input_abs)
        return self._run(action=action, input_path=input_abs, state_path=Path(state_path), **kwargs)

    def _run(self, *, action: str, input_path: Path, state_path: Path, **kwargs) -> dict:
        dispatch = {
            "init": self._init,
            "translate": self._translate,
            "polish": self._polish,
            "status": self._status,
            "qa": self._qa,
            "check": self._check,
            "export": self._export,
            "clean": self._clean,
        }
        fn = dispatch.get(action)
        if not fn:
            raise ValueError(f"Unknown action: {action}")
        return fn(input_path=input_path, state_path=state_path, **kwargs)

    # ── 配置与分段 ──

    @property
    def _tr_cfg(self) -> Dict[str, Any]:
        return self.config.get("translator", {}) or {}

    def _resolve(self, key: str, cli_val=None):
        """CLI 参数 > translator.yaml 配置 > 内置默认"""
        if cli_val is not None and cli_val != "":
            return cli_val
        val = self._tr_cfg.get(key)
        return val if val is not None else _DEFAULTS.get(key)

    @staticmethod
    def _resolve_output_path(input_path: Path, output_path: str | None, suffix: str) -> Path:
        if output_path:
            return Path(output_path).expanduser().resolve()
        return input_path.with_name(input_path.stem + suffix)

    @staticmethod
    def _segment(text: str, threshold: int, join_paragraphs: bool) -> Tuple[List[ClassifiedLine], List[Batch]]:
        classified = classify_lines(text, join_paragraphs=join_paragraphs)
        return classified, build_batches(classified, threshold)

    @staticmethod
    def _units(batches: List[Batch]):
        return [(cl, b.batch_id) for b in batches for cl in b.segments]

    def _open(self, input_path: Path, state_path: Path) -> Tuple[Optional[TranslatorState], List[Batch], Dict[str, int]]:
        """加载状态并按当前原文对齐；原文有变化时立刻保存。"""
        state = TranslatorState(state_path)
        if not state.exists():
            return None, [], {}
        state.load()
        # 旧状态（schema 1）是逐行分段的，沿用逐行，否则所有段落都会对不上
        join = bool(state.data.get("join_paragraphs", int(state.data.get("schema", 1)) >= 2))
        _, batches = self._segment(input_path.read_text(encoding="utf-8"),
                                   int(state.data.get("threshold", 800)), join)
        stats = state.resync(self._units(batches))
        if stats["added"] or stats["dropped"] or "join_paragraphs" not in state.data:
            state.data["join_paragraphs"] = join
            state.save()
        return state, batches, stats

    def _service(self, service: Optional[str]) -> str:
        return service or self.config.get("ai_services", {}).get("active_service", "deepseek")

    # ── init ──

    def _init(self, *, input_path: Path, state_path: Path, output_path: str = None,
              source_lang: str = None, target_lang: str = None,
              glossary: str = None, style: str = None,
              journal: str = None, threshold: int = None,
              force: bool = False, **_kw) -> dict:
        state = TranslatorState(state_path)
        if state.exists() and not force:
            state.load()
            if state.data.get("translations"):
                return {"status": "error", "errors": [{
                    "error": f"状态文件已有译文，拒绝覆盖：{state_path}。确需重来请加 --force（会丢弃已有译文）"}]}

        threshold = int(self._resolve("threshold", threshold))
        join = bool(self._tr_cfg.get("join_paragraphs", True))
        _, batches = self._segment(input_path.read_text(encoding="utf-8"), threshold, join)

        out = self._resolve_output_path(input_path, output_path, "_translated.md")
        state = TranslatorState(state_path)
        state.init(str(input_path), str(out),
                   self._resolve("source_lang", source_lang), self._resolve("target_lang", target_lang),
                   {}, glossary=self._resolve("glossary", glossary), style=self._resolve("style", style),
                   journal=self._resolve("journal", journal), threshold=threshold)
        state.data["join_paragraphs"] = join
        state.resync(self._units(batches))
        state.save()

        return {
            "status": "ok",
            "summary": {
                "segments": len(state.data["segments"]),
                "batches": len(batches),
                "source": input_path.name,
                "state": str(state_path),
            },
        }

    # ── status ──

    def _status(self, *, input_path: Path, state_path: Path, **_kw) -> dict:
        from .qa import summarize
        state, _, stats = self._open(input_path, state_path)
        if state is None:
            return {"status": "error", "errors": [{"error": "未初始化，请先运行 init"}]}
        summary: Dict[str, Any] = state.summary()
        qa = summarize(state.data.get("qa"))
        if qa:
            summary["qa"] = qa
        if stats.get("added") or stats.get("dropped"):
            summary["source_changed"] = stats
        if state.data.get("orphans"):
            summary["orphans"] = len(state.data["orphans"])
        summary["state"] = str(state_path)
        return {"status": "ok", "summary": summary}

    # ── qa：按当前规则与术语表重新质检已有译文，不调用模型 ──

    def _qa(self, *, input_path: Path, state_path: Path, glossary: str = None, **_kw) -> dict:
        from .prompt_builder import _load_glossary
        from .qa import check_segment, relevant_glossary, summarize
        from .runner import line_to_sid
        from .state import POLISHED, REVIEW, TRANSLATED

        state, batches, _ = self._open(input_path, state_path)
        if state is None:
            return {"status": "error", "errors": [{"error": "未初始化，请先运行 init"}]}
        terms = _load_glossary(glossary or state.data.get("glossary"))
        sid_of_line = line_to_sid(state)
        translations = state.data.get("translations", {}) or {}
        segs = state.data.get("segments", {}) or {}
        changed = 0
        for b in batches:
            for cl in b.segments:
                sid = sid_of_line.get(cl.index)
                if sid is None or sid not in translations:
                    continue
                status = segs[sid].get("status")
                if status not in (TRANSLATED, REVIEW, POLISHED):
                    continue  # pending / failed / 人工确认过的不动
                issues = check_segment(cl.text, translations[sid],
                                       source_lang=state.data.get("source_lang", ""),
                                       target_lang=state.data.get("target_lang", ""),
                                       glossary_items=relevant_glossary(terms, [cl.text]), kind=cl.kind)
                if issues:
                    state.data.setdefault("qa", {})[sid] = issues
                    new_status = REVIEW
                else:
                    state.data.setdefault("qa", {}).pop(sid, None)
                    new_status = TRANSLATED if status == REVIEW else status
                if new_status != status:
                    segs[sid]["status"] = new_status
                    changed += 1
        state.save()
        summary: Dict[str, Any] = state.summary()
        summary["status_changed"] = changed
        qa = summarize(state.data.get("qa"))
        if qa:
            summary["qa"] = qa
        return {"status": "ok", "summary": summary}

    # ── translate ──

    def _translate(self, *, input_path: Path, state_path: Path,
                   service: str = None, batch: int = None,
                   segments: str = None,
                   glossary: str = None, style: str = None,
                   mode: str = "serial", workers: int = None, progress=None,
                   **_kw) -> dict:
        from .runner import run_translation

        def work(lock: DocLock) -> dict:
            state, batches, _ = self._open(input_path, state_path)
            if state is None:
                return {"status": "error", "errors": [{"error": "未初始化，请先运行 init"}]}
            seg_filter = {int(x) for x in str(segments).split(",") if x.strip()} if segments else None
            return run_translation(
                self.config, batches, state, self._service(service),
                seg_filter=seg_filter,
                batch_filter={int(batch)} if batch is not None else None,
                glossary=glossary or state.data.get("glossary"),
                style=style or state.data.get("style"),
                mode=mode,
                max_workers=int(workers or self._tr_cfg.get("max_workers", 4)),
                on_batch_done=lambda: (state.save(), lock.touch()), progress=progress,
            )

        return self._locked(state_path, work)

    def _locked(self, state_path: Path, work) -> dict:
        """在文档锁内执行写状态的动作；已有进程在处理同一文档时直接报错，不并发写。"""
        lock = DocLock(state_path, stale_seconds=float(self._tr_cfg.get("lock_stale_seconds", 1800)))
        try:
            lock.acquire()
        except LockBusy as exc:
            return {"status": "error", "errors": [{"error": str(exc), "locked": True}]}
        try:
            return work(lock)
        finally:
            lock.release()

    # ── polish ──

    def _polish(self, *, input_path: Path, state_path: Path,
                service: str = None, batch: int = None,
                glossary: str = None, style: str = None,
                workers: int = None, progress=None,
                **_kw) -> dict:
        from .polish import run_polish

        def work(lock: DocLock) -> dict:
            state, batches, _ = self._open(input_path, state_path)
            if state is None:
                return {"status": "error", "errors": [{"error": "未初始化，请先运行 init"}]}
            return run_polish(
                self.config, batches, state, self._service(service),
                batch_filter={int(batch)} if batch is not None else None,
                glossary=glossary or state.data.get("glossary"),
                style=style or state.data.get("style"),
                max_workers=int(workers or self._tr_cfg.get("max_workers", 4)),
                on_batch_done=lambda: (state.save(), lock.touch()), progress=progress,
            )

        return self._locked(state_path, work)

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

        state, _, _ = self._open(input_path, state_path)
        if state is None:
            return {"status": "error", "errors": [{"error": "未初始化，请先运行 init"}]}

        out = Path(output_path).expanduser().resolve() if output_path else Path(
            state.data.get("output") or input_path.with_name(input_path.stem + "_final.md")
        )
        if not out.is_absolute():
            out = out.resolve()

        bilingual = merge_bilingual(input_path, state)
        bilingual_path = input_path.with_name(input_path.stem + "_bilingual.md")
        if out == bilingual_path and format != "interleaved":
            out = input_path.with_name(input_path.stem + f"_{format}.md")
        bilingual_path.write_text(bilingual, encoding="utf-8")

        result = export_file(bilingual_path, out, format,
                             source_lang=state.data.get("source_lang", "zh"),
                             target_lang=state.data.get("target_lang", "en"))
        summary = state.summary()
        untranslated = sum(n for k, n in summary.items() if k in ("pending", "failed"))
        if untranslated:
            result["summary"]["untranslated"] = untranslated
            result["status"] = "partial"
        if summary.get("review"):
            result["summary"]["review"] = summary["review"]
        return result

    # ── clean ──

    def _clean(self, *, input_path: Path, state_path: Path,
               output_path: str = None, **_kw) -> dict:
        from .merger import clean_markers
        src = input_path
        out = (Path(output_path).expanduser().resolve() if output_path
               else src.with_name(f"{src.stem}_clean{src.suffix}"))
        return clean_markers(src, out)
