# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""译文合并为双语对照 ScholarMD + export/clean。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List

from .state import TranslatorState
from .segmenter import classify_lines, BLANK, COMMENT, META, AUTHOR_LINE, MARKUP, _RE_COMMENT, _RE_PASSTHROUGH


_MARKER_RE = re.compile(r"^\s*<!--\s*B\d+;\s*(?:§\d+(?:/\d+)?|fn);\s*[\w-]+\s*-->\s*$")
_MARKER_LANG_RE = re.compile(r";\s*([\w-]+)\s*-->\s*$")


def merge_bilingual(input_path: Path, state: TranslatorState) -> str:
    """将原文与译文合并为 interleaved 双语对照格式。``state`` 须已按当前原文 resync。

    原文部分照抄原始行（保留硬换行），译文跟在其后；没有译文的单元原样透传。
    """
    text = input_path.read_text(encoding="utf-8")
    raw_lines = text.splitlines()
    join = bool(state.data.get("join_paragraphs", int(state.data.get("schema", 1)) >= 2))
    classified = classify_lines(text, join_paragraphs=join)
    translations = state.data.get("translations", {}) or {}
    segments = state.data.get("segments", {}) or {}
    sid_of_line = {seg.get("line"): sid for sid, seg in segments.items()}
    total_segs = len(segments)
    lang_src = state.data.get("source_lang", "zh")
    lang_tgt = state.data.get("target_lang", "en")

    output: List[str] = []
    for cl in classified:
        original = "\n".join(raw_lines[cl.index:cl.last + 1]) if cl.kind != BLANK else cl.text
        if cl.kind in (BLANK, COMMENT, META, AUTHOR_LINE, MARKUP):
            output.append(original)
            continue
        sid = sid_of_line.get(cl.index)
        if sid is None or sid not in translations:
            output.append(original)
            continue
        batch_id = segments[sid].get("batch", 0)
        # 跨页拼接的段落：行范围里夹着页码/分隔线，原文块里去掉，放到译文之后，导出时页码不丢
        span = raw_lines[cl.index:cl.last + 1]
        carried = [ln for ln in span if _RE_PASSTHROUGH.match(ln.strip()) or _RE_COMMENT.match(ln.strip())]
        if carried:
            body: List[str] = []
            for ln in span:
                if ln in carried or (not ln.strip() and body and not body[-1].strip()):
                    continue
                body.append(ln)
            original = "\n".join(body).strip("\n")
        output.append(f"<!-- B{batch_id}; §{sid}/{total_segs}; {lang_src} -->")
        output.append(original)
        output.append("")
        output.append(f"<!-- B{batch_id}; §{sid}/{total_segs}; {lang_tgt} -->")
        output.append(translations[sid])
        output.append("")
        for ln in carried:
            output.extend([ln, ""])

    return "\n".join(output)


def _collapse_blanks(lines: List[str]) -> List[str]:
    """合并连续空行为单个空行，去除首尾空行。"""
    out: List[str] = []
    for line in lines:
        if line.strip() == "" and out and out[-1].strip() == "":
            continue
        out.append(line)
    # 去除首尾空行
    while out and out[0].strip() == "":
        out.pop(0)
    while out and out[-1].strip() == "":
        out.pop()
    return out


def export_file(src: Path, out: Path, fmt: str = "source-only",
                *, source_lang: str = "zh", target_lang: str = "en") -> dict:
    """导出最终文件。根据 format 过滤标记和原文/译文。"""
    text = src.read_text(encoding="utf-8")
    lines = text.splitlines()
    result: List[str] = []

    if fmt == "source-only":
        # 状态机：source_lang 标记后跳过原文，保留译文
        lang_state = "normal"
        pat = re.compile(rf";\s*{re.escape(source_lang)}\s*-->")
        for line in lines:
            if _MARKER_RE.match(line):
                if pat.search(line):
                    lang_state = "skip_source"
                else:
                    lang_state = "normal"
                continue
            if lang_state == "skip_source":
                continue
            result.append(line)
        result = _collapse_blanks(result)
    elif fmt == "parallel":
        # 原文全文 + 分隔线 + 译文全文
        src_lines, tgt_lines = [], []
        current_lang = None  # None = 未标记区域
        for line in lines:
            if _MARKER_RE.match(line):
                m = _MARKER_LANG_RE.search(line)
                current_lang = "src" if m and m.group(1) == source_lang else "tgt"
                continue
            if current_lang == "src":
                src_lines.append(line)
            elif current_lang == "tgt":
                tgt_lines.append(line)
            else:
                # 未标记内容（front matter / 作者行等）→ 仅放入源侧
                src_lines.append(line)
        src_lines = _collapse_blanks(src_lines)
        tgt_lines = _collapse_blanks(tgt_lines)
        result = src_lines + ["", "---", ""] + tgt_lines
    else:  # interleaved — 保留原样，仅去掉标记注释
        result = [l for l in lines if not _MARKER_RE.match(l)]

    out.write_text("\n".join(result), encoding="utf-8")
    return {"status": "ok", "summary": {"output": str(out), "format": fmt}}


def clean_markers(src: Path, out: Path) -> dict:
    """过滤所有 <!-- B{n}; §{n}; {lang} --> 段落标记注释。"""
    text = src.read_text(encoding="utf-8")
    lines = [l for l in text.splitlines() if not _MARKER_RE.match(l)]
    out.write_text("\n".join(lines), encoding="utf-8")
    return {"status": "ok", "summary": {"output": str(out)}}
