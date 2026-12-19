# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""ScholarMD 迁移管线，兼容 PDF (Marker) 和 Doc (pandoc decompile) 两种来源。

PDF 路径: Pass1(剥离PDF标记) → Pass3(编辑注释) → Pass2(跨页拼接) → Pass4(脚注重建) → 压缩 → Pass5(标题) → Pass6(front matter)
Doc 路径: 压缩 → Pass5(标题) → Pass6(front matter)
"""
from __future__ import annotations

import re
from pathlib import Path


# ── Pass 1: 剥离 PDF 物理标记 ──

_RE_PAGE_ANCHOR = re.compile(r"^\{\d+\}$")
_RE_PAGE_SEP = re.compile(r"^-[\s-]{2,}$")
_RE_PAGE_COMMENT = re.compile(r"^<!--\s*Page:\s*(\S+)\s*-->$")


def _pass1_strip_pdf_marks(lines: list[str], *, keep_pages: bool = False) -> list[str]:
    """删除页锚 {N}、页分隔线；页码注释可选保留为 <!-- p:N --> 。"""
    out: list[str] = []
    for line in lines:
        s = line.strip()
        if _RE_PAGE_ANCHOR.match(s) or _RE_PAGE_SEP.match(s):
            continue
        pm = _RE_PAGE_COMMENT.match(s)
        if pm:
            if keep_pages:
                out.append(f"<!-- p:{pm.group(1)} -->")
            continue
        out.append(line)
    # 压缩连续空行为最多 2 个
    result: list[str] = []
    blank_count = 0
    for line in out:
        if line.strip() == "":
            blank_count += 1
            if blank_count <= 2:
                result.append(line)
        else:
            blank_count = 0
            result.append(line)
    return result


# ── Pass 2: 跨页段落拼接 ──

# 句末标点 → 段落完整，不拼接
_SENTENCE_END = {"\u3002", "\uff1f", "\uff01", "\u201d", "\u300b", "\uff09", ")"}
# CJK 统一汉字范围检测
_CJK_RANGE = (0x4E00, 0x9FFF)
# 强续接标点：几乎确定是句中截断
_STRONG_CONT = set("，,、；;：:—…")


def _join_strength(prev_line: str) -> int:
    """0=不拼接, 1=弱(需页断证据), 2=强(总是拼接)。"""
    s = prev_line.rstrip()
    if not s:
        return 0
    last = s[-1]
    if last in _SENTENCE_END:
        return 0
    if last in _STRONG_CONT:
        return 2
    if _CJK_RANGE[0] <= ord(last) <= _CJK_RANGE[1]:
        return 1
    if last.isalpha():
        return 1
    return 0


def _is_footnote_def(line: str) -> bool:
    """行是否为脚注定义（以 <span id= 开头）。"""
    return line.lstrip().startswith("<span id=")


def _is_fn_continuation(line: str) -> bool:
    """行是否为脚注续行（裸 <sup> 开头，无 <span>）。"""
    s = line.lstrip()
    return s.startswith("<sup>") and not s.startswith("<span")


def _pass2_join_paragraphs(lines: list[str]) -> list[str]:
    """拼接被页分割打断的段落。脚注定义行不参与拼接。"""
    result: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip() == "" or _is_footnote_def(line) or line.lstrip().startswith("#"):
            result.append(line)
            i += 1
            continue
        # 非空正文行：检查是否需要与下一非空行拼接
        while i + 1 < len(lines):
            strength = _join_strength(line)
            if strength == 0:
                break
            next_line = lines[i + 1]
            # 遇到空行、脚注定义行或脚注续行：扫描间隙
            if next_line.strip() == "" or _is_footnote_def(next_line) or _is_fn_continuation(next_line):
                j = i + 1
                has_fn = False
                blank_run = 0
                has_page_break = False
                while j < len(lines) and (lines[j].strip() == "" or _is_footnote_def(lines[j]) or _is_fn_continuation(lines[j])):
                    if _is_footnote_def(lines[j]) or _is_fn_continuation(lines[j]):
                        has_fn = True
                        blank_run = 0
                    else:
                        blank_run += 1
                        if blank_run >= 2:
                            has_page_break = True
                    j += 1
                # 强信号：总是跳过间隙继续拼接
                # 弱信号：仅在有页断证据时拼接
                if strength == 2 or has_fn or has_page_break:
                    for k in range(i + 1, j):
                        if _is_footnote_def(lines[k]) or _is_fn_continuation(lines[k]):
                            result.append(lines[k])
                    i = j - 1
                    continue
                break  # 弱信号 + 单空行 = 段落边界
            if next_line.lstrip().startswith("#"):
                break
            if _is_fn_continuation(next_line):
                break
            line = line.rstrip() + next_line.lstrip()
            i += 1
        result.append(line)
        i += 1
    return result


# ── Pass 3: 编辑注释处理 ──

_RE_EDIT_OPEN = re.compile(r"^<!--\s*(NEW|REVISED|DELETED|TODO|NOTE|QUERY)\b.*-->$", re.IGNORECASE)
_RE_EDIT_CLOSE = re.compile(r"^<!--\s*/(NEW|REVISED|DELETED|TODO|NOTE|QUERY)\b.*-->$", re.IGNORECASE)
_RE_BARE_COMMENT = re.compile(r"^<!--.*-->$")
_RE_INLINE_EDIT = re.compile(r"<!--\s*/?(NEW|REVISED|DELETED)\b[^>]*-->", re.IGNORECASE)
_KEEP_TAGS = {"TODO", "NOTE", "QUERY"}


def _pass3_edit_comments(lines: list[str]) -> list[str]:
    """NEW/REVISED 删标记留内容，DELETED 整块删除，TODO/NOTE/QUERY 保留。"""
    result: list[str] = []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        m = _RE_EDIT_OPEN.match(s)
        if m:
            tag = m.group(1).upper()
            if tag == "DELETED":
                # 跳到闭合标记
                i += 1
                while i < len(lines):
                    if _RE_EDIT_CLOSE.match(lines[i].strip()) and "DELETED" in lines[i].upper():
                        break
                    i += 1
                i += 1  # 跳过闭合行
                continue
            elif tag in _KEEP_TAGS:
                result.append(lines[i])
                i += 1
                continue
            else:  # NEW / REVISED: 删开标记，保留内容
                i += 1
                continue
        cm = _RE_EDIT_CLOSE.match(s)
        if cm and cm.group(1).upper() not in _KEEP_TAGS:
            i += 1  # 删闭标记
            continue
        # 普通 HTML 注释（非编辑标记）→ 删除
        if _RE_BARE_COMMENT.match(s) and not any(s.startswith(f"<!-- {t}") for t in _KEEP_TAGS):
            i += 1
            continue
        result.append(lines[i])
        i += 1
    # 剥离行内编辑注释（非独占行的 <!-- REVISED: ... --> 等）
    return [_RE_INLINE_EDIT.sub("", ln) for ln in result]


# ── Pass 4: 脚注重构 ──

# 圈号 ↔ 数字映射
_CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"


def _circled_to_int(c: str) -> int | None:
    idx = _CIRCLED.find(c)
    return idx + 1 if idx >= 0 else None


def _normalize_fn_label(raw: str) -> str:
    """将脚注编号标签统一为纯数字字符串。"""
    raw = raw.strip()
    if raw.isascii() and raw.isdigit():
        return raw
    n = _circled_to_int(raw)
    if n is not None:
        return str(n)
    # 去掉方括号等噪声
    digits = re.sub(r"\D", "", raw)
    return digits if digits else raw


# 脚注定义行：多锚点 + 编号
_RE_SPAN_ANCHOR = re.compile(r'<span\s+id="(page-[\d]+-[\d]+[a-z]?)"\s*>\s*</span>')
_RE_SUP_LABEL = re.compile(r"<sup>(.*?)</sup>")

# 正文中的脚注引用
_RE_REF_LINK = re.compile(r"\[([^\]]+?)\]\(#page-[\d]+-[\d]+[a-z]?\)")
_RE_REF_SUP = re.compile(r"<sup>([^<]*?)</sup>")


def _parse_footnote_line(line: str, footnotes: dict[str, str],
                         anchor_map: dict[str, str]):
    """解析一行脚注定义。同时建立 anchor_id → label 映射。"""
    # 提取所有 anchor ID
    anchors = _RE_SPAN_ANCHOR.findall(line)
    # 剥离 <span> 标签
    cleaned = _RE_SPAN_ANCHOR.sub("", line).strip()
    if not cleaned:
        return

    # 同行多脚注分割
    parts = re.split(r"(?=<sup>)", cleaned)
    for part in parts:
        part = part.strip()
        if not part:
            continue
        label = ""
        content = ""
        m = _RE_SUP_LABEL.match(part)
        if m:
            label = _normalize_fn_label(m.group(1))
            content = part[m.end():].strip()
        else:
            for j, ch in enumerate(part):
                n = _circled_to_int(ch)
                if n is not None:
                    label = str(n)
                    content = part[j + 1:].strip()
                    break
                if ch.isdigit():
                    end = j + 1
                    while end < len(part) and part[end].isdigit():
                        end += 1
                    label = part[j:end]
                    content = part[end:].strip()
                    break
            else:
                continue
        if label:
            footnotes[label] = content
            # 将所有 anchor 映射到这个 label（首个脚注吃掉所有 anchor）
            for a in anchors:
                anchor_map[a] = label
            anchors = []  # 后续脚注无额外 anchor


def _collect_footnote_defs(lines: list[str]) -> tuple[list[str], dict[str, str], dict[str, str]]:
    """返回 (剩余行, {label: content}, {anchor_id: label})。"""
    body_lines: list[str] = []
    footnotes: dict[str, str] = {}
    anchor_map: dict[str, str] = {}

    in_fn_zone = False  # 是否处于脚注定义区域
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if _RE_SPAN_ANCHOR.search(stripped):
            _parse_footnote_line(stripped, footnotes, anchor_map)
            in_fn_zone = True
            i += 1
            continue

        # 跨页续行：裸 <sup>N</sup> 开头但无 <span>
        if stripped.startswith("<sup>") and not _RE_SPAN_ANCHOR.search(stripped):
            m = _RE_SUP_LABEL.match(stripped)
            if m and footnotes:
                last_key = list(footnotes.keys())[-1]
                rest = stripped[m.end():].strip()
                if rest:
                    footnotes[last_key] += " " + rest
                i += 1
                continue

        # 脚注区域内的孤立续行（无 <span>/<sup> 标记的脚注内容碎片）
        # 仅当上一条脚注内容明显未结束且当前行较短时才吸收
        if (in_fn_zone and stripped and not stripped.startswith("#")
                and footnotes and len(stripped) < 150):
            last_key = list(footnotes.keys())[-1]
            last_content = footnotes[last_key].rstrip()
            if last_content and last_content[-1] not in ".。]）)」』\"'":
                footnotes[last_key] += " " + stripped
                i += 1
                continue

        if stripped == "":
            body_lines.append(line)
        else:
            in_fn_zone = False
            body_lines.append(line)
        i += 1

    return body_lines, footnotes, anchor_map


# 链接式引用需要提取 anchor ID
_RE_REF_LINK_FULL = re.compile(r"\[([^\]]*?)\]\(#(page-[\d]+-[\d]+[a-z]?)\)")


def _replace_refs(lines: list[str], fn_map: dict[str, str],
                  anchor_map: dict[str, str]) -> tuple[list[str], list[str]]:
    """替换正文中的脚注引用，按出现顺序重编号。"""
    order: list[str] = []
    seen: set[str] = set()

    def _ref_repl(label_raw: str) -> str:
        label = _normalize_fn_label(label_raw)
        if label not in fn_map:
            return label_raw
        if label not in seen:
            seen.add(label)
            order.append(label)
        new_num = order.index(label) + 1
        return f"[^{new_num}]"

    def _link_repl(m: re.Match) -> str:
        """链接式引用：通过 anchor ID 查找脚注编号。"""
        anchor_id = m.group(2)
        label = anchor_map.get(anchor_id)
        if not label or label not in fn_map:
            return m.group(0)  # 未知 anchor，保留原样
        if label not in seen:
            seen.add(label)
            order.append(label)
        new_num = order.index(label) + 1
        return f"[^{new_num}]"

    result: list[str] = []
    for line in lines:
        # 先替换链接式引用 [text](#page-X-Y) — 通过 anchor ID
        line = _RE_REF_LINK_FULL.sub(_link_repl, line)
        # 再替换行内 <sup>N</sup>（仅在正文行）
        if not _is_footnote_def(line):
            line = _RE_REF_SUP.sub(
                lambda m: _ref_repl(m.group(1)) if _normalize_fn_label(m.group(1)) in fn_map else m.group(0),
                line)
        # 去重相邻重复脚注引用 [^4] [^4] → [^4]
        line = re.sub(r"(\[\^\d+\])\s+\1", r"\1", line)
        result.append(line)
    return result, order


def _pass4_footnotes(lines: list[str]) -> list[str]:
    """收集脚注定义，替换正文引用，文末生成脚注定义块。"""
    body, fn_map, anchor_map = _collect_footnote_defs(lines)
    body, order = _replace_refs(body, fn_map, anchor_map)

    # 生成脚注定义块
    fn_block: list[str] = []
    if order:
        fn_block.append("")
        for i, orig_label in enumerate(order, 1):
            content = fn_map.get(orig_label, "")
            fn_block.append(f"[^{i}]: {content}")
        fn_block.append("")

    return body + fn_block


# ── Pass 5: 标题层级统一 ──

_RE_HEADING = re.compile(r"^(#{1,6})\s+(.*)")
_RE_CN_SECTION = re.compile(r"^[一二三四五六七八九十]+、")
_RE_NUM_SECTION = re.compile(r"^\d+\.\d+")
_KEYWORD_H2 = {"摘要", "引言", "导论", "结语", "结论", "参考文献", "致谢", "附录",
                "Abstract", "Introduction", "Conclusion", "References", "Acknowledgements"}


def _pass5_headings(lines: list[str]) -> list[str]:
    """统一标题层级：总标题#，中文序号##，数字序号###，关键词##。"""
    result: list[str] = []
    for line in lines:
        m = _RE_HEADING.match(line)
        if not m:
            result.append(line)
            continue
        hashes, text = m.group(1), m.group(2)
        text_stripped = text.strip()
        if len(hashes) == 1:  # 总标题保持 #
            result.append(line)
        elif _RE_CN_SECTION.match(text_stripped):
            result.append(f"## {text}")
        elif _RE_NUM_SECTION.match(text_stripped):
            result.append(f"### {text}")
        elif any(text_stripped.startswith(kw) for kw in _KEYWORD_H2):
            result.append(f"## {text}")
        else:
            result.append(line)
    return result


# ── Pass 6: 生成 YAML front matter ──

def _pass6_front_matter(lines: list[str]) -> list[str]:
    """提取标题、摘要、关键词，生成 YAML 头部。"""
    title = ""
    abstract = ""
    keywords = ""
    body_start = 0

    for i, line in enumerate(lines):
        s = line.strip()
        if not s:
            continue
        m = _RE_HEADING.match(s)
        if m and len(m.group(1)) == 1:
            title = m.group(2).strip()
            body_start = i + 1
            for j in range(i + 1, min(i + 20, len(lines))):
                t = lines[j].strip()
                if t.startswith("关键词") or t.lower().startswith("keywords"):
                    keywords = re.sub(r"^(关键词|关键字|keywords)\s*[:：]\s*", "", t, flags=re.IGNORECASE)
                    body_start = max(body_start, j + 1)
                elif not abstract and t and not t.startswith("#") and len(t) > 50:
                    abstract = re.sub(r"^(摘要|abstract)\s*[:：]\s*", "", t, flags=re.IGNORECASE)
                    body_start = max(body_start, j + 1)
            break

    if not title:
        return lines

    yaml = ["---", f"title: \"{title}\""]
    if abstract:
        yaml.append(f"abstract: \"{abstract}\"")
    if keywords:
        yaml.append(f"keywords: \"{keywords}\"")
    yaml.append("---")
    yaml.append("")

    return yaml + lines[body_start:]


def _compress_blanks(lines: list[str]) -> list[str]:
    """压缩连续空行为最多1个。"""
    result: list[str] = []
    prev_blank = False
    for line in lines:
        if line.strip() == "":
            if not prev_blank:
                result.append(line)
            prev_blank = True
        else:
            prev_blank = False
            result.append(line)
    return result


# ── 主入口 ──

def _detect_source(lines: list[str], sample: int = 80) -> str:
    """检测来源：'pdf' (Marker) 或 'doc' (pandoc decompile)。"""
    for line in lines[:sample]:
        if '<span id="page-' in line or _RE_PAGE_ANCHOR.match(line.strip()):
            return "pdf"
    return "doc"


def migrate(input_path: str | Path, output_path: str | Path, *,
            keep_pages: bool = False, source: str | None = None) -> dict:
    """Contexture / pandoc → ScholarMD 迁移。

    Args:
        input_path: 输入 markdown 文件（Marker PDF 提取或 pandoc docx 反编译）
        output_path: 输出的 ScholarMD 文件
        keep_pages: 是否保留页码为 <!-- p:N --> 注释（仅 PDF 来源）
        source: 强制指定来源 'pdf'|'doc'，None 则自动检测

    Returns:
        {"status": "ok", "output": str, "summary": {...}}
    """
    src = Path(input_path)
    dst = Path(output_path)
    text = src.read_text(encoding="utf-8")
    lines = text.splitlines()

    kind = source or _detect_source(lines)

    if kind == "pdf":
        lines = _pass1_strip_pdf_marks(lines, keep_pages=keep_pages)
        lines = _pass3_edit_comments(lines)
        lines = _pass2_join_paragraphs(lines)
        lines = _pass4_footnotes(lines)

    lines = _compress_blanks(lines)
    lines = _pass5_headings(lines)
    lines = _pass6_front_matter(lines)

    dst.write_text("\n".join(lines), encoding="utf-8")

    return {
        "status": "ok",
        "output": str(dst),
        "summary": {"lines": len(lines), "source": src.name, "kind": kind},
    }
