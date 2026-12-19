# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""Unified JSON output protocol for HDT tools."""
from __future__ import annotations

import io
import json
import sys
import time
from contextlib import contextmanager
from typing import Any, Dict, List, Optional

from ..__about__ import __version__


def format_result(
    tool: str,
    status: str,
    summary: Dict[str, Any],
    data: Any = None,
    errors: Optional[List[Dict[str, str]]] = None,
) -> dict:
    return {
        "tool": tool,
        "version": __version__,
        "status": status,
        "summary": summary,
        "data": data or {},
        "errors": errors or [],
    }


@contextmanager
def json_output_capture(tool: str):
    """Context manager: captures stdout, emits JSON envelope on exit."""
    buf = io.StringIO()
    old_stdout = sys.stdout
    sys.stdout = buf
    result = {"status": "success", "data": {}, "errors": [], "summary": {}}
    t0 = time.time()
    try:
        yield result
    except Exception as exc:
        result["status"] = "error"
        result["errors"].append({"file": "", "error": str(exc)})
    finally:
        result["summary"].setdefault("duration_seconds", round(time.time() - t0, 2))
        sys.stdout = old_stdout
        envelope = format_result(
            tool=tool,
            status=result["status"],
            summary=result["summary"],
            data=result["data"],
            errors=result["errors"],
        )
        print(json.dumps(envelope, ensure_ascii=False, indent=2))
