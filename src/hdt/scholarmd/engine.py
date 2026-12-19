# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""ScholarMD 统一引擎入口。"""
from __future__ import annotations

from pathlib import Path


class ScholarMDEngine:
    """action: migrate | compile | decompile"""

    def run(self, *, action: str, input_path: str, output_path: str, **kwargs) -> dict:
        p_in, p_out = Path(input_path), Path(output_path)

        if action == "migrate":
            from .migrate import migrate
            return migrate(p_in, p_out,
                           keep_pages=kwargs.get("keep_pages", False),
                           source=kwargs.get("source"))

        if action == "compile":
            from .pandoc_wrapper import compile_md_to_docx
            return compile_md_to_docx(p_in, p_out)

        if action == "decompile":
            from .pandoc_wrapper import decompile_docx_to_md
            return decompile_docx_to_md(p_in, p_out)

        raise ValueError(f"Unknown action: {action}")
