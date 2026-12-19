# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""文本分类 + 段落合并 + 阈值分批。

分段单位是 **Markdown 段落**，不是物理行：
- 连续的正文行（中间没有空行）按 Markdown 语义属于同一段，合并成一个翻译单元。
  OCR / Contexture 输出常见硬换行，逐行翻译会把一句话切成几段分别翻。
- 连续的块引用行合并为一个单元（保留各行的 ``>`` 前缀）。
- 脚注定义支持数字和命名标签（``[^12]:``、``[^note-a]:``），缩进续行并入该脚注。
- 代码块、注释、front matter 原样保留，不送翻译。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List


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
_RE_BLOCKQUOTE = re.compile(r"^>")
_RE_FOOTNOTE_DEF = re.compile(r"^\[\^[^\]\s]+\]:")
_RE_COMMENT = re.compile(r"^<!--.*-->$")
_RE_KEYWORDS = re.compile(r"^(关键词|关键字|keywords|schlüsselwörter|mots-clés)\s*[:：]", re.IGNORECASE)
_RE_TABLE_ROW = re.compile(r"^\|")
_RE_CODE_FENCE = re.compile(r"^(`{3,}|~{3,})")
# 原样保留、不送翻译的独立行：Contexture 页码 {N}、分隔线、单独一行的图片、只有锚点的 HTML 行
_RE_PASSTHROUGH = re.compile(
    r"^(\{\d+\}|-{3,}|\*{3,}|_{3,}|!\[[^\]]*\]\([^)]*\)|(<span[^>]*>\s*</span>\s*)+|<a\s[^>]*>\s*</a>)$")
MARKUP = "markup"


def _is_cjk(ch: str) -> bool:
    o = ord(ch)
    return 0x3000 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF or 0xFF00 <= o <= 0xFFEF


def join_wrapped(prev: str, nxt: str, *, dehyphenate: bool = True) -> str:
    """把硬换行的两行拼成一行：CJK 之间不加空格；行尾连字符 + 小写开头视为断词。"""
    a, b = prev.rstrip(), nxt.strip()
    if not a:
        return b
    if not b:
        return a
    if dehyphenate and len(a) >= 2 and a[-1] in "-­" and a[-2].isalpha() and b[0].islower():
        return a[:-1] + b
    if _is_cjk(a[-1]) and _is_cjk(b[0]):
        return a + b
    return a + " " + b


def _is_plain_text(s: str) -> bool:
    """非空、且不是标题/引文/脚注/注释/表格/代码围栏的行。"""
    return bool(s) and not (_RE_HEADING.match(s) or _RE_BLOCKQUOTE.match(s) or _RE_FOOTNOTE_DEF.match(s)
                            or _RE_COMMENT.match(s) or _RE_TABLE_ROW.match(s) or _RE_CODE_FENCE.match(s))


_SENTENCE_END = re.compile(r"[.!?。！？…:;：；\"”’»)）\]】>]\s*$")
_CONTINUES_LATIN = re.compile(r"^[a-zà-öø-ÿß]")


def _page_split_head(result: list, line: str):
    """当前正文行是不是上一页段落的续文？是则返回那个段落在 result 中的下标。

    条件：往回只隔着空行、页码 / 分隔线 / 页注释，且其中至少有一个分页标记；
    上一段末尾没有句末标点；当前行以小写拉丁字母开头，或两边都是中日韩文字。
    """
    k = len(result) - 1
    saw_break = False
    while k >= 0 and result[k].kind in (BLANK, MARKUP, COMMENT):
        saw_break = saw_break or result[k].kind in (MARKUP, COMMENT)
        k -= 1
    if k < 0 or not saw_break or result[k].kind != BODY:
        return None
    prev = result[k].text.rstrip()
    if not prev or _SENTENCE_END.search(prev):
        return None
    if _CONTINUES_LATIN.match(line) or (_is_cjk(prev[-1]) and _is_cjk(line[0])):
        return k
    return None


@dataclass
class ClassifiedLine:
    index: int          # 该单元首行在原文中的行号（0 起）
    text: str
    kind: str
    end: int = -1       # 该单元末行行号（含）；-1 表示与 index 相同

    @property
    def last(self) -> int:
        return self.index if self.end < 0 else self.end


@dataclass
class Batch:
    batch_id: int
    segments: List[ClassifiedLine] = field(default_factory=list)
    kind: str = BODY  # body | footnote_def

    @property
    def char_count(self) -> int:
        return sum(len(s.text) for s in self.segments)


def classify_lines(text: str, *, join_paragraphs: bool = True, dehyphenate: bool = True) -> List[ClassifiedLine]:
    """对文本做单元划分与类型标注。"""
    lines = text.splitlines()
    result: List[ClassifiedLine] = []
    in_front_matter = False
    front_matter_ended = False
    first_content_after_fm = True
    in_code_block = False
    code_fence = ""
    code_start = 0
    code_lines: List[str] = []
    i = 0

    def _prev_is(kind: str, line_no: int) -> bool:
        return bool(result) and result[-1].kind == kind and result[-1].last == line_no - 1

    while i < len(lines):
        raw = lines[i]
        s = raw.strip()

        # ── 代码块（围栏式）──
        fence_m = _RE_CODE_FENCE.match(s)
        if fence_m and not in_front_matter:
            if not in_code_block:
                in_code_block = True
                code_fence = fence_m.group(1)
                code_start = i
                code_lines = [raw]
                i += 1
                continue
            if s.startswith(code_fence[0] * len(code_fence)):
                code_lines.append(raw)
                result.append(ClassifiedLine(code_start, "\n".join(code_lines), CODE_BLOCK, i))
                in_code_block = False
                code_lines = []
                i += 1
                continue
        if in_code_block:
            code_lines.append(raw)
            i += 1
            continue

        # ── YAML front matter ──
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
        if _RE_PASSTHROUGH.match(s):
            result.append(ClassifiedLine(i, raw, MARKUP))
            i += 1
            continue
        # 作者行只认 front matter 之后的第一个实际内容行；先出现标题、引文等就不再有作者行
        if first_content_after_fm and not (front_matter_ended and _is_plain_text(s)):
            first_content_after_fm = False
        if _RE_FOOTNOTE_DEF.match(s):
            result.append(ClassifiedLine(i, raw, FOOTNOTE_DEF))
            i += 1
            # 脚注续行：紧随其后、有缩进的非空行
            while i < len(lines) and lines[i].strip() and lines[i][:1] in (" ", "\t") \
                    and not _RE_FOOTNOTE_DEF.match(lines[i].strip()):
                cur = result[-1]
                cur.text = join_wrapped(cur.text, lines[i], dehyphenate=dehyphenate)
                cur.end = i
                i += 1
            continue
        if _RE_HEADING.match(s):
            result.append(ClassifiedLine(i, raw, HEADING))
            i += 1
            continue
        if _RE_BLOCKQUOTE.match(s):
            if join_paragraphs and _prev_is(BLOCKQUOTE, i):
                result[-1].text += "\n" + raw
                result[-1].end = i
            else:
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
            result.append(ClassifiedLine(tbl_start, "\n".join(tbl_lines), TABLE, j - 1))
            i = j
            continue

        # 紧跟 front matter 的短行视为作者行（句末有标点、下一行紧接正文的不算：那是被硬换行截断的正文）
        if front_matter_ended and first_content_after_fm and len(s) < 80 \
                and s[-1] not in "，,；;：:、" and not (i + 1 < len(lines) and _is_plain_text(lines[i + 1].strip())):
            result.append(ClassifiedLine(i, raw, AUTHOR_LINE))
            first_content_after_fm = False
            i += 1
            continue
        first_content_after_fm = False

        if join_paragraphs and _prev_is(BODY, i):
            result[-1].text = join_wrapped(result[-1].text, raw, dehyphenate=dehyphenate)
            result[-1].end = i
        elif join_paragraphs and (k := _page_split_head(result, s)) is not None:
            # 被分页截断的段落：中间的页码、分隔线、空行并入该单元的行范围（导出时页码放回译文之后）
            head = result[k]
            del result[k + 1:]
            head.text = join_wrapped(head.text, raw, dehyphenate=dehyphenate)
            head.end = i
        else:
            result.append(ClassifiedLine(i, raw, BODY))
        i += 1

    # 未闭合的代码块：原样保留
    if in_code_block and code_lines:
        result.append(ClassifiedLine(code_start, "\n".join(code_lines), CODE_BLOCK, len(lines) - 1))

    return result


# ── 可翻译类型（代码块不翻译）──
TRANSLATABLE = {BODY, HEADING, BLOCKQUOTE, KEYWORDS_LINE, TABLE}
_TRANSLATABLE = TRANSLATABLE  # 兼容旧名


def estimate_tokens(text: str) -> int:
    """粗略估算 token 数：CJK 约 1.5 字/token，其他约 4 字符/token。"""
    cjk = sum(1 for c in text if _is_cjk(c))
    other = len(text) - cjk
    return int(cjk / 1.5 + other / 4) + 1


_estimate_tokens = estimate_tokens  # 兼容旧名


def build_batches(classified: List[ClassifiedLine], threshold: int = 2048) -> List[Batch]:
    """按 token 阈值合并为批次。正文与脚注分开成批，两者都受阈值约束。"""
    batches: List[Batch] = []
    bid = 1

    def _fill(units: List[ClassifiedLine], kind: str):
        nonlocal bid
        acc: List[ClassifiedLine] = []
        acc_tok = 0
        for cl in units:
            n = estimate_tokens(cl.text)
            if acc and acc_tok + n > threshold:
                batches.append(Batch(bid, acc, kind))
                bid += 1
                acc, acc_tok = [], 0
            acc.append(cl)
            acc_tok += n
        if acc:
            batches.append(Batch(bid, acc, kind))
            bid += 1

    _fill([cl for cl in classified if cl.kind in TRANSLATABLE], BODY)
    _fill([cl for cl in classified if cl.kind == FOOTNOTE_DEF], FOOTNOTE_DEF)
    return batches
