# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
from __future__ import annotations

import os
import subprocess
import sys


COMMANDS = [
    [sys.executable, "-m", "hdt.cli", "--help"],
    [sys.executable, "-m", "hdt.cli", "renamer", "--help"],
    [sys.executable, "-m", "hdt.cli", "classifier", "--help"],
    [sys.executable, "-m", "hdt.cli", "classifier-apply", "--help"],
    [sys.executable, "-m", "hdt.cli", "sorter", "--help"],
    [sys.executable, "-m", "hdt.cli", "scholarmd", "--help"],
    [sys.executable, "-m", "hdt.cli", "translator", "--help"],
    [sys.executable, "-m", "hdt.cli", "translator", "init", "--help"],
    [sys.executable, "-m", "hdt.cli", "translator", "translate", "--help"],
    [sys.executable, "-m", "hdt.cli", "evaluator", "--help"],
    [sys.executable, "-m", "hdt.renamer.cli", "--help"],
    [sys.executable, "-m", "hdt.classifier.cli", "--help"],
    [sys.executable, "-m", "hdt.sorter.cli", "--help"],
    [sys.executable, "-m", "hdt.translator.cli", "--help"],
    [sys.executable, "-m", "hdt.evaluator.cli", "--help"],
]


def test_cli_help_commands(tmp_path):
    env = os.environ.copy()
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env["PYTHONPATH"] = os.path.join(repo_root, "src")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for cmd in COMMANDS:
        result = subprocess.run(
            cmd,
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert result.returncode == 0, result.stderr or result.stdout
        assert "usage:" in (result.stdout + result.stderr)
