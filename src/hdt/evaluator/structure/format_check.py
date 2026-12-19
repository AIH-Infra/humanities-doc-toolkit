# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""Markdown format compliance checks."""
from __future__ import annotations

import re
from typing import Any, Dict, List


def check_format(text: str) -> Dict[str, Any]:
    """Check Markdown format compliance."""
    issues: List[Dict[str, str]] = []

    # Empty content
    if not text.strip():
        return {"issues": [{"type": "empty", "detail": "文件内容为空"}], "score": 0.0}

    # Encoding check (already UTF-8 if we got here, but check for replacement chars)
    if "\ufffd" in text:
        issues.append({"type": "encoding", "detail": f"包含 {text.count(chr(0xFFFD))} 个替换字符(U+FFFD)"})

    # Unclosed code blocks
    fences = re.findall(r'^```', text, re.MULTILINE)
    if len(fences) % 2 != 0:
        issues.append({"type": "unclosed_code_block", "detail": "存在未闭合的代码块"})

    # Broken links
    for m in re.finditer(r'\[([^\]]*)\]\(([^)]*)\)', text):
        if not m.group(2).strip():
            issues.append({"type": "empty_link", "detail": f"空链接: [{m.group(1)}]()"})

    # Consecutive blank lines (>3)
    if re.search(r'\n{4,}', text):
        issues.append({"type": "excessive_blanks", "detail": "存在连续3行以上空行"})

    score = max(0.0, 1.0 - 0.1 * len(issues))
    return {"issues": issues, "score": round(score, 4)}
