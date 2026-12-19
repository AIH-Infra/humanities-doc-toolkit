# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""整书实跑（Waldow & DeSouza 2017，281 页）暴露的问题的回归测试。"""
from __future__ import annotations


from hdt.translator.qa import check_segment
from hdt.translator.segmenter import classify_lines

from .fake_llm import FakeLLM
from .test_translator_robustness import _segments_in, fake_translate, load_state, make_engine, prompt_of, reply_for

PAGE_SPLIT = (
    "Herder writes: \"every sensation reminds it [i.e., the\n\n{115}\n\n---\n\n"
    "child] of itself.\" This is the next clause.\n\nA new paragraph starts here.\n"
)


def test_page_split_paragraph_is_joined():
    units = [(c.kind, c.text) for c in classify_lines(PAGE_SPLIT) if c.kind != "blank"]
    assert units[0] == ("body", "Herder writes: \"every sensation reminds it [i.e., the child] of itself.\" This is the next clause.")
    assert units[1] == ("body", "A new paragraph starts here.")
    # 上一段以句号结束、或下一页以大写开头：不拼
    ended = "First sentence ends.\n\n{1}\n\n---\n\nlower start but previous ended.\n"
    assert [c.kind for c in classify_lines(ended) if c.kind == "body"] == ["body", "body"]
    # 没有分页标记、只隔空行：不拼
    plain = "no punctuation here\n\nlowercase next paragraph\n"
    assert [c.kind for c in classify_lines(plain) if c.kind == "body"] == ["body", "body"]


def test_export_keeps_page_marker_after_joined_paragraph(tmp_path):
    with FakeLLM(lambda req, i: reply_for(prompt_of(req))) as llm:
        engine = make_engine(tmp_path, llm)
        engine.config["translator"]["source_lang"] = "en"
        doc = tmp_path / "book.md"
        doc.write_text(PAGE_SPLIT, encoding="utf-8")
        engine.run(action="init", input_path=str(doc), source_lang="en", target_lang="zh")
        engine.run(action="translate", input_path=str(doc))
        out = engine.run(action="export", input_path=str(doc), output_path=str(tmp_path / "o.md"))
    assert out["status"] == "ok"
    text = (tmp_path / "o.md").read_text(encoding="utf-8")
    assert "{115}" in text and "Herder writes" not in text
    assert text.index("English rendering") < text.index("{115}")


def test_qa_numbers_do_not_merge_across_comma_space():
    src = 'he declared (FHA 1, 134; Forster 2002, 29). In 1,500 copies.'
    tgt = "他宣称（FHA 1, 134；Forster 2002, 29）。共1500册。"
    assert check_segment(src, tgt, source_lang="en", target_lang="zh") == []
    assert check_segment(src, "他宣称（FHA 1；Forster 2002）。", source_lang="en", target_lang="zh") \
        == ["numbers: 134,1500"]


def test_qa_bibliography_and_citations_are_not_untranslated():
    for ref in ("DeSouza, Nigel 2012: \"Leibniz in the Eighteenth Century: Herder's Critical Reflections.\" In: Leibniz.",
                "- Adler, Hans, 1990. Die Prägnanz des Dunklen: Gnoseologie, Ästhetik, Geschichtsphilosophie bei Herder.",
                "Forster, Michael, ed. 2002: Johann Gottfried Herder: Philosophical Writings. Cambridge.",
                "ISBN 978–0–19–877965–0", "FHA 1, 114."):
        assert check_segment(ref, ref, source_lang="en", target_lang="zh") == [], ref
    prose = "Herder insists that the greatest commentator is one who explains his subject in terms of all its own conditions."
    assert any(i.startswith("untranslated") for i in check_segment(prose, prose, source_lang="en", target_lang="zh"))


def test_skewed_batch_is_retried_and_split(tmp_path):
    long_a = "Alpha sentence about Herder and the soul. " * 12
    long_b = "Beta sentence about Kant and critique here. " * 12
    doc_text = long_a + "\n\n" + long_b + "\n"

    def handler(req, i):
        segs = _segments_in(prompt_of(req))
        if len(segs) > 1:  # 内容挪位：S1 几乎为空，S2 吞了两段
            return "[[S1]]\n短\n[[S2]]\n" + fake_translate(segs[1]) * 3 + fake_translate(segs[2]) * 3
        return reply_for(prompt_of(req))

    with FakeLLM(handler) as llm:
        engine = make_engine(tmp_path, llm)
        doc = tmp_path / "skew.md"
        doc.write_text(doc_text, encoding="utf-8")
        engine.run(action="init", input_path=str(doc), source_lang="en", target_lang="zh")
        res = engine.run(action="translate", input_path=str(doc))
        sizes = [len(_segments_in(prompt_of(r))) for r in llm.requests]
    assert res["status"] == "ok" and res["summary"]["splits"] == 1
    assert sizes == [2, 2, 1, 1]
    assert set(load_state(doc).summary()) <= {"translated", "review"}


def test_qa_decades_short_names_and_padded_tables():
    assert check_segment("Since the mid-1760s Herder argued that reason is historical in kind, as Wundt in the 1940s saw.",
                         "自18世纪60年代中期起，赫尔德主张理性本质上是历史的，正如温特在20世纪40年代所见。",
                         source_lang="en", target_lang="zh") == []
    for short in ("[Marion Heinz](#page-7-0)", "<sup>24</sup> Cf. Heinz 1994, 102."):
        assert check_segment(short, short, source_lang="en", target_lang="zh") == []
    table = "| imagination 66, 89 |" + " " * 400 + "|\n| instinct 6, 35 |" + " " * 400 + "|"
    assert check_segment(table, "| 想象 66, 89 | |\n| 本能 6, 35 | |", source_lang="en", target_lang="zh") == []


def test_document_lock_blocks_concurrent_writer_and_expires(tmp_path):
    import os
    import time
    from hdt.translator.doclock import DocLock, LockBusy

    with FakeLLM(lambda req, i: reply_for(prompt_of(req))) as llm:
        engine = make_engine(tmp_path, llm)
        doc = tmp_path / "paper.md"
        doc.write_text("第一段。\n", encoding="utf-8")
        engine.run(action="init", input_path=str(doc))
        state_path = tmp_path / ".paper.md.translator-state.yaml"
        held = DocLock(state_path).acquire()  # 模拟另一个进程正在翻译
        res = engine.run(action="translate", input_path=str(doc))
        assert res["status"] == "error" and res["errors"][0]["locked"] and not llm.requests
        old = time.time() - 4000  # 心跳过期：视为崩溃遗留，可以接管
        os.utime(held.path, (old, old))
        assert engine.run(action="translate", input_path=str(doc))["status"] == "ok"
        assert not held.path.exists()  # 用完释放
    try:
        DocLock(state_path, stale_seconds=1).acquire().release()
    except LockBusy:
        raise AssertionError("释放后应能再次取得")


def test_polish_retries_untagged_reply_then_succeeds(tmp_path):
    """实测发现：润色偶尔整批不带编号标记，原先整批失败；现在先重试。"""
    import re as _re
    with FakeLLM(lambda req, i: reply_for(prompt_of(req))) as llm:
        engine = make_engine(tmp_path, llm)
        doc = tmp_path / "paper.md"
        doc.write_text("# 标题\n\n第一段正文。\n\n第二段正文。\n", encoding="utf-8")
        engine.run(action="init", input_path=str(doc))
        engine.run(action="translate", input_path=str(doc))

    def polish(req, i):
        if i == 0:
            return "Here is the polished text without any tags."
        p = prompt_of(req)
        parts = _re.split(r"\[\[S(\d+)\]\]", p[p.rfind("\n待润色段落：\n"):])
        return "\n".join(f"[[S{parts[j]}]]\n" + parts[j + 1].split("初译：", 1)[1].strip() + " polished"
                         for j in range(1, len(parts) - 1, 2))

    with FakeLLM(polish) as llm2:
        engine = make_engine(tmp_path, llm2)
        res = engine.run(action="polish", input_path=str(doc))
        calls = len(llm2.requests)
    assert res["status"] == "ok" and res["summary"]["polished"] == 3 and calls == 2
