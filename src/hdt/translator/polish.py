# -*- coding: utf-8 -*-
"""审校者模式：对初步译文进行学术期刊级别的二次润色。"""
from __future__ import annotations

import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Set

from ..common.ai_client import AIClient
from .state import TranslatorState, TRANSLATED, APPROVED
from .segmenter import classify_lines, build_batches, Batch, FOOTNOTE_DEF, BODY
from .prompt_builder import _load_glossary, _load_style

_POLISH_TEMPLATE = """\
你现在是顶级社会科学学术期刊的高级审校编辑。
请对以下段落的初步译文（{{ target_lang }}）进行学术级别的润色和风格统一。

{% if style_desc -%}
期刊文风要求：{{ style_desc }}
{% endif -%}
{% if glossary_items -%}
强制术语表（必须严格遵守，纠正不一致之处）：
{% for src, tgt in glossary_items -%}
- {{ src }} → {{ tgt }}
{% endfor -%}
{% endif -%}

润色要求：
1. 提升学术地道性，优化逻辑连接词，使其符合母语学者的表达习惯
2. 保持原文核心语义不变，切勿遗漏信息
3. 保留所有 Markdown 格式标记（#、>、**、*、脚注引用 [^n] 等）
4. 【重要】只输出润色后的译文，不要解释，不要包含原文！
5. 每段单独输出，用 === 分隔各段

待润色段落：
{% for seg in segments -%}
[原文]: {{ seg.source }}
[初译]: {{ seg.translation }}
{% if not loop.last %}===
{% endif -%}
{% endfor -%}
"""

from jinja2 import Environment, BaseLoader
_env = Environment(loader=BaseLoader(), keep_trailing_newline=True)
_polish_tmpl = _env.from_string(_POLISH_TEMPLATE)

def build_polish_prompt(segments: List[Dict[str, str]], *,
                        target_lang: str = "en",
                        glossary: str = None, style: str = None) -> str:
    glossary_items = _load_glossary(glossary)
    style_desc = _load_style(style)
    return _polish_tmpl.render(
        target_lang=target_lang,
        glossary_items=glossary_items,
        style_desc=style_desc,
        segments=segments,
    )

def _parse_polish_response(text: str, seg_ids: List[int]) -> Dict[int, str]:
    parts = re.split(r"\n?={3,}\n?", text.strip())
    result = {}
    for i, sid in enumerate(seg_ids):
        if i < len(parts):
            result[sid] = parts[i].strip()
    return result

def _polish_batch(
    batch: Batch,
    client: AIClient,
    state: TranslatorState,
    state_lock: threading.Lock,
    service_name: str,
    target_lang: str,
    glossary: Optional[str],
    style: Optional[str],
) -> Dict[str, Any]:
    with state_lock:
        seg_map = {}
        for cl in batch.segments:
            for sid, seg in state.data.get("segments", {}).items():
                if seg.get("line") == cl.index and seg.get("batch") == batch.batch_id:
                    # 只润色已翻译但未批准的段落
                    if seg.get("status") == TRANSLATED:
                        trans = state.data.get("translations", {}).get(sid)
                        if trans:
                            seg_map[sid] = {"source": cl.text, "translation": trans}
                    break

    if not seg_map:
        return {"polished": 0, "error": None}

    seg_ids = list(seg_map.keys())
    segments_to_polish = [{"source": seg_map[sid]["source"], "translation": seg_map[sid]["translation"]} for sid in seg_ids]

    prompt = build_polish_prompt(
        segments_to_polish,
        target_lang=target_lang,
        glossary=glossary,
        style=style,
    )

    resp = client.chat(prompt)
    if not resp:
        return {"polished": 0, "error": {"batch": batch.batch_id, "error": "LLM 返回为空"}}

    parsed = _parse_polish_response(resp, seg_ids)
    count = 0

    with state_lock:
        for sid, polished_trans in parsed.items():
            state.set_segment_status(sid, APPROVED) # 润色后状态变为 APPROVED
            state.data.setdefault("translations", {})[sid] = polished_trans
            count += 1

    return {"polished": count, "error": None}

def run_polish(
    config: Dict[str, Any],
    batches: List[Batch],
    state: TranslatorState,
    service_name: str,
    *,
    glossary: Optional[str] = None,
    style: Optional[str] = None,
    max_workers: int = 4,
) -> dict:
    services = config.get("ai_services", {}).get("services", {})
    svc_cfg = services.get(service_name, {})
    if not svc_cfg:
        return {"status": "error", "errors": [{"error": f"未找到服务: {service_name}"}]}

    client = AIClient(svc_cfg)
    target_lang = state.data.get("target_lang", "en")

    state_lock = threading.Lock()
    polished_count = 0
    errors = []

    workers = min(max_workers, len(batches)) if batches else 1

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(
                _polish_batch, batch, client, state, state_lock,
                service_name, target_lang, glossary, style,
            ): batch.batch_id
            for batch in batches
        }
        for future in as_completed(futures):
            bid = futures[future]
            try:
                result = future.result()
            except Exception as exc:
                errors.append({"batch": bid, "error": str(exc)})
                continue
            polished_count += result["polished"]
            if result["error"]:
                errors.append(result["error"])

    return {
        "status": "ok" if not errors else "partial",
        "summary": {"polished": polished_count, "errors": len(errors)},
        "errors": errors,
    }
