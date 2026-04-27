# -*- coding: utf-8 -*-
"""文本行分类 + 阈值合并分批。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Tuple


# ── 行类型常量 ──

HEADING = "heading"
BLOCKQUOTE = "blockquote"
FOOTNOTE_DEF = "footnote_def"
META = "meta"
AUTHOR_LINE = "author_line"
KEYWORDS_LINE = "keywords_line"
BODY = "body"
BLANK = "blank"
COMMENT = "comment"
TABLE = "table"
CODE_BLOCK = "code_block"

_RE_HEADING = re.compile(r"^#{1,6}\s")
_RE_BLOCKQUOTE = re.compile(r"^>\s")
_RE_FOOTNOTE_DEF = re.compile(r"^\[\^\d+\]:")
_RE_COMMENT = re.compile(r"^<!--.*-->$")
_RE_KEYWORDS = re.compile(r"^(关键词|关键字|keywords)\s*[:：]", re.IGNORECASE)
_RE_TABLE_ROW = re.compile(r"^\|")
_RE_CODE_FENCE = re.compile(r"^(`{3,}|~{3,})")


@dataclass
class ClassifiedLine:
    index: int
    text: str
    kind: str


@dataclass
class Batch:
    batch_id: int
    segments: List[ClassifiedLine] = field(default_factory=list)
    kind: str = BODY  # body | footnote_def | heading | meta

    @property
    def char_count(self) -> int:
        return sum(len(s.text) for s in self.segments)


def classify_lines(text: str) -> List[ClassifiedLine]:
    """对每行进行类型标注。表格和代码块合并为整体段落。"""
    lines = text.splitlines()
    result: List[ClassifiedLine] = []
    in_front_matter = False
    front_matter_ended = False
    first_content_after_fm = True
    in_code_block = False
    code_fence_char = ""
    code_start = 0
    code_lines: List[str] = []
    i = 0

    while i < len(lines):
        raw = lines[i]
        s = raw.strip()

        # ── 代码块（围栏式）──
        fence_m = _RE_CODE_FENCE.match(s)
        if fence_m and not in_front_matter:
            if not in_code_block:
                in_code_block = True
                code_fence_char = fence_m.group(1)[0]
                code_start = i
                code_lines = [raw]
                i += 1
                continue
            elif s.startswith(code_fence_char):
                code_lines.append(raw)
                result.append(ClassifiedLine(code_start,
                              "\n".join(code_lines), CODE_BLOCK))
                in_code_block = False
                code_lines = []
                i += 1
                continue
        if in_code_block:
            code_lines.append(raw)
            i += 1
            continue

        # YAML front matter
        if i == 0 and s == "---":
            in_front_matter = True
            result.append(ClassifiedLine(i, raw, META))
            i += 1
            continue
        if in_front_matter:
            result.append(ClassifiedLine(i, raw, META))
            if s == "---":
                in_front_matter = False
                front_matter_ended = True
            i += 1
            continue

        if not s:
            result.append(ClassifiedLine(i, raw, BLANK))
            i += 1
            continue
        if _RE_COMMENT.match(s):
            result.append(ClassifiedLine(i, raw, COMMENT))
            i += 1
            continue
        if _RE_FOOTNOTE_DEF.match(s):
            result.append(ClassifiedLine(i, raw, FOOTNOTE_DEF))
            i += 1
            continue
        if _RE_HEADING.match(s):
            result.append(ClassifiedLine(i, raw, HEADING))
            i += 1
            continue
        if _RE_BLOCKQUOTE.match(s):
            result.append(ClassifiedLine(i, raw, BLOCKQUOTE))
            i += 1
            continue
        if _RE_KEYWORDS.match(s):
            result.append(ClassifiedLine(i, raw, KEYWORDS_LINE))
            i += 1
            continue

        # ── 表格：连续 | 开头的行合并为整体 ──
        if _RE_TABLE_ROW.match(s):
            tbl_start = i
            tbl_lines = [raw]
            j = i + 1
            while j < len(lines) and _RE_TABLE_ROW.match(lines[j].strip()):
                tbl_lines.append(lines[j])
                j += 1
            result.append(ClassifiedLine(tbl_start,
                          "\n".join(tbl_lines), TABLE))
            i = j
            continue

        # 紧跟 front matter 的短行视为作者行
        if front_matter_ended and first_content_after_fm and len(s) < 80:
            result.append(ClassifiedLine(i, raw, AUTHOR_LINE))
            first_content_after_fm = False
            i += 1
            continue
        first_content_after_fm = False

        result.append(ClassifiedLine(i, raw, BODY))
        i += 1

    # 未闭合的代码块
    if in_code_block and code_lines:
        result.append(ClassifiedLine(code_start,
                      "\n".join(code_lines), CODE_BLOCK))

    return result


# ── 可翻译类型 ──
_TRANSLATABLE = {BODY, HEADING, BLOCKQUOTE, KEYWORDS_LINE, TABLE, CODE_BLOCK}


def _estimate_tokens(text: str) -> int:
    """粗略估算 token 数：英文 ~4 字符/token，中文 ~2 字符/token，取加权平均。"""
    cjk = sum(1 for c in text if '\u4e00' <= c <= '\u9fff')
    other = len(text) - cjk
    return int(cjk / 1.5 + other / 4)


def build_batches(classified: List[ClassifiedLine],
                  threshold: int = 2048) -> List[Batch]:
    """将可翻译行按 token 阈值合并为批次。表格/代码块不拆分，脚注独立成批。"""
    batches: List[Batch] = []
    bid = 1

    # 正文/标题/块引用/表格/代码块 → 阈值合并
    acc: List[ClassifiedLine] = []
    acc_tok = 0
    for cl in classified:
        if cl.kind not in _TRANSLATABLE:
            continue
        n = _estimate_tokens(cl.text)
        if acc and acc_tok + n > threshold:
            batches.append(Batch(bid, acc, BODY))
            bid += 1
            acc = [cl]
            acc_tok = n
        else:
            acc.append(cl)
            acc_tok += n
    if acc:
        batches.append(Batch(bid, acc, BODY))
        bid += 1

    # 脚注定义 → 独立批次
    fn_lines = [cl for cl in classified if cl.kind == FOOTNOTE_DEF]
    if fn_lines:
        batches.append(Batch(bid, fn_lines, FOOTNOTE_DEF))

    return batches
