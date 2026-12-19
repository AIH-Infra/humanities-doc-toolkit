# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""翻译流程稳健性：编号对齐、截断/错位拆批、单段失败、鉴权中止、原文改动后重对齐、逐批落盘、质检、润色。"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from hdt.translator.engine import TranslatorEngine
from hdt.translator.prompt_builder import parse_tagged
from hdt.translator.segmenter import classify_lines
from hdt.translator.state import TranslatorState

from .fake_llm import FakeLLM

_TAG = re.compile(r"\[\[S(\d+)\]\]")

DOC = """# 第一章 导论

康德在1784年发表了这篇文章，
讨论启蒙的含义。[^1]

> 要有勇气运用你自己的理智。

赫尔德对此有不同看法。

[^1]: 见《柏林月刊》1784年第12期。
"""


def _segments_in(prompt: str):
    """从提示中取出待译段落：{编号: 原文}。说明文字里的示例编号在"原文："/"脚注："之前，跳过。"""
    cut = max(prompt.rfind("\n原文：\n"), prompt.rfind("\n脚注：\n"), prompt.rfind("\n待润色段落：\n"))
    body = prompt[cut:]
    parts = _TAG.split(body)
    return {int(parts[i]): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}


def fake_translate(src: str) -> str:
    """假译文：保留标题标记、脚注引用与数字，其余换成英文占位。"""
    head = re.match(r"^(#{1,6}\s|\[\^[^\]]+\]:\s*|>\s*)", src)
    keep = re.findall(r"\[\^[^\]]+\](?!:)|\d{3,}", src[head.end() if head else 0:])
    return (head.group(1) if head else "") + "English rendering " + " ".join(keep)


def reply_for(prompt: str, ids=None, order=None) -> str:
    segs = _segments_in(prompt)
    keys = list(segs) if ids is None else [k for k in segs if k in ids]
    if order == "reverse":
        keys = keys[::-1]
    return "\n".join(f"[[S{k}]]\n{fake_translate(segs[k])}" for k in keys)


def prompt_of(req) -> str:
    return req["messages"][-1]["content"]


def make_engine(tmp_path: Path, llm: FakeLLM, *, threshold: int = 2048, glossary: str = None) -> TranslatorEngine:
    g = {"ai_services": {"active_service": "fake", "services": {"fake": llm.service_cfg()}}}
    t = {"translator": {"threshold": threshold, "source_lang": "zh", "target_lang": "en",
                        "glossary": glossary, "batch_attempts": 2}}
    (tmp_path / "global.yaml").write_text(yaml.safe_dump(g, allow_unicode=True), encoding="utf-8")
    (tmp_path / "translator.yaml").write_text(yaml.safe_dump(t, allow_unicode=True), encoding="utf-8")
    return TranslatorEngine(str(tmp_path / "global.yaml"), str(tmp_path / "translator.yaml"))


def write_doc(tmp_path: Path, text: str = DOC) -> Path:
    p = tmp_path / "paper.md"
    p.write_text(text, encoding="utf-8")
    return p


def load_state(doc: Path) -> TranslatorState:
    st = TranslatorState(doc.parent / f".{doc.name}.translator-state.yaml")
    st.load()
    return st


# ── 解析与分段 ──

def test_parse_tagged_handles_preamble_order_and_problems():
    parsed, problems = parse_tagged("好的，以下是译文：\n[[S2]]\nB\n[[ S1 ]]\nA\n", [1, 2])
    assert parsed == {1: "A", 2: "B"} and problems == []
    parsed, problems = parse_tagged("[[S1]]\nA\n[[S1]]\nA2\n[[S3]]\nC", [1, 2])
    assert any("重复" in p for p in problems)
    assert any("缺少" in p and "S2" in p for p in problems)
    assert any("多出" in p and "S3" in p for p in problems)
    _, problems = parse_tagged("没有编号的回复", [1])
    assert problems


def test_hard_wrapped_paragraph_is_one_unit():
    units = [c for c in classify_lines(DOC) if c.kind == "body"]
    assert units[0].text == "康德在1784年发表了这篇文章，讨论启蒙的含义。[^1]"
    eng = classify_lines("The argu-\nment holds\nhere.")
    assert eng[0].text == "The argument holds here."


# ── 翻译主流程 ──

def test_translate_end_to_end_and_export(tmp_path):
    with FakeLLM(lambda req, i: "好的，译文如下：\n" + reply_for(prompt_of(req), order="reverse")) as llm:
        engine = make_engine(tmp_path, llm)
        doc = write_doc(tmp_path)
        assert engine.run(action="init", input_path=str(doc))["status"] == "ok"
        res = engine.run(action="translate", input_path=str(doc))
        assert res["status"] == "ok", res
        assert res["summary"]["translated"] == 5 and res["summary"]["review"] == 0
        assert len(llm.requests) == 2  # 正文一批 + 脚注一批

    st = load_state(doc)
    assert set(st.summary()) == {"translated"}
    bq = [sid for sid, s in st.data["segments"].items() if s["type"] == "blockquote"][0]
    assert st.data["translations"][bq].endswith("[⚠️原著引文待核]")

    out = engine.run(action="export", input_path=str(doc), format="source-only")
    assert out["status"] == "ok"
    final = Path(out["summary"]["output"]).read_text(encoding="utf-8")
    assert "康德" not in final and "English rendering" in final and "# English" in final

    par = engine.run(action="export", input_path=str(doc), format="parallel",
                     output_path=str(tmp_path / "par.md"))
    text = (tmp_path / "par.md").read_text(encoding="utf-8")
    src_half, tgt_half = text.split("\n---\n", 1)
    assert "康德在1784年" in src_half and "English" not in src_half
    assert "English rendering" in tgt_half and "康德" not in tgt_half
    assert par["status"] == "ok"


def test_missing_tag_triggers_retry_then_split(tmp_path):
    def handler(req, i):
        segs = _segments_in(prompt_of(req))
        if len(segs) > 1:  # 多段时总是漏最后一段
            return reply_for(prompt_of(req), ids=list(segs)[:-1])
        return reply_for(prompt_of(req))

    with FakeLLM(handler) as llm:
        engine = make_engine(tmp_path, llm)
        doc = write_doc(tmp_path)
        engine.run(action="init", input_path=str(doc))
        res = engine.run(action="translate", input_path=str(doc))
    assert res["status"] == "ok", res
    assert res["summary"]["translated"] == 5
    assert res["summary"]["splits"] >= 1


def test_truncated_output_is_split_not_accepted(tmp_path):
    def handler(req, i):
        segs = _segments_in(prompt_of(req))
        if len(segs) > 1:
            return ("length", reply_for(prompt_of(req)))  # 完整编号也不能采用：被截断了
        return reply_for(prompt_of(req))

    with FakeLLM(handler) as llm:
        engine = make_engine(tmp_path, llm)
        doc = write_doc(tmp_path)
        engine.run(action="init", input_path=str(doc))
        res = engine.run(action="translate", input_path=str(doc))
        sizes = [len(_segments_in(prompt_of(r))) for r in llm.requests]
    assert res["status"] == "ok" and res["summary"]["translated"] == 5
    assert sizes[0] == 4 and sizes[1] == 4  # 截断后原样重试一次，再拆
    assert res["summary"]["splits"] >= 1


def test_single_bad_segment_fails_alone_and_is_retried_next_run(tmp_path):
    def bad(req, i):
        segs = _segments_in(prompt_of(req))
        ids = [k for k, v in segs.items() if "赫尔德" not in v]
        return reply_for(prompt_of(req), ids=ids)

    with FakeLLM(bad) as llm:
        engine = make_engine(tmp_path, llm)
        doc = write_doc(tmp_path)
        engine.run(action="init", input_path=str(doc))
        res = engine.run(action="translate", input_path=str(doc))
    assert res["status"] == "partial"
    assert res["summary"]["failed"] == 1 and res["summary"]["translated"] == 4
    st = load_state(doc)
    assert st.summary().get("failed") == 1

    with FakeLLM(lambda req, i: reply_for(prompt_of(req))) as llm2:
        engine = make_engine(tmp_path, llm2)
        res2 = engine.run(action="translate", input_path=str(doc))
        assert len(llm2.requests) == 1  # 只重试失败的那一段
    assert res2["status"] == "ok" and res2["summary"]["translated"] == 1
    assert set(load_state(doc).summary()) == {"translated"}


def test_auth_failure_stops_run_and_keeps_finished_batches(tmp_path):
    def handler(req, i):
        if i == 0:
            return reply_for(prompt_of(req))
        return (401, '{"error":"invalid key"}')

    with FakeLLM(handler) as llm:
        engine = make_engine(tmp_path, llm, threshold=12)  # 很小的阈值：每段一批
        doc = write_doc(tmp_path)
        engine.run(action="init", input_path=str(doc))
        res = engine.run(action="translate", input_path=str(doc))
        calls = len(llm.requests)
    assert res["status"] == "error" and res["errors"][0].get("fatal")
    assert calls == 2  # 第一批成功，第二批 401 后整次停止
    st = load_state(doc)  # 从磁盘重新读：第一批已逐批落盘
    assert st.summary().get("translated") == 1
    assert "failed" not in st.summary()  # 鉴权问题不把段落记成失败


# ── 原文改动后的重对齐 ──

def test_source_edit_resyncs_without_misalignment(tmp_path):
    with FakeLLM(lambda req, i: reply_for(prompt_of(req))) as llm:
        engine = make_engine(tmp_path, llm)
        doc = write_doc(tmp_path)
        engine.run(action="init", input_path=str(doc))
        engine.run(action="translate", input_path=str(doc))
    before = load_state(doc)
    herder_trans = next(before.data["translations"][sid] for sid, s in before.data["segments"].items()
                        if s["type"] == "blockquote")

    edited = DOC.replace("# 第一章 导论\n", "# 第一章 导论\n\n新插入的一段话。\n").replace(
        "赫尔德对此有不同看法。", "赫尔德对此有完全不同的看法。")
    doc.write_text(edited, encoding="utf-8")

    with FakeLLM(lambda req, i: reply_for(prompt_of(req))) as llm2:
        engine = make_engine(tmp_path, llm2)
        status = engine.run(action="status", input_path=str(doc))
        assert status["summary"]["source_changed"] == {"kept": 4, "added": 2, "dropped": 1}
        res = engine.run(action="translate", input_path=str(doc))
        sent = [t for r in llm2.requests for t in _segments_in(prompt_of(r)).values()]
    assert sorted(sent) == sorted(["新插入的一段话。", "赫尔德对此有完全不同的看法。"])
    assert res["summary"]["translated"] == 2
    after = load_state(doc)
    bq = next(sid for sid, s in after.data["segments"].items() if s["type"] == "blockquote")
    assert after.data["translations"][bq] == herder_trans  # 未改动的段落译文跟着走
    assert len(after.data["orphans"]) == 1


def test_init_refuses_to_discard_translations(tmp_path):
    with FakeLLM(lambda req, i: reply_for(prompt_of(req))) as llm:
        engine = make_engine(tmp_path, llm)
        doc = write_doc(tmp_path)
        engine.run(action="init", input_path=str(doc))
        engine.run(action="translate", input_path=str(doc))
        assert engine.run(action="init", input_path=str(doc))["status"] == "error"
        assert engine.run(action="init", input_path=str(doc), force=True)["status"] == "ok"
    assert set(load_state(doc).summary()) == {"pending"}


def test_legacy_line_level_state_keeps_translations(tmp_path):
    doc = write_doc(tmp_path, "第一行正文\n第二行正文\n")
    from hdt.translator.state import _hash
    legacy = tmp_path / ".translator-state.yaml"
    legacy.write_text(yaml.safe_dump({
        "source": str(doc.resolve()), "source_lang": "zh", "target_lang": "en", "threshold": 800,
        "segments": {1: {"status": "translated", "batch": 1, "type": "body", "source_hash": _hash("第一行正文"), "line": 0},
                     2: {"status": "translated", "batch": 1, "type": "body", "source_hash": _hash("第二行正文"), "line": 1}},
        "translations": {1: "Line one", 2: "Line two"},
    }, allow_unicode=True), encoding="utf-8")
    with FakeLLM(lambda req, i: "") as llm:
        engine = make_engine(tmp_path, llm)
        status = engine.run(action="status", input_path=str(doc))
    assert status["summary"]["state"] == str(legacy)
    assert status["summary"]["translated"] == 2 and "source_changed" not in status["summary"]


# ── 质检与润色 ──

def test_glossary_violation_marks_review(tmp_path):
    gl = tmp_path / "glossary.yaml"
    gl.write_text(yaml.safe_dump({"terms": {"启蒙": "Enlightenment"}}, allow_unicode=True), encoding="utf-8")
    with FakeLLM(lambda req, i: reply_for(prompt_of(req))) as llm:
        engine = make_engine(tmp_path, llm, glossary=str(gl))
        doc = write_doc(tmp_path)
        engine.run(action="init", input_path=str(doc))
        res = engine.run(action="translate", input_path=str(doc))
        prompts = [prompt_of(r) for r in llm.requests]
    assert res["summary"]["review"] == 1
    assert "启蒙 → Enlightenment" in prompts[0] and "启蒙 → Enlightenment" not in prompts[1]  # 只带相关术语
    st = load_state(doc)
    assert st.summary()["review"] == 1
    status = engine.run(action="status", input_path=str(doc))
    assert status["summary"]["qa"] == {"glossary": 1}


def test_polish_keeps_drafts_and_rejects_worse_output(tmp_path):
    with FakeLLM(lambda req, i: reply_for(prompt_of(req))) as llm:
        engine = make_engine(tmp_path, llm)
        doc = write_doc(tmp_path)
        engine.run(action="init", input_path=str(doc))
        engine.run(action="translate", input_path=str(doc))

    def polish(req, i):
        p = prompt_of(req)
        cut = p.rfind("\n待润色段落：\n")
        parts = _TAG.split(p[cut:])
        out = []
        for j in range(1, len(parts) - 1, 2):
            first = parts[j + 1].split("初译：", 1)[1].strip()
            # 带脚注引用的段落故意丢掉引用：质检变差，不应采用
            out.append(f"[[S{parts[j]}]]\n" + (re.sub(r"\[\^\d+\]", "", first) + " polished"))
        return "\n".join(out)

    with FakeLLM(polish) as llm2:
        engine = make_engine(tmp_path, llm2)
        res = engine.run(action="polish", input_path=str(doc))
    assert res["status"] == "ok", res
    assert res["summary"]["kept_original"] == 2 and res["summary"]["polished"] == 3  # 正文引用段 + 脚注定义
    st = load_state(doc)
    assert st.summary() == {"polished": 3, "translated": 2}
    sid = next(s for s, seg in st.data["segments"].items() if seg["status"] == "polished")
    assert st.data["translations"][sid].endswith("polished")
    assert st.data["drafts"][sid][0]["stage"] == "translate"
    assert "polished" not in st.data["drafts"][sid][0]["text"]
    kept = next(s for s, seg in st.data["segments"].items() if seg["status"] == "translated" and seg["type"] == "body")
    assert "[^1]" in st.data["translations"][kept] and "润色稿未采用" in st.data["errors"][kept]


# ── 实跑 gpt-6-luna 时发现的问题（2026-12-05）──

def test_first_wrapped_line_after_front_matter_and_heading_is_body():
    """front matter 之后先有标题，第一段的首行（硬换行截断）不能被当成作者行而漏译。"""
    text = "---\ntitle: t\n---\n\n# 一、问题\n\n1784年12月，康德发表文章，\n将启蒙界定为脱离不成熟状态。\n"
    kinds = [(c.kind, c.text) for c in classify_lines(text) if c.kind not in ("meta", "blank")]
    assert kinds == [("heading", "# 一、问题"),
                     ("body", "1784年12月，康德发表文章，将启蒙界定为脱离不成熟状态。")]
    # 真正的作者行（紧跟 front matter、后面空行）仍识别
    text2 = "---\ntitle: t\n---\n张三\n\n正文第一段。\n"
    assert [c.kind for c in classify_lines(text2) if c.kind not in ("meta", "blank")] == ["author_line", "body"]


def test_foreign_bibliographic_footnote_is_not_untranslated():
    from hdt.translator.qa import check_segment
    src = '[^1]: Immanuel Kant, „Was ist Aufklärung?", *Berlinische Monatsschrift* 4 (1784): 481–494.'
    assert check_segment(src, src, source_lang="zh", target_lang="en", kind="footnote_def") == []
    # 含中文的原文照抄仍报漏译
    zh = "[^3]: 康德的书评载于《耶拿文学汇报》1785年第4期与第271期。"
    assert any(i.startswith("untranslated") for i in check_segment(zh, zh, source_lang="zh", target_lang="en"))


def test_qa_action_requalifies_without_model_calls(tmp_path):
    with FakeLLM(lambda req, i: reply_for(prompt_of(req))) as llm:
        engine = make_engine(tmp_path, llm)
        doc = write_doc(tmp_path)
        engine.run(action="init", input_path=str(doc))
        engine.run(action="translate", input_path=str(doc))
        assert set(load_state(doc).summary()) == {"translated"}
        gl = tmp_path / "g.yaml"  # 事后加的术语表：原译文没用规定译名
        gl.write_text(yaml.safe_dump({"terms": {"启蒙": "Enlightenment"}}, allow_unicode=True), encoding="utf-8")
        n = len(llm.requests)
        res = engine.run(action="qa", input_path=str(doc), glossary=str(gl))
        assert len(llm.requests) == n
    assert res["summary"]["status_changed"] == 1 and res["summary"]["qa"] == {"glossary": 1}
    assert load_state(doc).summary() == {"translated": 4, "review": 1}


def test_contexture_page_markers_rules_and_images_pass_through():
    text = "{114}\n\n---\n\npromote. Baumgarten had raised\nthe standing of aesthetics.\n\n![](_page_3_Picture_3.jpeg)\n\n{115}\n"
    units = [(c.kind, c.text) for c in classify_lines(text) if c.kind != "blank"]
    assert units == [("markup", "{114}"), ("markup", "---"),
                     ("body", "promote. Baumgarten had raised the standing of aesthetics."),
                     ("markup", "![](_page_3_Picture_3.jpeg)"), ("markup", "{115}")]
