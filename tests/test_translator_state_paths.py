# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
from __future__ import annotations

from pathlib import Path

from hdt.translator.engine import TranslatorEngine


GLOBAL_CONFIG = """
ai_services:
  active_service: dummy
  services:
    dummy:
      enabled: false
      name: dummy
      base_url: "https://example.invalid/v1/chat/completions"
      model: dummy
      api_keys:
        - name: dummy
          key: "YOUR_API_KEY_HERE"
          enabled: true
"""

TRANSLATOR_CONFIG = """
translator:
  threshold: 800
  source_lang: zh
  target_lang: en
  glossary: null
  style: null
  journal: null
"""


def test_translator_state_is_next_to_input_and_cwd_is_stable(tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    docs.mkdir()
    source = docs / "paper.md"
    source.write_text("# 标题\n\n这是第一段。\n\n这是第二段。\n", encoding="utf-8")
    global_cfg = tmp_path / "global.yaml"
    tool_cfg = tmp_path / "translator.yaml"
    global_cfg.write_text(GLOBAL_CONFIG, encoding="utf-8")
    tool_cfg.write_text(TRANSLATOR_CONFIG, encoding="utf-8")

    monkeypatch.chdir(tmp_path)
    cwd_before = Path.cwd()
    engine = TranslatorEngine(str(global_cfg), str(tool_cfg))
    result = engine.run(action="init", input_path="docs/paper.md")

    assert result["status"] == "ok"
    assert Path.cwd() == cwd_before
    state_file = docs / ".paper.md.translator-state.yaml"
    assert state_file.exists()

    status = engine.run(action="status", input_path="docs/paper.md")
    assert status["status"] == "ok"
    assert status["summary"]["state"] == str(state_file)

    # 同目录第二篇文档有自己的状态文件，互不覆盖
    other = docs / "other.md"
    other.write_text("另一篇。\n", encoding="utf-8")
    assert engine.run(action="init", input_path=str(other))["status"] == "ok"
    assert (docs / ".other.md.translator-state.yaml").exists()
    assert engine.run(action="status", input_path="docs/paper.md")["summary"]["pending"] == 3
