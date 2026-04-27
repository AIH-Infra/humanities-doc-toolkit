# -*- coding: utf-8 -*-
"""LLM 调用 + 批次执行 + 结果解析（支持多线程并行）。"""
from __future__ import annotations

import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Set

from ..common.ai_client import AIClient
from .prompt_builder import build_prompt
from .state import TranslatorState, TRANSLATED, PENDING
from .segmenter import Batch, FOOTNOTE_DEF, BLOCKQUOTE, BODY


def _parse_response(text: str, seg_ids: List[int]) -> Dict[int, str]:
    """解析 LLM 返回，按 === 分隔对应各段。"""
    parts = re.split(r"\n?={3,}\n?", text.strip())
    result = {}
    for i, sid in enumerate(seg_ids):
        if i < len(parts):
            result[sid] = parts[i].strip()
    return result


def _mark_blockquotes(translated: str) -> str:
    """块引用译文末尾附加引文待核标记。"""
    marker = " [⚠️原著引文待核]"
    if marker not in translated:
        translated = translated.rstrip() + marker
    return translated


def _translate_batch(
    batch: Batch,
    client: AIClient,
    state: TranslatorState,
    state_lock: threading.Lock,
    service_name: str,
    source_lang: str,
    target_lang: str,
    seg_filter: Optional[Set[int]],
    glossary: Optional[str],
    style: Optional[str],
    context_str: str = "",
) -> Dict[str, Any]:
    """翻译单个批次，返回 {translated: int, error: dict|None}。"""
    with state_lock:
        seg_map = _build_seg_map(batch, state, seg_filter)
    if not seg_map:
        return {"translated": 0, "error": None}

    seg_ids = list(seg_map.keys())
    segments = [{"id": sid, "text": seg_map[sid]} for sid in seg_ids]
    is_fn = batch.kind == FOOTNOTE_DEF

    prompt = build_prompt(
        segments,
        source_lang=source_lang,
        target_lang=target_lang,
        glossary=glossary,
        style=style,
        is_footnote=is_fn,
        context_str=context_str,
    )

    resp = client.chat(prompt)
    if not resp:
        return {"translated": 0,
                "error": {"batch": batch.batch_id, "error": "LLM 返回为空"}}

    parsed = _parse_response(resp, seg_ids)
    count = 0

    with state_lock:
        for sid, trans in parsed.items():
            seg_info = state.get_segment(sid)
            if seg_info and seg_info.get("type") == BLOCKQUOTE:
                trans = _mark_blockquotes(trans)
            state.set_segment_status(sid, TRANSLATED)
            state.data.setdefault("translations", {})[sid] = trans
            count += 1
        state.record_batch(batch.batch_id, seg_ids, service_name)

    return {"translated": count, "error": None}


def _build_context(batch_index: int, batches: List[Batch], state: TranslatorState) -> str:
    """提取前一个批次的译文作为上下文参考。"""
    if batch_index == 0:
        return ""
    prev_batch = batches[batch_index - 1]
    if prev_batch.kind != BODY:
        return ""
        
    context_parts = []
    for cl in prev_batch.segments[-3:]:  # 取前一批次的最后3段作为上下文
        for sid, seg in state.data.get("segments", {}).items():
            if seg.get("line") == cl.index and seg.get("batch") == prev_batch.batch_id:
                trans = state.data.get("translations", {}).get(sid)
                if trans:
                    context_parts.append(f"原文: {cl.text}\n译文: {trans}")
                break
    
    if not context_parts:
        return ""
    return "参考上下文（前文内容，请保持文风和术语一致）：\n" + "\n---\n".join(context_parts) + "\n\n"

def run_translation(
    config: Dict[str, Any],
    batches: List[Batch],
    state: TranslatorState,
    service_name: str,
    *,
    seg_filter: Optional[Set[int]] = None,
    glossary: Optional[str] = None,
    style: Optional[str] = None,
    max_workers: int = 4,
    mode: str = "serial",
) -> dict:
    """执行翻译，返回结果 dict。

    mode="serial"  — 学术论文模式：串行执行，滑动窗口上下文真正生效。
    mode="parallel" — 批量文档模式：多线程并行，无上下文，速度优先。
    """
    services = config.get("ai_services", {}).get("services", {})
    svc_cfg = services.get(service_name, {})
    if not svc_cfg:
        return {"status": "error", "errors": [{"error": f"未找到服务: {service_name}"}]}

    client = AIClient(svc_cfg)
    source_lang = state.data.get("source_lang", "zh")
    target_lang = state.data.get("target_lang", "en")

    state_lock = threading.Lock()
    translated_count = 0
    errors = []

    if mode == "serial":
        # 串行模式：每批次翻译完后再构建下一批次的上下文，滑动窗口真正有效
        for i, batch in enumerate(batches):
            context_str = _build_context(i, batches, state)
            result = _translate_batch(
                batch, client, state, state_lock,
                service_name, source_lang, target_lang,
                seg_filter, glossary, style, context_str,
            )
            translated_count += result["translated"]
            if result["error"]:
                errors.append(result["error"])
    else:
        # 并行模式：多线程，无滑动窗口上下文
        workers = min(max_workers, len(batches)) if batches else 1
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {}
            for i, batch in enumerate(batches):
                future = pool.submit(
                    _translate_batch, batch, client, state, state_lock,
                    service_name, source_lang, target_lang,
                    seg_filter, glossary, style, "",
                )
                futures[future] = batch.batch_id

            for future in as_completed(futures):
                bid = futures[future]
                try:
                    result = future.result()
                except Exception as exc:
                    errors.append({"batch": bid, "error": str(exc)})
                    continue
                translated_count += result["translated"]
                if result["error"]:
                    errors.append(result["error"])

    return {
        "status": "ok" if not errors else "partial",
        "summary": {"translated": translated_count, "errors": len(errors)},
        "errors": errors,
    }


def _build_seg_map(
    batch: Batch, state: TranslatorState, seg_filter: Optional[Set[int]]
) -> Dict[int, str]:
    """构建批次内需要翻译的 {seg_id: source_text} 映射。

    无 seg_filter 时仅翻译 PENDING 段落；
    有 seg_filter 时仅翻译 filter 中指定的段落（无论状态）。
    """
    result = {}
    segments = state.data.get("segments", {})
    for cl in batch.segments:
        for sid, seg in segments.items():
            if seg.get("line") != cl.index or seg.get("batch") != batch.batch_id:
                continue
            if seg_filter:
                if sid in seg_filter:
                    result[sid] = cl.text
            else:
                if seg.get("status") == PENDING:
                    result[sid] = cl.text
            break
    return result
