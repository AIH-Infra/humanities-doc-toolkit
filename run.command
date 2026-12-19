#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

LOG="$ROOT/run_macos_launch.log"
exec > >(tee -a "$LOG") 2>&1
trap 'code=$?; echo "[ERROR] 启动失败，ExitCode=$code。请查看日志: $LOG"; read -r -p "按回车退出..."' ERR

echo "================================================"
echo "Humanities Doc Toolkit (v0.5.0) - macOS Launcher"
echo "Workdir: $ROOT"
echo "Log: $LOG"
echo "================================================"

PY=""
for candidate in python3.12 python3.11 python3.10 python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then
    if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)' >/dev/null 2>&1; then
      PY="$candidate"
      break
    fi
  fi
done

if [[ -z "$PY" ]]; then
  echo "[ERROR] 未找到 Python>=3.10。本项目要求 >=3.10。"
  read -r -p "按回车退出..."
  exit 1
fi

echo "[INFO] Using: $PY ($($PY --version))"

if [[ -e ".venv/bin/python" ]] && ! .venv/bin/python -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)' >/dev/null 2>&1; then
  echo "[ERROR] 现有 .venv 不可用或版本过低。请删除 .venv 后重新运行。"
  read -r -p "按回车退出..."
  exit 1
fi

if [[ ! -x ".venv/bin/python" ]]; then
  echo "[INFO] Creating venv: .venv"
  "$PY" -m venv .venv
fi

echo "[INFO] Installing deps (first time may be slow)..."
.venv/bin/python -m pip install -U pip setuptools wheel
.venv/bin/python -m pip install -e .

echo "[INFO] Launching: python -m hdt.cli"
.venv/bin/python -m hdt.cli

read -r -p "按回车退出..."
