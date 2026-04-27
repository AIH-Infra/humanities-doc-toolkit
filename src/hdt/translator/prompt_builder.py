# -*- coding: utf-8 -*-
"""Jinja2 模板渲染 prompt。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from jinja2 import Environment, BaseLoader

# ── 内置模板 ──

_BODY_TEMPLATE = """\
你是一位学术翻译专家，请将以下{{ source_lang }}学术文本翻译为{{ target_lang }}。

{% if style_desc -%}
文风要求：{{ style_desc }}
{% endif -%}
{% if glossary_items -%}
术语表（必须严格遵守）：
{% for src, tgt in glossary_items -%}
- {{ src }} → {{ tgt }}
{% endfor -%}
{% endif -%}
{% if citation_note -%}
引用规范：{{ citation_note }}
{% endif -%}

翻译要求：
1. 保持学术语体，忠实原文语义
2. 块引用（以 > 开头的行）翻译后末尾附加 [⚠️原著引文待核]
3. 保留 Markdown 格式标记（#、>、**、*、脚注引用 [^n] 等）
4. 每段翻译单独输出，用 === 分隔各段

{% if context_str -%}
{{ context_str }}
{% endif -%}

原文段落：
{% for seg in segments -%}
{{ seg.text }}
{% if not loop.last %}===
{% endif -%}
{% endfor -%}
"""

_FOOTNOTE_TEMPLATE = """\
你是一位学术翻译专家，请将以下脚注从{{ source_lang }}翻译为{{ target_lang }}。

{% if glossary_items -%}
术语表：
{% for src, tgt in glossary_items -%}
- {{ src }} → {{ tgt }}
{% endfor -%}
{% endif -%}

要求：
1. 保留脚注定义格式 [^n]:
2. 书名号《》转为斜体 *书名*
3. 每条脚注单独输出，用 === 分隔

脚注：
{% for seg in segments -%}
{{ seg.text }}
{% endfor -%}
"""

_env = Environment(loader=BaseLoader(), keep_trailing_newline=True)
_body_tmpl = _env.from_string(_BODY_TEMPLATE)
_footnote_tmpl = _env.from_string(_FOOTNOTE_TEMPLATE)


def _load_glossary(path: Optional[str]) -> List[tuple]:
    """加载术语表，返回 [(源, 目标)] 列表。"""
    if not path:
        return []
    p = Path(path)
    if not p.exists():
        return []
    cfg = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    items = []
    for src, tgt in cfg.get("terms", {}).items():
        if isinstance(tgt, str):
            items.append((src, tgt))
        elif isinstance(tgt, dict):
            items.append((src, tgt.get("default", "")))
    return items


def _load_style(path: Optional[str]) -> str:
    if not path:
        return ""
    p = Path(path)
    if not p.exists():
        return ""
    cfg = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    parts = []
    if cfg.get("target_style"):
        parts.append(cfg["target_style"])
    if cfg.get("description"):
        parts.append(cfg["description"])
    return "；".join(parts)


def build_prompt(segments: List[Dict[str, Any]], *,
                 source_lang: str = "zh", target_lang: str = "en",
                 glossary: str = None, style: str = None,
                 is_footnote: bool = False,
                 citation_note: str = "",
                 context_str: str = "") -> str:
    """渲染翻译 prompt。"""
    glossary_items = _load_glossary(glossary)
    style_desc = _load_style(style)
    tmpl = _footnote_tmpl if is_footnote else _body_tmpl

    return tmpl.render(
        source_lang=source_lang,
        target_lang=target_lang,
        glossary_items=glossary_items,
        style_desc=style_desc,
        citation_note=citation_note,
        segments=segments,
        context_str=context_str,
    )
