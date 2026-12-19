# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""Regression tests for bugs found during the 0.5.0 baseline pass."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def _run(args, cwd, **extra_env):
    env = os.environ.copy()
    env.update({"PYTHONPATH": str(REPO / "src"), "PYTHONIOENCODING": "utf-8",
                "PYTHONDONTWRITEBYTECODE": "1", "PYTHONWARNINGS": "ignore",
                "HDT_CONFIG_DIR": str(Path(cwd) / "cfg")})
    env.update(extra_env)
    return subprocess.run([sys.executable, "-m", "hdt.cli", *args], cwd=cwd, env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


def test_translator_clean_never_overwrites_input(tmp_path):
    src = tmp_path / "t.md"
    src.write_text("# 标题\n\n正文。\n", encoding="utf-8")
    original = src.read_text(encoding="utf-8")
    assert _run(["translator", "init", "-i", str(src)], tmp_path).returncode == 0
    r = _run(["translator", "clean", "-i", str(src)], tmp_path)
    assert r.returncode == 0, r.stderr
    assert src.read_text(encoding="utf-8") == original
    assert (tmp_path / "t_clean.md").exists()


def test_evaluator_without_api_key_skips_semantic(tmp_path):
    fx = REPO / "tests" / "fixtures" / "evaluator"
    r = _run(["--json", "evaluator", "--ground-truth", str(fx / "gt.md"),
              "--sample", str(fx / "sample_a.md"), str(fx / "sample_b.md"),
              "--report-dir", str(tmp_path / "rep")], tmp_path)
    assert "Traceback" not in r.stderr, r.stderr
    data = json.loads(r.stdout)
    assert data["overall_score"] > 0


def test_json_flag_accepted_after_subcommand(tmp_path):
    fx = REPO / "tests" / "fixtures" / "evaluator"
    r = _run(["evaluator", "--ground-truth", str(fx / "gt.md"), "--sample", str(fx / "sample_a.md"),
              "--report-dir", str(tmp_path / "rep"), "--json"], tmp_path)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["mode"] == "ground-truth"


@pytest.mark.skipif(shutil.which("pandoc") is None, reason="pandoc not installed")
def test_scholarmd_docx_roundtrip_is_readable_by_pandoc(tmp_path):
    md = tmp_path / "s.md"
    md.write_text("# 标题\n\n正文[^1]\n\n[^1]: 脚注\n", encoding="utf-8")
    docx = tmp_path / "s.docx"
    assert _run(["scholarmd", "--action", "compile", "-i", str(md), "-o", str(docx)], tmp_path).returncode == 0
    with zipfile.ZipFile(docx) as z:
        root_tag = z.read("word/document.xml").split(b"<w:body", 1)[0]
    assert b"xmlns:r=" in root_tag and b"ns0:" not in root_tag
    back = tmp_path / "back.md"
    r = _run(["scholarmd", "--action", "decompile", "-i", str(docx), "-o", str(back)], tmp_path)
    assert r.returncode == 0, r.stderr
    assert "正文" in back.read_text(encoding="utf-8")


def test_pdf_layers_classifies_and_strips(tmp_path):
    fitz = pytest.importorskip("pymupdf")
    pdfs = tmp_path / "pdfs"
    pdfs.mkdir()
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Hidden OCR layer text " * 5, render_mode=3)
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 50, 50), False)
    pix.clear_with(200)
    page.insert_image(fitz.Rect(0, 0, 200, 200), pixmap=pix)
    doc.save(pdfs / "scan.pdf")
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Visible native text " * 5)
    doc.save(pdfs / "native.pdf")
    (pdfs / "bad.pdf").write_bytes(b"not a pdf")

    out = tmp_path / "out"
    r = _run(["--json", "pdf-layers", "-i", str(pdfs), "--strip", str(out)], tmp_path)
    assert r.returncode == 0, r.stderr
    verdicts = json.loads(r.stdout)["verdicts"]
    assert verdicts.get("ocr_invisible_only") == 1 and verdicts.get("native") == 1 and verdicts.get("error") == 1
    assert (out / "scan.pdf").exists() and not (out / "native.pdf").exists()
    # input untouched, output never overwritten on rerun
    before = (out / "scan.pdf").stat().st_mtime_ns
    _run(["pdf-layers", "-i", str(pdfs), "--strip", str(out)], tmp_path)
    assert (out / "scan.pdf").stat().st_mtime_ns == before


def test_config_dir_env_override(tmp_path):
    r = _run(["pdf-layers", "-i", str(tmp_path)], tmp_path)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "cfg" / "global.yaml").exists()
    assert "YOUR_API_KEY_HERE" in (tmp_path / "cfg" / "global.yaml").read_text(encoding="utf-8")
