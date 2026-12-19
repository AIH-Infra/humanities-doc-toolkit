# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""文档级互斥锁：同一篇文档同时只允许一个翻译/润色进程写状态文件。

锁文件 ``.<文件名>.translator-state.lock`` 用独占创建（O_EXCL）取得；
持锁进程每完成一批刷新一次修改时间（心跳）。超过 ``stale_seconds`` 没有心跳的锁视为
崩溃遗留，可以接管，不会永远卡住。
"""
from __future__ import annotations

import json
import os
import socket
import time
import uuid
from pathlib import Path
from typing import Optional


class LockBusy(RuntimeError):
    pass


class DocLock:
    def __init__(self, state_path: str | Path, *, stale_seconds: float = 1800):
        p = Path(state_path)
        self.path = p.with_name(p.name[:-5] + ".lock" if p.name.endswith(".yaml") else p.name + ".lock")
        self.stale_seconds = stale_seconds
        self._token: Optional[str] = None

    def _holder(self) -> str:
        try:
            info = json.loads(self.path.read_text(encoding="utf-8"))
            return f"pid {info.get('pid')} @ {info.get('host')}，始于 {info.get('since')}"
        except Exception:
            return "未知进程"

    def acquire(self) -> "DocLock":
        token = uuid.uuid4().hex
        payload = json.dumps({"pid": os.getpid(), "host": socket.gethostname(), "token": token,
                              "since": time.strftime("%Y-%m-%d %H:%M:%S")}, ensure_ascii=False)
        for _ in range(2):
            try:
                fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    age = time.time() - self.path.stat().st_mtime
                except FileNotFoundError:
                    continue  # 刚被释放，再试一次
                if age > self.stale_seconds:
                    try:
                        self.path.unlink()
                    except FileNotFoundError:
                        pass
                    continue
                raise LockBusy(f"这篇文档正在被另一个进程翻译（{self._holder()}）。"
                               f"确认该进程已不在运行后，可删除 {self.path}")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
            self._token = token
            return self
        raise LockBusy(f"无法取得文档锁：{self.path}")

    def touch(self) -> None:
        if self._token:
            try:
                os.utime(self.path)
            except OSError:
                pass

    def release(self) -> None:
        if not self._token:
            return
        try:
            info = json.loads(self.path.read_text(encoding="utf-8"))
            if info.get("token") == self._token:
                self.path.unlink()
        except (OSError, ValueError):
            pass
        self._token = None

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()
