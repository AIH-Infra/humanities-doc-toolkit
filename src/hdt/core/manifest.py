# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""运行清单（manifest）：一次任务用了什么版本、什么配置、什么模型、处理了哪些文件、消耗多少。

目的是**可复现与可追责**：同一份清单能回答"这份译文是哪个版本、哪个模型、哪套提示词产出的"。
清单里绝不写密钥：配置先脱敏再记录指纹。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from ..__about__ import __version__

_SECRET_KEY = re.compile(r"(^|_)(api_?key|key|secret|password|passwd|authorization|cookie|access_token|auth_token|bearer)$|^token$", re.IGNORECASE)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def redact(obj: Any) -> Any:
    """递归去掉密钥类字段（键名含 key/token/secret/password 等），列表里的密钥对象整项替换。"""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if _SECRET_KEY.search(str(k)) and not isinstance(v, (dict, list)):
                out[k] = "***" if v else v
            else:
                out[k] = redact(v)
        return out
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    return obj


def fingerprint(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def file_sha256(path: str | Path, limit_bytes: Optional[int] = None) -> str:
    h = hashlib.sha256()
    read = 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            read += len(chunk)
            if limit_bytes and read >= limit_bytes:
                return "partial:" + h.hexdigest()
    return h.hexdigest()


def write_json_atomic(path: str | Path, data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class RunManifest:
    def __init__(self, *, job_id: str, tool: str, action: str, edition: str,
                 params: Dict[str, Any], config: Dict[str, Any], service: str = ""):
        svc_cfg = (config.get("ai_services", {}).get("services", {}) or {}).get(service, {}) if service else {}
        self.data: Dict[str, Any] = {
            "schema": 1,
            "job_id": job_id,
            "tool": tool,
            "action": action,
            "edition": edition,
            "hdt_version": __version__,
            "started": _now(),
            "finished": None,
            "status": "running",
            "params": redact(params),
            "service": service,
            "model": svc_cfg.get("model", ""),
            "endpoint_fingerprint": fingerprint(svc_cfg.get("base_url", "")) if svc_cfg else "",
            "config_fingerprint": fingerprint(redact(config)),
            "prompt_fingerprints": {},
            "inputs": [],
            "outputs": [],
            "usage": {},
            "summary": {},
        }

    def add_prompts(self, templates: Dict[str, str]) -> None:
        for name, text in templates.items():
            self.data["prompt_fingerprints"][name] = fingerprint(text)

    def add_inputs(self, paths: Iterable[str | Path], *, hash_limit: Optional[int] = 256 << 20) -> None:
        for p in paths:
            p = Path(p)
            entry: Dict[str, Any] = {"path": str(p)}
            if p.is_file():
                entry["bytes"] = p.stat().st_size
                entry["sha256"] = file_sha256(p, hash_limit)
            elif p.is_dir():
                entry["kind"] = "dir"
            self.data["inputs"].append(entry)

    def add_outputs(self, paths: Iterable[str | Path]) -> None:
        for p in paths:
            if p and Path(p).exists():
                self.data["outputs"].append(str(p))

    def finish(self, result: Dict[str, Any]) -> None:
        self.data["finished"] = _now()
        self.data["status"] = result.get("status", "unknown")
        summary = dict(result.get("summary", {}) or {})
        usage = summary.pop("usage", None)
        if isinstance(usage, dict):
            self.data["usage"] = usage
        self.data["summary"] = summary
        errs: List[Any] = result.get("errors") or []
        if errs:
            self.data["errors"] = errs[:50]
            self.data["error_count"] = len(errs)

    def write(self, path: str | Path) -> None:
        write_json_atomic(path, self.data)
