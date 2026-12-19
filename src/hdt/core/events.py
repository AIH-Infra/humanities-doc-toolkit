# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""任务事件：引擎在关键节点发事件，个人版默认丢弃，服务版写成 JSONL 供调度与监控读取。

事件是一行一个 JSON 对象：``{"ts": ..., "job": ..., "type": ..., ...数据}``。
约定的类型：job.started / batch.done / file.done / job.finished / job.failed。
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def _ts() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class EventSink:
    """事件出口基类：默认什么都不做。"""

    def __init__(self, job_id: str = ""):
        self.job_id = job_id

    def emit(self, type_: str, **data: Any) -> None:
        self.write({"ts": _ts(), "job": self.job_id, "type": type_, **data})

    def write(self, event: Dict[str, Any]) -> None:  # pragma: no cover - 由子类实现
        pass

    def close(self) -> None:
        pass


NullSink = EventSink


class ListSink(EventSink):
    """收集到内存，测试与嵌入调用使用。"""

    def __init__(self, job_id: str = ""):
        super().__init__(job_id)
        self.events: List[Dict[str, Any]] = []
        self._lock = threading.Lock()

    def write(self, event: Dict[str, Any]) -> None:
        with self._lock:
            self.events.append(event)


class JsonlSink(EventSink):
    """逐行追加到文件并立即刷盘：进程被杀也能看到最后进展。"""

    def __init__(self, path: str | Path, job_id: str = ""):
        super().__init__(job_id)
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh: Optional[Any] = open(self.path, "a", encoding="utf-8")
        self._lock = threading.Lock()

    def write(self, event: Dict[str, Any]) -> None:
        line = json.dumps(event, ensure_ascii=False, default=str)
        with self._lock:
            if self._fh is None:
                return
            self._fh.write(line + "\n")
            self._fh.flush()

    def close(self) -> None:
        with self._lock:
            if self._fh is not None:
                self._fh.close()
                self._fh = None
