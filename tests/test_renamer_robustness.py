# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""Renamer 稳健性回归测试：字段规范化、文件名清洗、失败不动原文件、熔断、journal 与撤销。

不调用真实 AI：用 monkeypatch 替换 _call_ai_once。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    import fitz

from hdt.renamer import engine as eng
from hdt.renamer.engine import (
    DocumentRenamerEnhanced,
    _normalize_year,
    sanitize_filename_part,
    undo_from_journal,
)

SRC_DIR = Path(__file__).resolve().parents[1] / "src"


# ---------- 纯函数 ----------

@pytest.mark.parametrize("raw,expected", [
    ("1784", "1784"),
    ("1877-1885", "1877"),
    ("Riga 1785", "1785"),
    ("2021", "2021"),
    ("未知", ""),
    ("unknown", ""),
    ("", ""),
    ("12345", ""),
    ("1250", ""),
    ("2999", ""),
])
def test_normalize_year_keeps_pre_1900(raw, expected):
    assert _normalize_year(raw) == expected


def _bare_renamer(case_style="title"):
    r = DocumentRenamerEnhanced.__new__(DocumentRenamerEnhanced)
    r.config = {"file_naming": {"filename_rules": {"case_style": case_style}}}
    return r


@pytest.mark.parametrize("title", ["The Unknown Kant", "Nonexistence and Being", "None but the Brave"])
def test_titles_containing_unknown_words_survive(title):
    r = _bare_renamer()
    out = r._normalize_ai_result({"title": title, "author": "X", "year": "2001", "type": "book"})
    assert out["title"] == title
    assert out["is_problem_doc"] is False


def test_unknown_placeholder_title_becomes_problem_doc():
    r = _bare_renamer()
    out = r._normalize_ai_result({"title": "未知", "author": "unknown", "year": "不详"})
    assert out["title"] == "" and out["author"] == "" and out["year"] == ""
    assert out["is_problem_doc"] is True


def test_title_case_preserves_existing_capitalisation():
    r = _bare_renamer("title")
    assert r.apply_case_rule("McDowell on DNA and the iPhone") == "McDowell On DNA And The iPhone"


def test_sanitize_removes_windows_illegal_chars():
    out = sanitize_filename_part('Kant_"Was ist Aufklärung?"_1784: a <b> c|d*e/f\\g')
    for ch in '<>:"/\\|?*':
        assert ch not in out
    assert "Was ist Aufklärung" in out


def test_sanitize_config_cannot_reintroduce_illegal_chars():
    out = sanitize_filename_part('a"b?c', {'"': '"', "?": "?"})
    assert '"' not in out and "?" not in out


def test_sanitize_reserved_names_trailing_dots_and_bytes():
    assert sanitize_filename_part("CON") == "_CON"
    assert not sanitize_filename_part("Ende. ").endswith((".", " "))
    long_cjk = "启蒙" * 300
    assert len(sanitize_filename_part(long_cjk, max_length=10_000).encode("utf-8")) <= 240


# ---------- 端到端（假 AI） ----------

def _make_pdf(path: Path, text: str):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(str(path))
    doc.close()


@pytest.fixture
def renamer(tmp_path, monkeypatch):
    g = tmp_path / "global.yaml"
    t = tmp_path / "renamer.yaml"
    g.write_text(yaml.safe_dump({"ai_services": {"active_service": "fake", "services": {
        "fake": {"enabled": True, "base_url": "http://127.0.0.1:9/none", "model": "m",
                 "api_keys": [{"name": "k1", "key": "sk-test", "enabled": True}]}}}}), encoding="utf-8")
    t.write_text(yaml.safe_dump({
        "processing": {"extraction": {"start_page": 1, "end_page": 2},
                       "performance": {"max_workers": 4, "ai_attempts": 1, "max_consecutive_ai_failures": 3}},
        "file_naming": {"naming_patterns": {"book": "{author}_({title})_{year}"},
                        "filename_rules": {"case_style": "keep"}},
        "directories": {"paths": {}},
    }), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    r = DocumentRenamerEnhanced(str(g), str(t))
    r.api_managers["fake"] = eng.APIKeyManager(r.config["ai_services"]["services"]["fake"])
    return r


def _fake_ai(mapping):
    def fake(self, text, service_name, hint=""):
        for marker, result in mapping.items():
            if marker in text:
                return None if result is None else self._normalize_ai_result(dict(result))
        return None
    return fake


def test_ai_failure_leaves_original_untouched(renamer, tmp_path, monkeypatch):
    inp = tmp_path / "in"
    inp.mkdir()
    f = inp / "orig.pdf"
    _make_pdf(f, "MARKER-FAIL some text here for extraction")
    monkeypatch.setattr(DocumentRenamerEnhanced, "_call_ai_once", _fake_ai({"MARKER-FAIL": None}))
    out = tmp_path / "out"
    renamer.process_files(str(inp), "fake", 1, 2, str(out), "category")
    assert f.exists(), "AI 失败时原文件不应被移动"
    assert not list((out / "处理失败").glob("*.pdf"))


def test_circuit_breaker_stops_after_consecutive_failures(renamer, tmp_path, monkeypatch):
    inp = tmp_path / "in"
    inp.mkdir()
    for i in range(10):
        _make_pdf(inp / f"f{i}.pdf", f"MARKER-FAIL document number {i}")
    calls = {"n": 0}

    def fake(self, text, service_name, hint=""):
        calls["n"] += 1
        return None
    monkeypatch.setattr(DocumentRenamerEnhanced, "_call_ai_once", fake)
    renamer.process_files(str(inp), "fake", 1, 2, str(tmp_path / "out"), "category", max_workers_override=1)
    assert renamer._abort.is_set()
    # 单线程下熔断后至多再多跑一个已在途的文件
    assert 3 <= calls["n"] <= 4
    assert len(list(inp.glob("*.pdf"))) == 10


def test_duplicate_titles_get_distinct_names_and_undo_restores(renamer, tmp_path, monkeypatch):
    inp = tmp_path / "in"
    inp.mkdir()
    a, b = inp / "a.pdf", inp / "b.pdf"
    _make_pdf(a, "MARKER-A Ideen zur Philosophie")
    _make_pdf(b, "MARKER-B Ideen zur Philosophie")
    same = {"title": 'Ideen zur Philosophie der Geschichte "der" Menschheit', "author": "Herder",
            "year": "1784", "type": "book"}
    monkeypatch.setattr(DocumentRenamerEnhanced, "_call_ai_once", _fake_ai({"MARKER-A": same, "MARKER-B": same}))

    renamer.process_files(str(inp), "fake", 1, 2, str(tmp_path / "out"), "rename_only")

    pdfs = sorted(p.name for p in inp.glob("*.pdf"))
    assert len(pdfs) == 2 and "a.pdf" not in pdfs and "b.pdf" not in pdfs
    assert all("1784" in n and '"' not in n for n in pdfs)
    assert len(set(pdfs)) == 2

    journal = Path(renamer.journal_path)
    done = [json.loads(l) for l in journal.read_text(encoding="utf-8").splitlines()
            if json.loads(l)["state"] == "done"]
    assert len(done) == 2

    res = undo_from_journal(str(journal))
    assert res["summary"]["restored"] == 2
    assert sorted(p.name for p in inp.glob("*.pdf")) == ["a.pdf", "b.pdf"]


def test_dry_run_touches_nothing(renamer, tmp_path, monkeypatch):
    inp = tmp_path / "in"
    inp.mkdir()
    f = inp / "x.pdf"
    _make_pdf(f, "MARKER-A text")
    monkeypatch.setattr(DocumentRenamerEnhanced, "_call_ai_once", _fake_ai(
        {"MARKER-A": {"title": "T", "author": "A", "year": "1790", "type": "book"}}))
    out = tmp_path / "out"
    renamer.process_files(str(inp), "fake", 1, 2, str(out), "category", dry_run=True)
    assert f.exists()
    assert not out.exists()
    assert renamer.processing_log[0]["final_path"].endswith("A_(T)_1790.pdf")


def test_json_flag_keeps_stdout_pure_json(tmp_path):
    journal = tmp_path / "j.jsonl"
    journal.write_text("", encoding="utf-8")
    env = dict(os.environ, HDT_CONFIG_DIR=str(tmp_path / "cfg"), PYTHONPATH=str(SRC_DIR),
               PYTHONIOENCODING="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "hdt.cli", "--json", "renamer", "--undo", str(journal), "--dry-run"],
        capture_output=True, text=True, encoding="utf-8", env=env, timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["summary"]["restored"] == 0


def test_real_http_path_through_unified_client(tmp_path, monkeypatch):
    """不打桩 _call_ai_once：经由统一客户端访问本地假 LLM，验证提示、temperature: null 与解析链路。"""
    from tests.fake_llm import FakeLLM

    reply = json.dumps({"title": "Briefe zu Beförderung der Humanität", "author": "Herder",
                        "year": "1793", "type": "book", "publisher": "Hartknoch"}, ensure_ascii=False)
    with FakeLLM(lambda req, i: reply) as llm:
        g = tmp_path / "global.yaml"
        t = tmp_path / "renamer.yaml"
        g.write_text(yaml.safe_dump({"ai_services": {"active_service": "fake", "api_request_timeout": 5,
                                                     "services": {"fake": llm.service_cfg()}}}), encoding="utf-8")
        t.write_text(yaml.safe_dump({
            "processing": {"extraction": {"start_page": 1, "end_page": 2},
                           "prompt_extra_rules": ["卷册号写进 volume"],
                           "performance": {"max_workers": 2}},
            "file_naming": {"naming_patterns": {"book": "{author}_({title})_{publisher}_{year}"},
                            "filename_rules": {"case_style": "keep"}},
            "directories": {"paths": {}},
        }), encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        r = DocumentRenamerEnhanced(str(g), str(t))
        r.api_managers["fake"] = eng.APIKeyManager(r.config["ai_services"]["services"]["fake"])
        inp = tmp_path / "in"
        inp.mkdir()
        _make_pdf(inp / "scan.pdf", "Briefe zu Befoerderung der Humanitaet. Riga 1793")
        r.process_files(str(inp), "fake", 1, 2, str(tmp_path / "out"), "rename_only")

        assert [p.name for p in inp.glob("*.pdf")] == ["Herder_(Briefe zu Beförderung der Humanität)_Hartknoch_1793.pdf"]
        req = llm.requests[0]
        assert "temperature" not in req
        assert req["enable_thinking"] is False and req["thinking"] == {"type": "disabled"}
        assert "卷册号写进 volume" in req["messages"][0]["content"]
