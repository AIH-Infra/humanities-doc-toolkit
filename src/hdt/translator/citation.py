# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""引用格式转换正则。"""
from __future__ import annotations

import re
from typing import List, Tuple

import yaml


# 内置默认转换规则
_BUILTIN_PATTERNS: List[Tuple[str, str, str]] = [
    ("中文书名号→斜体", r"《(.+?)》", r"*\1*"),
    ("中文引号→英文引号", '[\u201c\u201d](.+?)[\u201c\u201d]', '"\\1"'),
    ("中文冒号→英文冒号", r"：", ": "),
    ("中文分号→英文分号", r"；", "; "),
]


def load_patterns(journal_yaml: str | None = None) -> List[Tuple[str, re.Pattern, str]]:
    """加载引用格式转换规则。返回 [(name, compiled_re, replacement)]。"""
    rules: List[Tuple[str, re.Pattern, str]] = []

    # 内置规则
    for name, frm, to in _BUILTIN_PATTERNS:
        rules.append((name, re.compile(frm), to))

    # 用户自定义规则
    if journal_yaml:
        from pathlib import Path
        p = Path(journal_yaml)
        if p.exists():
            cfg = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            for pat in cfg.get("patterns", []):
                rules.append((
                    pat.get("name", "custom"),
                    re.compile(pat["from"]),
                    pat["to"],
                ))
    return rules


def apply_citation_patterns(text: str, rules: List[Tuple[str, re.Pattern, str]]) -> str:
    """对文本应用所有引用格式转换规则。"""
    for _, pattern, repl in rules:
        text = pattern.sub(repl, text)
    return text
