# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
from __future__ import annotations

from importlib import resources


def test_packaged_config_templates_are_readable():
    names = {
        "global.example.yaml",
        "renamer.example.yaml",
        "classifier.example.yaml",
        "sorter.example.yaml",
        "evaluator.example.yaml",
        "translator.example.yaml",
    }
    root = resources.files("hdt.resources.configs")
    for name in names:
        assert root.joinpath(name).read_text(encoding="utf-8").strip()


def test_packaged_translator_profiles_are_readable():
    root = resources.files("hdt.translator.profiles")
    for name in ["glossary.example.yaml", "style.example.yaml", "journal.example.yaml"]:
        assert root.joinpath(name).read_text(encoding="utf-8").strip()


def test_packaged_evaluator_equiv_tables_are_readable():
    root = resources.files("hdt.evaluator.ocr.equiv_tables")
    for name in ["cjk_variants.json", "gothic_latin.json", "punctuation.json"]:
        assert root.joinpath(name).read_text(encoding="utf-8").strip()
