# -*- coding: utf-8 -*-
"""Pandoc 子进程封装：compile (md→docx) 与 decompile (docx→md)。"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path


def check_pandoc() -> str:
    """检查 pandoc 是否可用，返回版本字符串。"""
    path = shutil.which("pandoc")
    if not path:
        raise RuntimeError(
            "pandoc not found. Install: winget install JohnMacFarlane.Pandoc"
        )
    r = subprocess.run([path, "--version"], capture_output=True, text=True)
    return r.stdout.splitlines()[0]


def _data_dir() -> Path:
    """scholarmd 数据目录（reference.docx, lua filters）。"""
    return Path(__file__).resolve().parent / "data"


def _run_pandoc(args: list[str]) -> subprocess.CompletedProcess:
    check_pandoc()
    r = subprocess.run(["pandoc"] + args, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"pandoc failed: {r.stderr.strip()}")
    return r


def _add_superscript_to_footnote_runs(docx_path: str | Path) -> None:
    """仅将脚注序号所在 run 设为上标，避免影响脚注正文。"""
    docx = Path(docx_path)

    def _patch_run(match: re.Match[str]) -> str:
        run = match.group(0)
        if 'w:vertAlign w:val="superscript"' in run:
            return run
        if "<w:rPr>" in run:
            return run.replace(
                "<w:rPr>",
                '<w:rPr><w:vertAlign w:val="superscript"/>',
                1,
            )
        return run.replace(
            "<w:r>",
            '<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr>',
            1,
        )

    patterns = {
        "word/document.xml": [
            r"<w:r>(?:(?!</w:r>).)*?<w:footnoteReference\b[^>]*/>(?:(?!</w:r>).)*?</w:r>",
        ],
        "word/footnotes.xml": [
            r"<w:r>(?:(?!</w:r>).)*?<w:footnoteRef\s*/>(?:(?!</w:r>).)*?</w:r>",
            r"<w:r>(?:(?!</w:r>).)*?<w:footnoteRef\b[^>]*>(?:(?!</w:r>).)*?</w:footnoteRef>(?:(?!</w:r>).)*?</w:r>",
        ],
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        with zipfile.ZipFile(docx, "r") as zf:
            zf.extractall(tmp)

        for rel_path, xml_patterns in patterns.items():
            xml_path = tmp / rel_path
            if not xml_path.exists():
                continue
            xml = xml_path.read_text(encoding="utf-8")
            for pattern in xml_patterns:
                xml = re.sub(pattern, _patch_run, xml, flags=re.DOTALL)
            xml_path.write_text(xml, encoding="utf-8")

        with zipfile.ZipFile(docx, "w", zipfile.ZIP_DEFLATED) as zf:
            for file_path in sorted(tmp.rglob("*")):
                if file_path.is_file():
                    zf.write(file_path, file_path.relative_to(tmp))


def compile_md_to_docx(input_path: str | Path, output_path: str | Path) -> dict:
    """ScholarMD → docx（通过 pandoc）。"""
    inp, out = Path(input_path), Path(output_path)
    args = [str(inp), "-o", str(out), "--from=markdown", "--to=docx"]

    # 可选：reference.docx 模板
    ref = _data_dir() / "reference.docx"
    if ref.exists():
        args += [f"--reference-doc={ref}"]

    # 可选：Lua filter
    lua = _data_dir() / "scholarly.lua"
    if lua.exists():
        args += [f"--lua-filter={lua}"]

    _run_pandoc(args)
    _add_superscript_to_footnote_runs(out)
    return {"status": "ok", "output": str(out)}


def decompile_docx_to_md(input_path: str | Path, output_path: str | Path) -> dict:
    """docx → ScholarMD（通过 pandoc）。"""
    inp, out = Path(input_path), Path(output_path)
    args = [
        str(inp), "-o", str(out),
        "--from=docx", "--to=markdown",
        "--wrap=none", "--extract-media=."
    ]
    _run_pandoc(args)
    return {"status": "ok", "output": str(out)}
