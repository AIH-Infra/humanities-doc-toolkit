# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""批次翻译执行：编号对齐、截断与错位时自动拆批、逐段质检、逐批落盘。

一批的处理顺序：
1. 取本批待译段落（默认是 pending / failed；指定 --segments 时不论状态），批内重新编号 S1..Sn；
2. 调用模型；回复被截断、编号对不上时，先原样重试一次，仍不行就把批次对半拆开递归处理；
   拆到单段还不行，该段记为 failed，其余段落照常完成；
3. 每段译文过自动质检（qa.check_segment），有问题的标为 review，不丢弃；
4. 每批结束在锁内回调 ``on_batch_done``，由引擎保存状态文件，中途断掉最多损失一批。

鉴权失败、配置错误等"再试也没用"的错误会让整次运行停下，不会把每一批都打一遍。
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from ..common.ai_client import AIClient, ChatResult, ERR_AUTH, ERR_BAD_REQUEST, ERR_CONFIG
from .prompt_builder import _load_glossary, build_prompt, parse_tagged
from .qa import check_segment, relevant_glossary
from .segmenter import BLOCKQUOTE, BODY, FOOTNOTE_DEF, Batch, ClassifiedLine, estimate_tokens
from .state import FAILED, PENDING, TranslatorState

BLOCKQUOTE_MARKER = " [⚠️原著引文待核]"
_FATAL_KINDS = (ERR_AUTH, ERR_CONFIG, ERR_BAD_REQUEST)


def _mark_blockquotes(translated: str) -> str:
    """块引用译文末尾附加引文待核标记（由代码添加，不依赖模型）。"""
    if BLOCKQUOTE_MARKER.strip() not in translated:
        translated = translated.rstrip() + BLOCKQUOTE_MARKER
    return translated


def _skewed(source: str, target: str) -> bool:
    """译文长度明显不成比例：原文够长（≥30 token）且 译文/原文 < 0.3 或 > 3。"""
    s = estimate_tokens(" ".join(source.split()))
    if s < 30:
        return False
    r = estimate_tokens(" ".join(target.split())) / s
    return r < 0.3 or r > 3.0


class FatalTranslationError(RuntimeError):
    """再试也不会好的错误（鉴权、配置、请求参数），整次运行应停止。"""


@dataclass
class _Unit:
    sid: int                 # 状态文件中的段落号
    cl: ClassifiedLine


@dataclass
class _BatchOutcome:
    batch_id: int
    done: Dict[int, Tuple[str, List[str]]] = field(default_factory=dict)  # sid -> (译文, 质检问题)
    failed: Dict[int, str] = field(default_factory=dict)                  # sid -> 原因（已拆到单段）
    deferred: Dict[int, str] = field(default_factory=dict)                # sid -> 原因（临时错误，下次再试）
    calls: int = 0
    splits: int = 0
    usage: Dict[str, int] = field(default_factory=dict)


def line_to_sid(state: TranslatorState) -> Dict[int, int]:
    """当前原文中每个翻译单元首行行号 → 段落号（需先 resync）。"""
    return {seg.get("line"): sid for sid, seg in (state.data.get("segments") or {}).items()}


class _Translator:
    def __init__(self, *, client: AIClient, state: TranslatorState, lock: threading.Lock,
                 service_name: str, source_lang: str, target_lang: str,
                 glossary_items: List[Tuple[str, str]], style: Optional[str],
                 max_output_tokens: int, base_max_tokens: Optional[int], attempts: int,
                 stop: threading.Event):
        self.client = client
        self.state = state
        self.lock = lock
        self.service_name = service_name
        self.source_lang = source_lang
        self.target_lang = target_lang
        self.glossary_items = glossary_items
        self.style = style
        self.max_output_tokens = max_output_tokens
        self.base_max_tokens = base_max_tokens
        self.attempts = max(1, attempts)
        self.stop = stop

    def _max_tokens(self, units: List[_Unit]) -> int:
        need = int(sum(estimate_tokens(u.cl.text) for u in units) * 2.2) + 256
        return min(max(self.base_max_tokens or 0, need), self.max_output_tokens)

    def _call(self, units: List[_Unit], is_fn: bool, context_str: str, out: _BatchOutcome) -> Tuple[Optional[Dict[int, str]], str, bool]:
        """一次调用。返回 (按批内编号的译文, 问题描述, 是否值得拆批)。"""
        segs = [{"id": i, "text": u.cl.text} for i, u in enumerate(units, 1)]
        prompt = build_prompt(
            segs, source_lang=self.source_lang, target_lang=self.target_lang,
            style=self.style, is_footnote=is_fn, context_str=context_str,
            glossary_items=relevant_glossary(self.glossary_items, (u.cl.text for u in units)),
        )
        res: ChatResult = self.client.complete(prompt, max_tokens=self._max_tokens(units))
        out.calls += 1
        for k, v in (res.usage or {}).items():
            if isinstance(v, int):
                out.usage[k] = out.usage.get(k, 0) + v
        if not res.ok:
            if res.error_kind in _FATAL_KINDS:
                raise FatalTranslationError(f"{res.error_kind}: {res.error}")
            return None, f"{res.error_kind}: {res.error}", False  # 临时错误：拆批无益
        if res.truncated:
            return None, "输出被截断（finish_reason=length）", True
        parsed, problems = parse_tagged(res.text or "", range(1, len(units) + 1))
        if problems:
            return None, "；".join(problems), True
        if len(units) > 1:
            # 编号齐全但内容在段间挪动（常见于被分页截断的句子）：某段过短、某段过长 → 视为错位，重试/拆批
            skewed = [i for i, u in enumerate(units, 1) if _skewed(u.cl.text, parsed[i])]
            if skewed:
                return None, "疑似段间错位（长度比例异常）: " + ",".join(f"S{i}" for i in skewed), True
        return parsed, "", False

    def translate_units(self, units: List[_Unit], is_fn: bool, context_str: str, out: _BatchOutcome) -> None:
        if not units or self.stop.is_set():
            return
        reason, splittable = "", False
        for _ in range(self.attempts):
            if self.stop.is_set():
                return
            parsed, reason, splittable = self._call(units, is_fn, context_str, out)
            if parsed is not None:
                for i, u in enumerate(units, 1):
                    out.done[u.sid] = (self._finish(u, parsed[i]), [])
                return
            if not splittable:
                break
        if splittable and len(units) > 1:
            out.splits += 1
            mid = len(units) // 2
            self.translate_units(units[:mid], is_fn, context_str, out)
            self.translate_units(units[mid:], is_fn, "", out)
            return
        target = out.failed if splittable else out.deferred
        for u in units:
            target[u.sid] = reason

    def _finish(self, unit: _Unit, text: str) -> str:
        if unit.cl.kind == BLOCKQUOTE:
            text = _mark_blockquotes(text)
        return text

    def qa(self, unit: _Unit, text: str) -> List[str]:
        return check_segment(
            unit.cl.text, text, source_lang=self.source_lang, target_lang=self.target_lang,
            glossary_items=relevant_glossary(self.glossary_items, [unit.cl.text]), kind=unit.cl.kind,
        )


def _select_units(batch: Batch, state: TranslatorState, sid_of_line: Dict[int, int],
                  seg_filter: Optional[Set[int]]) -> List[_Unit]:
    segments = state.data.get("segments", {}) or {}
    units = []
    for cl in batch.segments:
        sid = sid_of_line.get(cl.index)
        if sid is None:
            continue
        if seg_filter is not None:
            if sid in seg_filter:
                units.append(_Unit(sid, cl))
        elif segments.get(sid, {}).get("status", PENDING) in (PENDING, FAILED):
            units.append(_Unit(sid, cl))
    return units


def _build_context(prev: Optional[Batch], state: TranslatorState, sid_of_line: Dict[int, int]) -> str:
    """串行模式：取上一正文批次最后 3 段的原文与译文作参考。"""
    if prev is None or prev.kind != BODY:
        return ""
    translations = state.data.get("translations", {}) or {}
    parts = []
    for cl in prev.segments[-3:]:
        trans = translations.get(sid_of_line.get(cl.index))
        if trans:
            parts.append(f"原文: {cl.text}\n译文: {trans}")
    if not parts:
        return ""
    return "参考上下文（前文，仅供保持文风与术语一致，不要翻译）：\n" + "\n---\n".join(parts) + "\n"


def run_translation(
    config: Dict[str, Any],
    batches: List[Batch],
    state: TranslatorState,
    service_name: str,
    *,
    seg_filter: Optional[Set[int]] = None,
    batch_filter: Optional[Set[int]] = None,
    glossary: Optional[str] = None,
    style: Optional[str] = None,
    max_workers: int = 4,
    mode: str = "serial",
    on_batch_done: Optional[Callable[[], None]] = None,
    progress: Optional[Callable[[Dict[str, Any]], None]] = None,
    client: Optional[AIClient] = None,
) -> dict:
    """执行翻译。``state`` 须已按当前原文 resync；``batches`` 传全部批次（串行上下文要用前一批），
    只译其中一部分时用 ``batch_filter``。

    mode="serial"   学术论文：串行，带上一批译文作上下文；
    mode="parallel" 批量文档：多线程，无上下文。

    ``progress`` 每批结束回调一次（服务版用来发事件）；``translator.max_job_tokens`` 设了的话，
    累计用量达到上限后不再发起新的调用，剩余段落保持待译，状态为 partial。
    """
    tr_cfg = config.get("translator", {}) or {}
    if client is None:
        services = config.get("ai_services", {}).get("services", {})
        svc_cfg = services.get(service_name, {})
        if not svc_cfg:
            return {"status": "error", "errors": [{"error": f"未找到服务: {service_name}"}]}
        client = AIClient(svc_cfg, name=service_name,
                          timeout=float(tr_cfg.get("request_timeout", 300)))
    if not client.has_keys:
        return {"status": "error", "errors": [{"error": f"服务 {service_name} 没有可用 API 密钥"}]}

    lock = threading.Lock()
    stop = threading.Event()
    worker = _Translator(
        client=client, state=state, lock=lock, service_name=service_name,
        source_lang=state.data.get("source_lang", "zh"),
        target_lang=state.data.get("target_lang", "en"),
        glossary_items=_load_glossary(glossary), style=style,
        max_output_tokens=int(tr_cfg.get("max_output_tokens", 8192)),
        base_max_tokens=tr_cfg.get("max_tokens"),
        attempts=int(tr_cfg.get("batch_attempts", 2)),
        stop=stop,
    )
    sid_of_line = line_to_sid(state)
    totals = {"translated": 0, "review": 0, "failed": 0, "deferred": 0,
              "calls": 0, "splits": 0, "batches": 0}
    usage: Dict[str, int] = {}
    errors: List[Dict[str, Any]] = []
    fatal: List[str] = []
    budget = int(tr_cfg.get("max_job_tokens") or 0)
    budget_hit: List[int] = []

    def _commit(batch: Batch, out: _BatchOutcome) -> None:
        with lock:
            for sid, (text, _) in out.done.items():
                unit = next(u for u in units_by_batch[batch.batch_id] if u.sid == sid)
                issues = worker.qa(unit, text)
                state.set_translation(sid, text, qa=issues)
                totals["review" if issues else "translated"] += 1
            for sid, reason in out.failed.items():
                state.set_error(sid, reason, failed=True)
                totals["failed"] += 1
            for sid, reason in out.deferred.items():
                state.set_error(sid, reason)
                totals["deferred"] += 1
            if out.failed or out.deferred:
                errors.append({"batch": batch.batch_id,
                               "failed": sorted(out.failed), "deferred": sorted(out.deferred),
                               "error": next(iter({**out.failed, **out.deferred}.values()))})
            if out.calls:
                state.record_batch(batch.batch_id, sorted(u.sid for u in units_by_batch[batch.batch_id]),
                                   service_name, calls=out.calls, splits=out.splits, usage=dict(out.usage))
            totals["calls"] += out.calls
            totals["splits"] += out.splits
            totals["batches"] += 1
            for k, v in out.usage.items():
                usage[k] = usage.get(k, 0) + v
            used = usage.get("input_tokens", 0) + usage.get("output_tokens", 0)
            if budget and not budget_hit and used >= budget:
                budget_hit.append(used)
                stop.set()
            if on_batch_done:
                on_batch_done()
            if progress:
                try:
                    progress({"stage": "translate", "batch": batch.batch_id,
                              "done": len(out.done), "failed": len(out.failed),
                              "deferred": len(out.deferred), "calls": out.calls,
                              "usage": dict(out.usage), "totals": dict(totals)})
                except Exception:
                    pass

    units_by_batch: Dict[int, List[_Unit]] = {}
    for b in batches:
        if batch_filter is not None and b.batch_id not in batch_filter:
            units_by_batch[b.batch_id] = []
            continue
        units_by_batch[b.batch_id] = _select_units(b, state, sid_of_line, seg_filter)
    todo = [b for b in batches if units_by_batch[b.batch_id]]

    def _do(batch: Batch, context_str: str) -> None:
        if stop.is_set():
            return
        out = _BatchOutcome(batch.batch_id)
        try:
            worker.translate_units(units_by_batch[batch.batch_id], batch.kind == FOOTNOTE_DEF, context_str, out)
        except FatalTranslationError as exc:
            stop.set()
            with lock:
                fatal.append(str(exc))
        _commit(batch, out)

    if mode == "serial":
        by_id = {b.batch_id: b for b in batches}
        for b in todo:
            if stop.is_set():
                break
            _do(b, _build_context(by_id.get(b.batch_id - 1), state, sid_of_line))
    else:
        workers = max(1, min(max_workers, len(todo)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_do, b, ""): b.batch_id for b in todo}
            for fut in as_completed(futures):
                try:
                    fut.result()
                except Exception as exc:  # 意外错误：记下，不影响其他批次
                    errors.append({"batch": futures[fut], "error": f"{type(exc).__name__}: {exc}"})

    if fatal:
        status = "error"
        errors.insert(0, {"error": fatal[0], "fatal": True})
    elif errors or budget_hit:
        status = "partial"
    else:
        status = "ok"
    summary = dict(totals)
    summary["errors"] = len(errors)
    summary["usage"] = {**usage, "total_tokens": usage.get("input_tokens", 0) + usage.get("output_tokens", 0)} if usage else {}
    summary["skipped_batches"] = len(batches) - len(todo)
    if budget_hit:
        summary["budget_exhausted"] = {"limit": budget, "used": budget_hit[0]}
    return {"status": status, "summary": summary, "errors": errors}
