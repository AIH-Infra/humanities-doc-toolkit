# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""HTML visualization report with diff highlighting."""
from __future__ import annotations

import html
from pathlib import Path
from typing import Any, Dict


def generate_html_report(
    eval_result: Dict[str, Any],
    output_dir: str = "./eval_reports",
) -> str:
    """Generate HTML evaluation report. Returns output path."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "eval_report.html"

    sections = [
        _section_dashboard(eval_result),
        _section_ocr(eval_result.get("ocr")),
        _section_structure(eval_result.get("structure")),
        _section_semantic(eval_result.get("semantic")),
        _section_compare(eval_result.get("compare")),
    ]

    body = "\n".join(s for s in sections if s)
    page = _wrap_page(eval_result.get("mode", "evaluation"), body)
    path.write_text(page, encoding="utf-8")
    return str(path)


# ── Page wrapper ──

def _wrap_page(title: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>HDT Evaluator — {_esc(title)}</title>
<style>{_CSS}</style>
</head>
<body>
<h1>HDT Evaluator 评估报告</h1>
{body}
</body>
</html>"""


_CSS = """
body{font-family:system-ui,-apple-system,sans-serif;max-width:1100px;margin:2em auto;padding:0 1em;color:#222;line-height:1.6}
h1{border-bottom:3px solid #2563eb;padding-bottom:.3em}
h2{color:#2563eb;margin-top:2em}
h3{color:#475569}
.card{background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:1em 1.5em;margin:1em 0}
.score{font-size:2em;font-weight:700}
.grade-A{color:#16a34a}.grade-B{color:#65a30d}.grade-C{color:#ca8a04}.grade-D{color:#ea580c}.grade-F{color:#dc2626}
table{border-collapse:collapse;width:100%;margin:1em 0}
th,td{border:1px solid #cbd5e1;padding:.4em .8em;text-align:left}
th{background:#f1f5f9}
.diff-add{background:#dcfce7}.diff-del{background:#fee2e2}.diff-chg{background:#fef9c3}
.issue{color:#b91c1c;margin:.2em 0}
.bar{height:8px;border-radius:4px;background:#e2e8f0;overflow:hidden;display:inline-block;width:120px;vertical-align:middle}
.bar-fill{height:100%;border-radius:4px;background:#2563eb}
"""


# ── Helpers ──

def _esc(s: str) -> str:
    return html.escape(str(s)) if s else ""


def _score_bar(score: float) -> str:
    pct = max(0, min(100, score * 100))
    return f'<span class="bar"><span class="bar-fill" style="width:{pct:.0f}%"></span></span> {pct:.1f}%'


def _grade_class(grade: str) -> str:
    return f"grade-{grade}" if grade else ""


# ── Dashboard section ──

def _section_dashboard(result: Dict[str, Any]) -> str:
    grade = result.get("grade", "?")
    score = result.get("overall_score", 0)
    mode = result.get("mode", "unknown")
    rows = [f"<tr><td>模式</td><td>{_esc(mode)}</td></tr>"]
    if result.get("ocr"):
        rows.append(f'<tr><td>OCR 评分</td><td>{_score_bar(result["ocr"].get("score", 0))}</td></tr>')
    if result.get("structure"):
        rows.append(f'<tr><td>结构评分</td><td>{_score_bar(result["structure"].get("score", 0))}</td></tr>')
    return f"""
<div class="card">
<span class="score {_grade_class(grade)}">{grade}</span>
<span class="score" style="margin-left:.5em">{score*100:.1f}%</span>
<table>{''.join(rows)}</table>
</div>"""


# ── OCR section ──

def _section_ocr(ocr: Dict[str, Any] | None) -> str:
    if not ocr:
        return ""
    agg = ocr.get("aggregate", {})
    pages = ocr.get("pages", [])
    confusion = ocr.get("confusion_matrix", [])

    rows = "".join(
        f"<tr><td>{_esc(str(p.get('page_label','')))}</td>"
        f"<td>{p.get('cer',0)*100:.2f}%</td>"
        f"<td>{p.get('wer',0)*100:.2f}%</td>"
        f"<td>{p.get('status','')}</td></tr>"
        for p in pages[:50]
    )
    conf_rows = "".join(
        f"<tr><td>{_esc(c['gt_char'])}</td><td>{_esc(c['ocr_char'])}</td><td>{c['count']}</td></tr>"
        for c in confusion[:15]
    )

    return f"""
<h2>OCR 评估</h2>
<div class="card">
<p>CER: {agg.get('cer',0)*100:.3f}% | WER: {agg.get('wer',0)*100:.3f}%
| 评估页数: {agg.get('pages_evaluated',0)} | 跳过: {agg.get('pages_skipped',0)}</p>
</div>
<h3>逐页结果</h3>
<table><tr><th>页码</th><th>CER</th><th>WER</th><th>状态</th></tr>{rows}</table>
<h3>高频混淆字符</h3>
<table><tr><th>底本字符</th><th>OCR字符</th><th>次数</th></tr>{conf_rows}</table>"""


# ── Structure section ──

def _section_structure(struct: Dict[str, Any] | None) -> str:
    if not struct:
        return ""
    issues = struct.get("all_issues", [])
    issue_html = "".join(f'<p class="issue">• {_esc(i.get("type",""))}: {_esc(i.get("detail",""))}</p>' for i in issues)
    sub_scores = ""
    for key in ("anchors", "headings", "annotations", "format"):
        sub = struct.get(key)
        if sub:
            sub_scores += f"<tr><td>{key}</td><td>{_score_bar(sub.get('score', 0))}</td></tr>"

    return f"""
<h2>结构评估</h2>
<div class="card">
<table><tr><th>检查项</th><th>评分</th></tr>{sub_scores}</table>
</div>
<h3>问题列表 ({len(issues)})</h3>
{issue_html if issue_html else '<p>无问题</p>'}"""


# ── Semantic section ──

def _section_semantic(semantic: Any) -> str:
    if not semantic:
        return ""
    checks = semantic if isinstance(semantic, list) else []
    if not checks:
        return ""
    rows = "".join(
        f"<tr><td>{i+1}</td><td>{c.get('score',0)*100:.0f}%</td><td>{_esc(c.get('summary','')[:200])}</td></tr>"
        for i, c in enumerate(checks)
    )
    return f"""
<h2>语义抽检</h2>
<table><tr><th>#</th><th>评分</th><th>摘要</th></tr>{rows}</table>"""


# ── Compare section ──

def _section_compare(compare: Any) -> str:
    if not compare:
        return ""
    samples = compare if isinstance(compare, list) else []
    if not samples:
        return ""
    rows = ""
    for i, s in enumerate(samples):
        name = s.get("name", f"输出{i+1}")
        rows += f"<tr><td>{_esc(name)}</td><td>{_score_bar(s.get('ocr',{}).get('score',0))}</td>"
        rows += f"<td>{_score_bar(s.get('structure',{}).get('score',0))}</td></tr>"
    return f"""
<h2>多份输出对比</h2>
<table><tr><th>输出</th><th>OCR评分</th><th>结构评分</th></tr>{rows}</table>"""
