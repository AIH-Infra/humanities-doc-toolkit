# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""审校润色：对已有译文做二次润色。

- 只处理 translated / review 状态的段落；润色后状态为 polished（"approved" 留给人工确认）；
- 覆盖前把旧译文存进 ``drafts[sid]``（列表，按时间追加），随时可以回看或退回；
- 润色稿同样过自动质检，问题比原译文多时**不采用**，保留原译文并记录原因；
- 回复用编号标记对齐；截断或编号对不上时先重试、再对半拆批，拆到单段仍失败则保留原译文（润色失败不影响已有译文）。
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Dict, List, Optional, Set

from jinja2 import BaseLoader, Environment

from ..common.ai_client import AIClient, ERR_AUTH, ERR_BAD_REQUEST, ERR_CONFIG
from .prompt_builder import _load_glossary, _load_style, parse_tagged
from .qa import check_segment, relevant_glossary
from .runner import line_to_sid
from .segmenter import Batch, estimate_tokens
from .state import POLISHED, REVIEW, TRANSLATED, TranslatorState, _now

_POLISH_TEMPLATE = """\
你是人文学科学术出版的资深审校编辑。请对下列段落的初译（{{ target_lang }}）做学术润色与风格统一。

{% if style_desc -%}
文风要求：{{ style_desc }}
{% endif -%}
{% if glossary_items -%}
术语表（必须严格遵守，纠正不一致之处）：
{% for src, tgt in glossary_items -%}
- {{ src }} → {{ tgt }}
{% endfor -%}
{% endif -%}

润色要求：
1. 对照原文核对语义，不增不减；改正误译、漏译，使表达符合该语言学术写作习惯。
2. 保留全部 Markdown 标记（#、>、**、*、表格竖线）、脚注引用 [^n]，以及数字、年份、页码。
3. 每段润色稿前单独一行写出与下方相同的编号标记（如 [[S2]]），一一对应，不得合并、拆分或遗漏。
4. 只输出带编号的润色稿，不要解释，不要重复原文。

待润色段落：
{% for seg in segments -%}
[[S{{ seg.id }}]]
原文：{{ seg.source }}
初译：{{ seg.translation }}
{% endfor -%}
"""

_env = Environment(loader=BaseLoader(), keep_trailing_newline=True)
_polish_tmpl = _env.from_string(_POLISH_TEMPLATE)
_FATAL_KINDS = (ERR_AUTH, ERR_CONFIG, ERR_BAD_REQUEST)


def build_polish_prompt(segments: List[Dict[str, Any]], *,
                        target_lang: str = "en",
                        glossary: str = None, style: str = None,
                        glossary_items=None) -> str:
    items = list(glossary_items) if glossary_items is not None else _load_glossary(glossary)
    return _polish_tmpl.render(
        target_lang=target_lang,
        glossary_items=items,
        style_desc=_load_style(style),
        segments=segments,
    )


def run_polish(
    config: Dict[str, Any],
    batches: List[Batch],
    state: TranslatorState,
    service_name: str,
    *,
    batch_filter: Optional[Set[int]] = None,
    glossary: Optional[str] = None,
    style: Optional[str] = None,
    max_workers: int = 4,
    on_batch_done: Optional[Callable[[], None]] = None,
    progress: Optional[Callable[[Dict[str, Any]], None]] = None,
    client: Optional[AIClient] = None,
) -> dict:
    tr_cfg = config.get("translator", {}) or {}
    if client is None:
        services = config.get("ai_services", {}).get("services", {})
        svc_cfg = services.get(service_name, {})
        if not svc_cfg:
            return {"status": "error", "errors": [{"error": f"未找到服务: {service_name}"}]}
        client = AIClient(svc_cfg, name=service_name, timeout=float(tr_cfg.get("request_timeout", 300)))
    if not client.has_keys:
        return {"status": "error", "errors": [{"error": f"服务 {service_name} 没有可用 API 密钥"}]}

    source_lang = state.data.get("source_lang", "zh")
    target_lang = state.data.get("target_lang", "en")
    all_terms = _load_glossary(glossary)
    max_out = int(tr_cfg.get("max_output_tokens", 8192))
    attempts = max(1, int(tr_cfg.get("batch_attempts", 2)))
    sid_of_line = line_to_sid(state)
    lock = threading.Lock()
    stop = threading.Event()
    totals = {"polished": 0, "kept_original": 0, "failed_batches": 0, "calls": 0}
    errors: List[Dict[str, Any]] = []

    def _qa(src: str, text: str, kind: str) -> List[str]:
        return check_segment(src, text, source_lang=source_lang, target_lang=target_lang,
                             glossary_items=relevant_glossary(all_terms, [src]), kind=kind)

    def _do(batch: Batch) -> None:
        if stop.is_set():
            return
        with lock:
            segs = state.data.get("segments", {}) or {}
            trans = state.data.get("translations", {}) or {}
            work = []
            for cl in batch.segments:
                sid = sid_of_line.get(cl.index)
                if sid is not None and segs.get(sid, {}).get("status") in (TRANSLATED, REVIEW) and trans.get(sid):
                    work.append((sid, cl, trans[sid]))
        if not work:
            return
        usage: Dict[str, int] = {}
        results: Dict[int, str] = {}    # sid -> 润色稿
        failures: Dict[int, str] = {}   # sid -> 原因（保留原译文）
        calls = [0]

        def _call(part) -> tuple:
            """一次调用：返回 (按批内编号的润色稿 | None, 问题, 是否值得拆批)。"""
            items = [{"id": i, "source": cl.text, "translation": t} for i, (_, cl, t) in enumerate(part, 1)]
            prompt = build_polish_prompt(
                items, target_lang=target_lang, style=style,
                glossary_items=relevant_glossary(all_terms, (cl.text for _, cl, _ in part)),
            )
            need = int(sum(estimate_tokens(t) for _, _, t in part) * 1.6) + 256
            res = client.complete(prompt, max_tokens=min(max(need, int(tr_cfg.get("max_tokens") or 0)), max_out))
            calls[0] += 1
            for k, v in (res.usage or {}).items():
                if isinstance(v, int):
                    usage[k] = usage.get(k, 0) + v
            if not res.ok:
                if res.error_kind in _FATAL_KINDS:
                    stop.set()
                return None, f"{res.error_kind}: {res.error}", False
            if res.truncated:
                return None, "输出被截断（finish_reason=length）", True
            parsed, problems = parse_tagged(res.text or "", range(1, len(part) + 1))
            if problems:
                return None, "；".join(problems), True
            return parsed, "", False

        def _polish_part(part) -> None:
            """与翻译相同的兜底：原样重试，仍不行就对半拆；拆到单段仍失败则保留原译文。"""
            if not part or stop.is_set():
                return
            reason, splittable = "", False
            for _ in range(attempts):
                if stop.is_set():
                    return
                parsed, reason, splittable = _call(part)
                if parsed is not None:
                    for i, (sid, _, _) in enumerate(part, 1):
                        results[sid] = parsed[i]
                    return
                if not splittable:
                    break
            if splittable and len(part) > 1:
                mid = len(part) // 2
                _polish_part(part[:mid])
                _polish_part(part[mid:])
                return
            for sid, _, _ in part:
                failures[sid] = reason

        _polish_part(work)

        with lock:
            totals["calls"] += calls[0]
            if failures:
                totals["failed_batches"] += 1
                errors.append({"batch": batch.batch_id, "segments": sorted(failures),
                               "error": next(iter(failures.values())), "fatal": stop.is_set()})
            for sid, cl, old in work:
                if sid not in results:
                    continue
                new = results[sid]
                if cl.kind == "blockquote" and "原著引文待核" in old and "原著引文待核" not in new:
                    new = new.rstrip() + " [⚠️原著引文待核]"
                new_issues = _qa(cl.text, new, cl.kind)
                old_issues = _qa(cl.text, old, cl.kind)
                if len(new_issues) > len(old_issues):
                    totals["kept_original"] += 1
                    state.data.setdefault("errors", {})[sid] = (
                        "润色稿未采用（质检问题增多）：" + "；".join(new_issues))
                    continue
                state.data.setdefault("drafts", {}).setdefault(sid, []).append(
                    {"text": old, "stage": "translate", "replaced": _now()})
                state.set_translation(sid, new, status=POLISHED, qa=new_issues)
                totals["polished"] += 1
            if calls[0]:
                state.record_batch(batch.batch_id, [sid for sid, _, _ in work], service_name,
                                   stage="polish", calls=calls[0], usage=dict(usage))
            if on_batch_done:
                on_batch_done()
            if progress:
                try:
                    progress({"stage": "polish", "batch": batch.batch_id, "ok": not failures,
                              "usage": dict(usage), "totals": dict(totals)})
                except Exception:
                    pass

    todo = [b for b in batches if batch_filter is None or b.batch_id in batch_filter]
    workers = max(1, min(max_workers, len(todo) or 1))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_do, b): b.batch_id for b in todo}
        for fut in as_completed(futures):
            try:
                fut.result()
            except Exception as exc:
                errors.append({"batch": futures[fut], "error": f"{type(exc).__name__}: {exc}"})

    fatal = any(e.get("fatal") for e in errors)
    summary = dict(totals)
    summary["errors"] = len(errors)
    return {"status": "error" if fatal else ("partial" if errors else "ok"),
            "summary": summary, "errors": errors}
