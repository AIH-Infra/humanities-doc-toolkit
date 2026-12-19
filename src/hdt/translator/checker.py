# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""术语一致性全文校验 + 引文标记检查。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional

import yaml


def _load_glossary(path: Optional[str]) -> Dict[str, str]:
    if not path:
        return {}
    p = Path(path)
    if not p.exists():
        return {}
    cfg = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    terms = {}
    for src, tgt in cfg.get("terms", {}).items():
        if isinstance(tgt, str):
            terms[src] = tgt
        elif isinstance(tgt, dict):
            terms[src] = tgt.get("default", "")
    return terms


def _term_in_text(term: str, text: str) -> bool:
    """检查术语是否出现在文本中，支持英文常见词形变化（复数/过去式等）。"""
    if term in text:
        return True
    # 构建允许常见英文后缀的正则: category → categor(y|ies|ied|ying|ys)
    # 简化处理：以词干为前缀做 word-boundary 匹配
    escaped = re.escape(term)
    pattern = rf"(?i)\b{escaped}(?:s|es|ies|ed|ing|tion|ly)?\b"
    if re.search(pattern, text):
        return True
    # 处理 y→ies 变化: category → categories
    if term.endswith("y"):
        stem = term[:-1]
        alt = re.escape(stem) + r"(?:y|ies|ied|ying)"
        if re.search(rf"(?i)\b{alt}\b", text):
            return True
    return False


def check_consistency(text: str, glossary_path: Optional[str] = None) -> dict:
    """术语一致性全文扫描 + 块引用引文标记检查。"""
    terms = _load_glossary(glossary_path)
    issues: List[dict] = []

    lines = text.splitlines()

    # 跳过 front matter 区域
    fm_end = 0
    if lines and lines[0].strip() == "---":
        for j in range(1, len(lines)):
            if lines[j].strip() == "---":
                fm_end = j + 1
                break

    # 术语一致性检查
    for src_term, expected_tgt in terms.items():
        if not expected_tgt:
            continue
        for i, line in enumerate(lines, 1):
            if i <= fm_end:
                continue
            if src_term in line:
                # 扩大上下文窗口到前后 6 行
                ctx = "\n".join(lines[max(0, i-2):min(len(lines), i+6)])
                if not _term_in_text(expected_tgt, ctx):
                    issues.append({
                        "type": "terminology",
                        "line": i,
                        "term": src_term,
                        "expected": expected_tgt,
                    })

    # 块引用引文标记检查
    marker = "[⚠️原著引文待核]"
    for i, line in enumerate(lines, 1):
        if line.strip().startswith(">") and "en" in _get_nearby_marker(lines, i - 1):
            if marker not in line:
                issues.append({
                    "type": "citation_marker_missing",
                    "line": i,
                    "text": line[:60],
                })

    return {
        "status": "ok" if not issues else "warning",
        "summary": {"issues": len(issues)},
        "issues": issues,
    }


def _get_nearby_marker(lines: List[str], idx: int) -> str:
    """查找当前行附近的段落标记注释，判断语言。"""
    for offset in range(-2, 0):
        j = idx + offset
        if 0 <= j < len(lines) and "<!--" in lines[j]:
            return lines[j]
    return ""
