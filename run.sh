#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

LOG="$ROOT_DIR/run_unix.log"
SENTINEL="$ROOT_DIR/.venv/.hdt_installed"

trap 'code=$?; echo "[ERROR] 启动失败，ExitCode=$code。请查看日志: $LOG" | tee -a "$LOG"' ERR

echo "================================================" | tee "$LOG"
echo "Humanities Doc Toolkit (v0.5.0) - Launcher" | tee -a "$LOG"
echo "Workdir: $ROOT_DIR" | tee -a "$LOG"
echo "================================================" | tee -a "$LOG"

PYBIN=""
for candidate in python3.12 python3.11 python3.10 python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then
    if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)' >/dev/null 2>&1; then
      PYBIN="$candidate"
      break
    fi
  fi
done

if [[ -z "$PYBIN" ]]; then
  echo "[ERROR] 未检测到 Python >= 3.10。" | tee -a "$LOG"
  exit 1
fi

echo "[INFO] 使用解释器: $PYBIN ($($PYBIN --version))" | tee -a "$LOG"

if [[ -e ".venv/bin/python" ]] && ! .venv/bin/python -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)' >/dev/null 2>&1; then
  echo "[ERROR] 现有 .venv 不可用或版本过低。请删除 .venv 后重新运行。" | tee -a "$LOG"
  exit 1
fi

if [[ ! -x ".venv/bin/python" ]]; then
  echo "[INFO] 创建虚拟环境 .venv ..." | tee -a "$LOG"
  "$PYBIN" -m venv .venv
fi

if [[ ! -f "$SENTINEL" ]]; then
  echo "[INFO] 首次安装依赖(可能较慢)..." | tee -a "$LOG"
  .venv/bin/python -m pip install -U pip setuptools wheel | tee -a "$LOG"
  .venv/bin/python -m pip install -e . | tee -a "$LOG"
  echo "installed" > "$SENTINEL"
else
  echo "[INFO] 检测到已安装哨兵,跳过依赖安装。" | tee -a "$LOG"
fi

echo "[INFO] 启动: .venv/bin/python -m hdt.cli" | tee -a "$LOG"
.venv/bin/python -m hdt.cli
