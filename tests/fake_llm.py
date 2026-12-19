# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""本地假 LLM 服务（OpenAI 兼容 /v1/chat/completions），供测试模拟各种上游行为。

用法：
    with FakeLLM(handler) as llm:
        cfg = llm.service_cfg()
        ...
handler(request_json, call_index) 返回以下之一：
    str                         -> 正常回复，finish_reason=stop
    ("length", str)             -> 被截断的回复
    (status_code, body)         -> HTTP 错误；status 为 int
    (status_code, body, headers)
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List


class FakeLLM:
    def __init__(self, handler: Callable[[Dict[str, Any], int], Any]):
        self.handler = handler
        self.requests: List[Dict[str, Any]] = []
        self._lock = threading.Lock()
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):  # 静默
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                with outer._lock:
                    idx = len(outer.requests)
                    outer.requests.append(body)
                out = outer.handler(body, idx)
                headers: Dict[str, str] = {}
                if isinstance(out, tuple) and isinstance(out[0], int):
                    status, text = out[0], out[1]
                    if len(out) > 2:
                        headers = out[2]
                    self.send_response(status)
                    for k, v in headers.items():
                        self.send_header(k, v)
                    self.end_headers()
                    self.wfile.write(str(text).encode("utf-8"))
                    return
                finish = "stop"
                if isinstance(out, tuple):
                    finish, out = out
                data = {
                    "model": body.get("model", "fake"),
                    "choices": [{"message": {"role": "assistant", "content": out}, "finish_reason": finish}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                }
                raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/v1/chat/completions"

    def service_cfg(self, **extra) -> Dict[str, Any]:
        cfg = {"enabled": True, "base_url": self.url, "model": "fake-model", "max_tokens": 500,
               "temperature": None, "rate_limit_rpm": 6000, "timeout": 5,
               "api_keys": [{"name": "k1", "key": "sk-test-1", "enabled": True}]}
        cfg.update(extra)
        return cfg

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()
