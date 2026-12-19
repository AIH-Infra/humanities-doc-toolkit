# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""统一 AI 客户端：重试、限流、鉴权失效、截断检测、temperature: null、extra_body。"""
from __future__ import annotations

import json

from hdt.common.ai_client import AIClient, ERR_AUTH, ERR_BAD_REQUEST, ERR_RATE_LIMIT
from tests.fake_llm import FakeLLM


def _client(llm, **kw):
    return AIClient(llm.service_cfg(**kw), name="fake", sleep=lambda s: None)


def test_ok_and_no_temperature_when_null():
    with FakeLLM(lambda req, i: "你好") as llm:
        r = _client(llm).complete("hi")
        assert r.ok and r.text == "你好" and not r.truncated
        assert "temperature" not in llm.requests[0]
        assert llm.requests[0]["thinking"] == {"type": "disabled"}
        assert r.usage == {"input_tokens": 10, "output_tokens": 5}


def test_extra_body_config_replaces_default():
    with FakeLLM(lambda req, i: "x") as llm:
        _client(llm, extra_body={}, temperature=0.2).complete("hi")
        assert "thinking" not in llm.requests[0]
        assert llm.requests[0]["temperature"] == 0.2


def test_truncation_is_reported():
    with FakeLLM(lambda req, i: ("length", "半截")) as llm:
        r = _client(llm).complete("hi")
        assert r.ok and r.truncated and r.finish_reason == "length"


def test_transient_5xx_is_retried():
    def h(req, i):
        return (502, "bad gateway") if i < 2 else "好了"
    with FakeLLM(h) as llm:
        r = _client(llm).complete("hi")
        assert r.ok and r.text == "好了" and len(llm.requests) == 3


def test_bad_request_not_retried():
    with FakeLLM(lambda req, i: (400, "unknown param")) as llm:
        r = _client(llm).complete("hi")
        assert not r.ok and r.error_kind == ERR_BAD_REQUEST and len(llm.requests) == 1


def test_auth_failure_retires_key_and_uses_next():
    def h(req, i):
        return (401, "bad key") if i == 0 else "ok"
    with FakeLLM(h) as llm:
        cfg = llm.service_cfg(api_keys=[{"name": "a", "key": "sk-a"}, {"name": "b", "key": "sk-b"}])
        c = AIClient(cfg, name="fake", sleep=lambda s: None)
        r = c.complete("hi")
        assert r.ok and r.key_name == "b"
        r2 = c.complete("hi")
        assert r2.key_name == "b"  # a 已被摘除


def test_all_keys_auth_failed():
    with FakeLLM(lambda req, i: (403, "nope")) as llm:
        r = _client(llm).complete("hi")
        assert not r.ok and r.error_kind == ERR_AUTH


def test_rate_limit_backs_off_then_gives_up():
    slept = []
    with FakeLLM(lambda req, i: (429, "slow down", {"Retry-After": "2"})) as llm:
        c = AIClient(llm.service_cfg(max_retries=2), name="fake", sleep=slept.append)
        r = c.complete("hi")
        assert not r.ok and r.error_kind == ERR_RATE_LIMIT
        assert len(llm.requests) == 3 and len(slept) == 2 and all(s >= 2 for s in slept)


def test_usage_sink_receives_tokens():
    seen = []
    with FakeLLM(lambda req, i: "x") as llm:
        AIClient(llm.service_cfg(), name="fake", usage_sink=seen.append).complete("hi")
    assert seen and seen[0]["input_tokens"] == 10 and seen[0]["service"] == "fake"


def test_legacy_chat_returns_text_or_none():
    with FakeLLM(lambda req, i: (400, "x") if "bad" in json.dumps(req) else "fine") as llm:
        c = _client(llm)
        assert c.chat("good") == "fine"
        assert c.chat("bad") is None
