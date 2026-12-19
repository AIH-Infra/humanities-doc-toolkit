# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""逐段自动质检：发现问题不丢弃译文，而是把段落标为"待审"并写明原因。

检查项（宁可少报，不可乱报）：
- empty          译文为空
- untranslated   译文与原文几乎相同（语言不同时）
- length         长度比例明显异常（疑似漏译或夹带解释）
- footnote_refs  脚注引用 [^n] 的数量或标签不一致
- numbers        原文中 3 位以上数字（年份、页码、卷号）在译文中缺失
- glossary       原文出现了术语表词条，译文却没有用规定译名
- heading        原文是标题，译文丢了 # 标记
"""
from __future__ import annotations

import re
from collections import Counter
from difflib import SequenceMatcher
from typing import Iterable, List, Sequence, Tuple

from .segmenter import estimate_tokens

_FN_REF = re.compile(r"\[\^([^\]\s]+)\]")
_NUMBER = re.compile(r"(?<![\d.])\d{3,}(?![\d])(?!['’]?s\b)")  # "1760s" 会被译成"18世纪60年代"，不查
_LETTER_WORD = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]{3,}")
_HEADING = re.compile(r"^(#{1,6})\s")
_WORD = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ一-鿿]")


_CJK_LANGS = ("zh", "ja", "ko", "chinese", "japanese", "korean", "中文", "日文", "韩文")
_CJK_CHAR = re.compile(r"[぀-ヿ㐀-鿿가-힯]")


def _in_source_script(text: str, source_lang: str) -> bool:
    """源语言是中日韩时，原文里得有相应文字才算"源语言文本"；其他语言无法可靠判断，一律视为是。"""
    if not str(source_lang).lower().startswith(_CJK_LANGS):
        return True
    return bool(_CJK_CHAR.search(re.sub(r"\[\^[^\]]+\]:?", "", text)))


_THOUSANDS = re.compile(r"(?<=\d)[,   ](?=\d{3}(?!\d))")
# 书目条目："Surname, Given 2002: ..." / "- Surname, Given (1990), ..."；纯引注："FHA 1, 114." / "ISBN ..."
_REF_ENTRY = re.compile(r"^(?:[-*•]\s*)?[A-ZÀ-Þ][\w'’\-]+(?:\s[A-ZÀ-Þ][\w'’\-]+)?,\s+(?:[A-ZÀ-Þ][\w.'’\-]*|eds?\.)")
_REF_YEAR = re.compile(r"\b(1[4-9]\d\d|20\d\d)[a-z]?\b|forthcoming|in press", re.IGNORECASE)
_CITATION_ONLY = re.compile(r"^(?:ISBN|ISSN|DOI|[A-Z]{2,5}\s+[\dIVXL]+[,.]?\s*\d)", re.IGNORECASE)


def _norm_numbers(text: str) -> str:
    """只去掉数字内部的千位分隔符（1,000 → 1000）；"FHA 1, 134" 里的逗号和空格要保留，不能把 1 和 134 拼起来。"""
    return _THOUSANDS.sub("", text)


def _is_reference(text: str) -> bool:
    s = text.strip()
    return bool(_CITATION_ONLY.match(s) or (_REF_ENTRY.match(s) and _REF_YEAR.search(s[:200])))


def _strip_marks(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\[⚠️原著引文待核\]", "", text)).strip()


def check_segment(
    source: str,
    target: str,
    *,
    source_lang: str = "",
    target_lang: str = "",
    glossary_items: Sequence[Tuple[str, str]] = (),
    kind: str = "",
) -> List[str]:
    """返回问题列表（每项形如 ``"numbers: 1784"``）；空列表表示通过。"""
    issues: List[str] = []
    src = source or ""
    tgt = _strip_marks(target or "")
    if not tgt:
        return ["empty: 译文为空"]

    if not _WORD.search(src):
        return []  # 纯符号、纯数字的段落没什么可查

    # 原文本身不是源语言（如中文论文里的德文书目脚注）、或是书目条目/纯引注时，照录原文是对的，不算漏译
    # 只有人名、很短的引注（"Marion Heinz"、"Cf. Heinz 1994, 102."）照录也正常，至少 6 个词才查
    if source_lang and target_lang and source_lang != target_lang and _in_source_script(src, source_lang) \
            and not _is_reference(src) and (_CJK_CHAR.search(src) or len(_LETTER_WORD.findall(src)) >= 6):
        if SequenceMatcher(None, _strip_marks(src)[:600], tgt[:600]).ratio() > 0.9:
            issues.append("untranslated: 译文与原文几乎相同")

    s_tok, t_tok = estimate_tokens(_strip_marks(src)), estimate_tokens(tgt)  # 两边都压缩空白（表格常有大量填充空格）
    if s_tok >= 30:
        ratio = t_tok / max(s_tok, 1)
        if ratio < 0.35 or ratio > 3.0:
            issues.append(f"length: 长度比例异常（译文/原文 ≈ {ratio:.2f}）")

    src_fn, tgt_fn = Counter(_FN_REF.findall(src)), Counter(_FN_REF.findall(tgt))
    if src_fn != tgt_fn:
        missing = sorted((src_fn - tgt_fn).elements())
        extra = sorted((tgt_fn - src_fn).elements())
        detail = []
        if missing:
            detail.append("缺 " + ",".join(missing))
        if extra:
            detail.append("多 " + ",".join(extra))
        issues.append("footnote_refs: " + "；".join(detail))

    tgt_numbers = set(_NUMBER.findall(_norm_numbers(tgt)))
    lost = [n for n in dict.fromkeys(_NUMBER.findall(_norm_numbers(src))) if n not in tgt_numbers]
    if lost:
        issues.append("numbers: " + ",".join(lost[:8]))

    lowered = src.lower()
    for term, rendering in glossary_items:
        if not term or not rendering:
            continue
        if term.lower() in lowered and rendering.strip("*").lower() not in tgt.lower():
            issues.append(f"glossary: {term} → 应译作 {rendering}")

    m = _HEADING.match(src.strip())
    if m and not tgt.lstrip().startswith(m.group(1)):
        issues.append("heading: 译文缺少标题标记 " + m.group(1))

    return issues


def summarize(qa_map: dict) -> dict:
    """把 {sid: [issues]} 汇总为 {类别: 段数}。"""
    counts: Counter = Counter()
    for issues in (qa_map or {}).values():
        for kind in {str(i).split(":", 1)[0] for i in issues or []}:
            counts[kind] += 1
    return dict(counts)


def relevant_glossary(items: Iterable[Tuple[str, str]], texts: Iterable[str]) -> List[Tuple[str, str]]:
    """只保留在给定原文中出现过的术语，避免把整张术语表塞进每个提示。"""
    blob = "\n".join(texts).lower()
    return [(s, t) for s, t in items if s and s.lower() in blob]
