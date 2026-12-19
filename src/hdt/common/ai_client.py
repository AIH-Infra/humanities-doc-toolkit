# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""HDT 统一 AI 客户端：Claude / Gemini / OpenAI 兼容三种协议。

稳健性约定（所有工具共用）：
- 瞬时错误（超时、连接失败、5xx）按指数退避重试；
- 429 先换下一把密钥，全部限流时按 Retry-After 退避后再试；
- 401/403 视为密钥失效，本进程内摘除；
- 400 等请求错误不重试（重试也没用）；
- 返回 ChatResult，带 finish_reason / truncated / usage，调用方据此判断输出是否被截断；
- 服务块 ``temperature: null`` 表示不发送 temperature；``extra_body`` 合并进请求体
  （缺省为 ``{"thinking": {"type": "disabled"}}``，与旧行为一致）。

``chat()`` 保持旧接口：只返回文本或 None。新代码请用 ``complete()``。
"""
from __future__ import annotations

import logging
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


logger = logging.getLogger(__name__)


# 模板里未替换的占位符密钥，必须视为"未配置"，否则会被当成可用密钥参与轮询
_PLACEHOLDER_MARKERS = ("YOUR_API_KEY", "YOUR-API-KEY", "YOUR_", "REPLACE_ME", "CHANGEME", "XXXXXX")

# 这些状态码表示"这把密钥本身有问题"，应立刻摘除并换下一把
_FATAL_KEY_STATUS = (401, 403)
_TRANSIENT_STATUS = (408, 409, 425, 500, 502, 503, 504, 520, 522, 524, 529)

_DEFAULT_EXTRA_BODY = {"thinking": {"type": "disabled"}}

# 错误类别：供上层决定重试、挂起还是失败
ERR_TRANSIENT = "transient"      # 超时、连接、5xx：已在客户端内重试过
ERR_RATE_LIMIT = "rate_limit"    # 429 且所有密钥都被限流
ERR_AUTH = "auth"                # 所有密钥鉴权失败
ERR_BAD_REQUEST = "bad_request"  # 4xx 请求错误（参数、模型名等）
ERR_RESPONSE = "bad_response"    # 响应结构不认识
ERR_CONFIG = "config"            # 没有可用密钥等


def _is_placeholder_key(key: str) -> bool:
    up = key.upper()
    return any(marker in up for marker in _PLACEHOLDER_MARKERS)


def _mask_key(key: str) -> str:
    if not key:
        return "(空)"
    if len(key) <= 10:
        return key[:3] + "***"
    return f"{key[:6]}...{key[-4:]}"


@dataclass
class ChatResult:
    """一次补全的结果。``ok`` 为 False 时 ``error_kind`` 说明原因。"""
    text: Optional[str] = None
    finish_reason: str = ""
    truncated: bool = False
    usage: Dict[str, int] = field(default_factory=dict)
    model: str = ""
    key_name: str = ""
    attempts: int = 0
    error: str = ""
    error_kind: str = ""

    @property
    def ok(self) -> bool:
        return self.text is not None and not self.error_kind


class _HTTPStatusError(Exception):
    def __init__(self, status: int, body: str, retry_after: Optional[float] = None):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status = status
        self.body = body
        self.retry_after = retry_after


class RateLimiter:
    """简单的最小间隔限速（每分钟请求数）。"""

    def __init__(self, requests_per_minute: int = 30):
        self._interval = 60.0 / max(requests_per_minute, 1)
        self._lock = threading.Lock()
        self._last = 0.0

    def acquire(self):
        with self._lock:
            now = time.monotonic()
            wait = self._last + self._interval - now
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()


def _retry_after_seconds(resp: requests.Response) -> Optional[float]:
    value = resp.headers.get("Retry-After")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


class AIClient:
    """统一 AI 客户端：Claude / Gemini / OpenAI 兼容。"""

    def __init__(
        self,
        service_cfg: Dict[str, Any],
        rate_limit_rpm: int = 30,
        *,
        name: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        usage_sink: Optional[Callable[[Dict[str, Any]], None]] = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._cfg = dict(service_cfg or {})
        self.name = (name or self._cfg.get("name") or "").strip()
        self._keys: List[Any] = self._select_usable_keys(self._cfg.get("api_keys", []))
        self._retired: Dict[str, str] = {}
        self._key_idx = 0
        self._lock = threading.Lock()
        self._limiter = RateLimiter(int(self._cfg.get("rate_limit_rpm", rate_limit_rpm)))
        self._timeout = float(self._cfg.get("timeout") or self._cfg.get("api_request_timeout") or timeout or 60)
        self._max_retries = int(self._cfg.get("max_retries", 3 if max_retries is None else max_retries))
        self._usage_sink = usage_sink
        self._sleep = sleep
        self._session = self._build_session()

    # ---------------- 会话与密钥 ----------------

    @staticmethod
    def _build_session() -> requests.Session:
        s = requests.Session()
        # 只在连接层自动重试（请求还没发出去）；状态码与读超时的重试由本类统一处理，
        # 避免两层重试叠加，也避免把已被上游计费的请求悄悄重发。
        retry = Retry(total=2, connect=2, read=0, status=0, other=0, allowed_methods=None,
                      respect_retry_after_header=False, raise_on_status=False)
        adapter = HTTPAdapter(max_retries=retry, pool_connections=20, pool_maxsize=32)
        s.mount("https://", adapter)
        s.mount("http://", adapter)
        return s

    @staticmethod
    def _select_usable_keys(raw_keys: Any) -> List[Any]:
        """只保留真正可用的密钥：dict 形式 ``enabled`` 显式为 false 的跳过，空或占位符的跳过。"""
        selected: List[Any] = []
        for item in raw_keys or []:
            if isinstance(item, str):
                if item.strip() and not _is_placeholder_key(item):
                    selected.append(item.strip())
                continue
            if not isinstance(item, dict):
                continue
            if item.get("enabled", True) is False:
                continue
            key = str(item.get("key", "") or "").strip()
            if not key or _is_placeholder_key(key):
                continue
            selected.append(item)
        return selected

    @staticmethod
    def _key_str(key_cfg: Any) -> str:
        return key_cfg if isinstance(key_cfg, str) else str((key_cfg or {}).get("key", "") or "")

    @staticmethod
    def _key_name(key_cfg: Any) -> str:
        if isinstance(key_cfg, dict):
            return str(key_cfg.get("name") or _mask_key(str(key_cfg.get("key", ""))))
        return _mask_key(str(key_cfg))

    @property
    def has_keys(self) -> bool:
        return bool(self._live_keys())

    def _live_keys(self) -> List[Any]:
        return [k for k in self._keys if self._key_str(k) not in self._retired]

    def _candidate_keys(self) -> List[Any]:
        if not self._keys:
            raise ValueError(
                "没有可用的 API 密钥：请检查 global.yaml 中 "
                "ai_services.services.<服务>.api_keys[].key 是否已填写、enabled 是否为 true"
            )
        live = self._live_keys()
        if not live:
            raise ValueError(
                "所有 API 密钥均已失效：{}".format(
                    "; ".join(f"{n} ({r})" for n, r in self._retired.items())
                )
            )
        with self._lock:
            start = self._key_idx % len(live)
            self._key_idx = (self._key_idx + 1) % len(live)
        return live[start:] + live[:start]

    def retire_key(self, key_cfg: Any, reason: str = "鉴权失败") -> None:
        key = self._key_str(key_cfg)
        if not key or key in self._retired:
            return
        self._retired[key] = reason
        logger.warning(
            "已停用 API 密钥 %s（%s），剩余可用密钥 %d/%d",
            self._key_name(key_cfg), reason, len(self._live_keys()), len(self._keys),
        )

    def _next_key(self) -> str:
        """兼容旧接口：返回下一把存活密钥。"""
        return self._key_str(self._candidate_keys()[0])

    # ---------------- 对外接口 ----------------

    def chat(self, prompt: str, system: str = "") -> Optional[str]:
        """旧接口：成功返回文本，失败返回 None。不区分截断，新代码请用 complete()。"""
        result = self.complete(prompt, system=system)
        return result.text if result.ok else None

    def complete(
        self,
        prompt: str,
        system: str = "",
        *,
        max_tokens: Optional[int] = None,
        extra_body: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> ChatResult:
        """发送一次补全请求，带重试与截断检测。"""
        if not self._keys:
            return ChatResult(error="没有可用的 API 密钥：请检查 global.yaml 中 ai_services.services.<服务>.api_keys",
                              error_kind=ERR_CONFIG)

        max_tok = int(max_tokens or self._cfg.get("max_tokens", 2000))
        timeout = float(timeout or self._timeout)
        attempts = 0
        delay = 1.0
        last = ChatResult(error="未发出请求", error_kind=ERR_TRANSIENT)

        for round_no in range(self._max_retries + 1):
            try:
                keys = self._candidate_keys()
            except ValueError as exc:
                return ChatResult(error=str(exc), error_kind=ERR_AUTH, attempts=attempts)

            retry_after: Optional[float] = None
            for key_cfg in keys:
                attempts += 1
                self._limiter.acquire()
                try:
                    result = self._dispatch(self._key_str(key_cfg), prompt, system, max_tok, timeout, extra_body)
                    result.key_name = self._key_name(key_cfg)
                    result.attempts = attempts
                    self._report_usage(result)
                    return result
                except _HTTPStatusError as exc:
                    if exc.status in _FATAL_KEY_STATUS:
                        self.retire_key(key_cfg, f"HTTP {exc.status} 鉴权失败")
                        last = ChatResult(error=str(exc), error_kind=ERR_AUTH, attempts=attempts)
                        continue
                    if exc.status == 429:
                        logger.warning("密钥 %s 触发限流(429)，换下一把", self._key_name(key_cfg))
                        if exc.retry_after:
                            retry_after = max(retry_after or 0.0, exc.retry_after)
                        last = ChatResult(error=str(exc), error_kind=ERR_RATE_LIMIT, attempts=attempts)
                        continue
                    if exc.status in _TRANSIENT_STATUS:
                        last = ChatResult(error=str(exc), error_kind=ERR_TRANSIENT, attempts=attempts)
                        break  # 退避后整轮重试
                    # 其余 4xx：请求本身有问题，不重试
                    logger.error("AI 请求被拒 service=%s model=%s: %s", self.name, self._cfg.get("model"), exc)
                    return ChatResult(error=str(exc), error_kind=ERR_BAD_REQUEST, attempts=attempts)
                except (requests.Timeout, requests.ConnectionError) as exc:
                    last = ChatResult(error=f"{type(exc).__name__}: {exc}", error_kind=ERR_TRANSIENT, attempts=attempts)
                    break
                except ValueError as exc:  # 响应结构不认识
                    return ChatResult(error=str(exc), error_kind=ERR_RESPONSE, attempts=attempts)
            else:
                # 本轮所有密钥都试过了（都限流或都鉴权失败）
                if not self._live_keys():
                    return ChatResult(error=last.error, error_kind=ERR_AUTH, attempts=attempts)

            if round_no >= self._max_retries:
                break
            wait = retry_after if (last.error_kind == ERR_RATE_LIMIT and retry_after) else delay
            wait = min(wait, 60.0) * (1 + random.uniform(0, 0.25))
            logger.warning("AI 请求失败（%s），%.1f 秒后重试：%s", last.error_kind, wait, last.error[:200])
            self._sleep(wait)
            delay = min(delay * 2, 30.0)

        logger.error("AI 请求最终失败 service=%s model=%s: %s", self.name, self._cfg.get("model"), last.error[:300])
        return last

    # ---------------- 协议分派 ----------------

    def _protocol(self) -> str:
        base_url = str(self._cfg.get("base_url", ""))
        svc = self.name.lower()
        if svc == "claude" or "anthropic" in base_url or base_url.rstrip("/").endswith("/messages"):
            return "claude"
        if svc == "gemini" or "generativelanguage.googleapis.com" in base_url or "/gemini/" in base_url or ":generateContent" in base_url:
            return "gemini"
        return "openai"

    def _temperature(self) -> Optional[float]:
        t = self._cfg.get("temperature", 0.3)
        return None if t is None else float(t)

    def _post(self, url: str, headers: Dict[str, str], payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        resp = self._session.post(url, headers=headers, json=payload, timeout=timeout)
        if resp.status_code >= 400:
            raise _HTTPStatusError(resp.status_code, resp.text or "", _retry_after_seconds(resp))
        try:
            return resp.json()
        except ValueError as exc:
            raise ValueError(f"响应不是 JSON: {resp.text[:200]}") from exc

    def _dispatch(self, key, prompt, system, max_tok, timeout, extra_body) -> ChatResult:
        url = str(self._cfg.get("base_url", "")).strip()
        model = self._cfg.get("model", "")
        proto = self._protocol()
        temp = self._temperature()

        if proto == "claude":
            headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
            payload: Dict[str, Any] = {
                "model": model or "claude-3-haiku-20240307",
                "max_tokens": max_tok,
                "messages": [{"role": "user", "content": prompt}],
            }
            if system:
                payload["system"] = system
            if temp is not None:
                payload["temperature"] = temp
            payload.update(self._cfg.get("extra_body") or {})
            payload.update(extra_body or {})
            data = self._post(url, headers, payload, timeout)
            blocks = data.get("content")
            if not isinstance(blocks, list):
                raise ValueError("Claude 响应缺少 content")
            text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type", "text") == "text").strip()
            stop = str(data.get("stop_reason") or "")
            usage = data.get("usage") or {}
            return ChatResult(text=text, finish_reason=stop, truncated=stop == "max_tokens", model=str(data.get("model") or model),
                              usage={"input_tokens": int(usage.get("input_tokens") or 0),
                                     "output_tokens": int(usage.get("output_tokens") or 0)})

        if proto == "gemini":
            headers = {"Content-Type": "application/json"}
            if "generativelanguage.googleapis.com" in url and "key=" not in url:
                url = f"{url}{'&' if '?' in url else '?'}key={key}"
            else:
                headers["Authorization"] = f"Bearer {key}"
            gen: Dict[str, Any] = {"maxOutputTokens": max_tok}
            if temp is not None:
                gen["temperature"] = temp
            payload = {"contents": [{"role": "user", "parts": [{"text": f"{system}\n\n{prompt}" if system else prompt}]}],
                       "generationConfig": gen}
            payload.update(self._cfg.get("extra_body") or {})
            payload.update(extra_body or {})
            data = self._post(url, headers, payload, timeout)
            try:
                cand = data["candidates"][0]
                text = "".join(p.get("text", "") for p in cand["content"]["parts"] if not p.get("thought")).strip()
            except (KeyError, IndexError, TypeError, AttributeError) as exc:
                raise ValueError(f"Gemini 响应结构不认识: {str(data)[:200]}") from exc
            finish = str(cand.get("finishReason") or "")
            usage = data.get("usageMetadata") or {}
            return ChatResult(text=text, finish_reason=finish, truncated=finish == "MAX_TOKENS", model=model,
                              usage={"input_tokens": int(usage.get("promptTokenCount") or 0),
                                     "output_tokens": int(usage.get("candidatesTokenCount") or 0)})

        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        payload = {"model": model, "messages": messages, "max_tokens": max_tok}
        if temp is not None:
            payload["temperature"] = temp
        cfg_extra = self._cfg.get("extra_body")
        payload.update(_DEFAULT_EXTRA_BODY if cfg_extra is None else (cfg_extra or {}))
        payload.update(extra_body or {})
        data = self._post(url, headers, payload, timeout)
        try:
            choice = data["choices"][0]
            text = (choice["message"].get("content") or "").strip()
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ValueError(f"OpenAI 兼容响应结构不认识: {str(data)[:200]}") from exc
        finish = str(choice.get("finish_reason") or "")
        usage = data.get("usage") or {}
        return ChatResult(text=text, finish_reason=finish, truncated=finish == "length", model=str(data.get("model") or model),
                          usage={"input_tokens": int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0),
                                 "output_tokens": int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)})

    def _report_usage(self, result: ChatResult) -> None:
        if not self._usage_sink:
            return
        try:
            self._usage_sink({"service": self.name, "model": result.model, "key": result.key_name,
                              "finish_reason": result.finish_reason, **result.usage})
        except Exception:  # 计量回调出错不能影响主流程
            logger.exception("usage_sink 回调失败")
