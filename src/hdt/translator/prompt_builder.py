# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""翻译提示的渲染与回复解析。

输出格式用**编号标记**而不是分隔符：每段以 ``[[S1]]``、``[[S2]]`` 开头。
解析时逐个核对编号，缺段、多段、重号都能发现，不会像按 ``===`` 顺序对齐那样整体错位。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import yaml
from jinja2 import BaseLoader, Environment

# ── 内置模板 ──

_COMMON_RULES = """\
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
"""

_BODY_TEMPLATE = """\
你是一位学术翻译专家，请将下列{{ source_lang }}学术文本译为{{ target_lang }}。

""" + _COMMON_RULES + """
翻译要求：
1. 忠实原文，保持学术语体；不增不减，不加译注或解释。
2. 原样保留 Markdown 标记（#、>、**、*、表格竖线）、脚注引用 [^n]，以及数字、年份、页码、卷号。
3. 每段译文前单独一行写出与原文相同的编号标记（如 [[S3]]）。编号必须与原文一一对应：不得合并、拆分或遗漏段落。
4. 只输出带编号的译文，不要任何开场白或说明。

{% if context_str -%}
{{ context_str }}
{% endif -%}
原文：
{% for seg in segments -%}
[[S{{ seg.id }}]]
{{ seg.text }}
{% endfor -%}
"""

_FOOTNOTE_TEMPLATE = """\
你是一位学术翻译专家，请将下列脚注从{{ source_lang }}译为{{ target_lang }}。

""" + _COMMON_RULES + """
要求：
1. 保留每条脚注开头的定义标记（如 [^12]:），书名、人名的原文写法可在译名后括注。
2. 原样保留数字、年份、页码、卷号与文献缩写。
3. 每条译文前单独一行写出与原文相同的编号标记（如 [[S3]]），一一对应，不得合并、拆分或遗漏。
4. 只输出带编号的译文，不要任何开场白或说明。

脚注：
{% for seg in segments -%}
[[S{{ seg.id }}]]
{{ seg.text }}
{% endfor -%}
"""

_env = Environment(loader=BaseLoader(), keep_trailing_newline=True)
_body_tmpl = _env.from_string(_BODY_TEMPLATE)
_footnote_tmpl = _env.from_string(_FOOTNOTE_TEMPLATE)

_TAG_RE = re.compile(r"\[\[\s*S(\d+)\s*\]\]")


def _load_glossary(path: Optional[str]) -> List[Tuple[str, str]]:
    """加载术语表，返回 [(源, 目标)] 列表。"""
    if not path:
        return []
    p = Path(path)
    if not p.exists():
        return []
    cfg = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    items = []
    for src, tgt in (cfg.get("terms") or {}).items():
        if isinstance(tgt, str):
            items.append((str(src), tgt))
        elif isinstance(tgt, dict):
            items.append((str(src), tgt.get("default", "")))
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
        parts.append(str(cfg["target_style"]))
    if cfg.get("description"):
        parts.append(str(cfg["description"]))
    return "；".join(parts)


def build_prompt(segments: List[Dict[str, Any]], *,
                 source_lang: str = "zh", target_lang: str = "en",
                 glossary: str = None, style: str = None,
                 is_footnote: bool = False,
                 citation_note: str = "",
                 context_str: str = "",
                 glossary_items: Optional[Sequence[Tuple[str, str]]] = None) -> str:
    """渲染翻译提示。``segments`` 每项含 ``id``（批内编号）与 ``text``。

    ``glossary_items`` 给出时直接使用（调用方已按本批原文筛过），否则从 ``glossary`` 文件加载。
    """
    items = list(glossary_items) if glossary_items is not None else _load_glossary(glossary)
    tmpl = _footnote_tmpl if is_footnote else _body_tmpl
    return tmpl.render(
        source_lang=source_lang,
        target_lang=target_lang,
        glossary_items=items,
        style_desc=_load_style(style),
        citation_note=citation_note,
        segments=segments,
        context_str=context_str,
    )


def parse_tagged(text: str, expected_ids: Sequence[int]) -> Tuple[Dict[int, str], List[str]]:
    """按编号解析回复。返回 (译文映射, 问题列表)；问题列表非空表示本批不可直接采用。"""
    parts = _TAG_RE.split(text or "")
    found: Dict[int, str] = {}
    problems: List[str] = []
    # parts = [前言, id1, 正文1, id2, 正文2, ...]
    for i in range(1, len(parts) - 1, 2):
        sid = int(parts[i])
        body = parts[i + 1].strip()
        if sid in found:
            problems.append(f"编号重复: S{sid}")
            continue
        found[sid] = body
    expected = list(expected_ids)
    missing = [s for s in expected if s not in found]
    extra = [s for s in found if s not in set(expected)]
    if not parts or len(parts) == 1:
        problems.append("回复中没有编号标记")
    if missing:
        problems.append("缺少编号: " + ",".join(f"S{s}" for s in missing))
    if extra:
        problems.append("多出编号: " + ",".join(f"S{s}" for s in extra))
    empty = [s for s in expected if s in found and not found[s]]
    if empty:
        problems.append("空译文: " + ",".join(f"S{s}" for s in empty))
    return {s: found[s] for s in expected if s in found and found[s]}, problems
