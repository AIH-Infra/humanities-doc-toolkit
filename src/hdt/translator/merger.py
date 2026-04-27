# -*- coding: utf-8 -*-
"""译文合并为双语对照 ScholarMD + export/clean。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List

from .state import TranslatorState
from .segmenter import classify_lines, BLANK, COMMENT, META, AUTHOR_LINE


_MARKER_RE = re.compile(r"^\s*<!--\s*B\d+;\s*(?:§\d+(?:/\d+)?|fn);\s*\w+\s*-->\s*$")


def merge_bilingual(input_path: Path, state: TranslatorState) -> str:
    """将原文与译文合并为 interleaved 双语对照格式。"""
    text = input_path.read_text(encoding="utf-8")
    classified = classify_lines(text)
    translations = state.data.get("translations", {})
    segments = state.data.get("segments", {})
    total_segs = len(segments)

    lines = text.splitlines()
    output: List[str] = []

    for cl in classified:
        # 不可翻译行直接透传
        if cl.kind in (BLANK, COMMENT, META, AUTHOR_LINE):
            output.append(cl.text)
            continue

        # 查找对应 seg_id
        sid = _find_seg_id(cl.index, segments)
        if sid is None or sid not in translations:
            output.append(cl.text)
            continue

        seg = segments[sid]
        batch_id = seg.get("batch", 0)
        lang_src = state.data.get("source_lang", "zh")
        lang_tgt = state.data.get("target_lang", "en")

        # 原文 + 标记（批次号, 段落号/总段落数）
        output.append(f"<!-- B{batch_id}; §{sid}/{total_segs}; {lang_src} -->")
        output.append(cl.text)
        output.append("")
        # 译文 + 标记
        output.append(f"<!-- B{batch_id}; §{sid}/{total_segs}; {lang_tgt} -->")
        output.append(translations[sid])
        output.append("")

    return "\n".join(output)


def _find_seg_id(line_index: int, segments: Dict) -> int | None:
    for sid, seg in segments.items():
        if seg.get("line") == line_index:
            return sid
    return None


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
                *, source_lang: str = "zh") -> dict:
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
        # 中文全文 + 分隔线 + 英文全文
        src_lines, tgt_lines = [], []
        current_lang = None  # None = 未标记区域
        for line in lines:
            if _MARKER_RE.match(line):
                current_lang = "zh" if "zh" in line else "en"
                continue
            if current_lang == "zh":
                src_lines.append(line)
            elif current_lang == "en":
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
