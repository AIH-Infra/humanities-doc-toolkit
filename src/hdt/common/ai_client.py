# -*- coding: utf-8 -*-
"""Unified AI client with rate limiting for HDT tools."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict, List, Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


logger = logging.getLogger(__name__)


class RateLimiter:
    """Token-bucket rate limiter for single-key multi-thread scenarios."""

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


class AIClient:
    """Unified AI client: Claude / Gemini / OpenAI-compatible."""

    def __init__(self, service_cfg: Dict[str, Any], rate_limit_rpm: int = 30):
        self._cfg = service_cfg
        self._keys: List[Dict[str, str]] = service_cfg.get("api_keys", [])
        self._key_idx = 0
        self._lock = threading.Lock()
        self._limiter = RateLimiter(rate_limit_rpm)
        self._session = self._build_session()

    def _build_session(self) -> requests.Session:
        s = requests.Session()
        retry = Retry(total=2, backoff_factor=0.5, status_forcelist=[429, 500, 502, 503])
        s.mount("https://", HTTPAdapter(max_retries=retry))
        s.mount("http://", HTTPAdapter(max_retries=retry))
        return s

    def _next_key(self) -> str:
        with self._lock:
            if not self._keys:
                raise ValueError("No API keys configured")
            key_cfg = self._keys[self._key_idx % len(self._keys)]
            self._key_idx += 1
            return key_cfg if isinstance(key_cfg, str) else key_cfg.get("key", "")

    def chat(self, prompt: str, system: str = "") -> Optional[str]:
        """Send prompt, return text content or None on failure."""
        self._limiter.acquire()
        api_key = self._next_key()
        base_url = self._cfg.get("base_url", "").strip()
        model = self._cfg.get("model", "")
        timeout = int(self._cfg.get("timeout", 60))
        max_tokens = int(self._cfg.get("max_tokens", 2000))
        temperature = float(self._cfg.get("temperature", 0.3))

        try:
            return self._dispatch(
                base_url, api_key, model, prompt, system,
                max_tokens, temperature, timeout,
            )
        except Exception as exc:
            logger.exception(
                "AI request failed for service=%s model=%s url=%s: %s",
                self._cfg.get("name", ""),
                model,
                base_url,
                exc,
            )
            return None

    def _dispatch(
        self, base_url, api_key, model, prompt, system,
        max_tokens, temperature, timeout,
    ) -> Optional[str]:
        svc = self._cfg.get("name", "").lower()

        # Branch 1: Claude
        if svc == "claude" or "anthropic" in base_url:
            return self._call_claude(
                base_url, api_key, model, prompt, system,
                max_tokens, temperature, timeout,
            )
        # Branch 2: Gemini
        if svc == "gemini" or "generativelanguage.googleapis.com" in base_url or "/gemini/" in base_url:
            return self._call_gemini(
                base_url, api_key, prompt, system,
                max_tokens, temperature, timeout,
            )
        # Branch 3: OpenAI-compatible (default)
        return self._call_openai(
            base_url, api_key, model, prompt, system,
            max_tokens, temperature, timeout,
        )

    def _call_claude(self, url, key, model, prompt, system, max_tok, temp, timeout):
        headers = {
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload = {
            "model": model or "claude-3-haiku-20240307",
            "max_tokens": max_tok,
            "temperature": temp,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            payload["system"] = system
        resp = self._session.post(url, headers=headers, json=payload, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data.get("content"), list) and data["content"]:
            return data["content"][0].get("text", "").strip()
        return None

    def _call_gemini(self, url, key, prompt, system, max_tok, temp, timeout):
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        parts = []
        if system:
            parts.append({"text": f"{system}\n\n{prompt}"})
        else:
            parts.append({"text": prompt})
        payload = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": temp, "maxOutputTokens": max_tok},
        }
        resp = self._session.post(url, headers=headers, json=payload, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        try:
            return data["candidates"][0]["content"]["parts"][0]["text"].strip()
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            logger.error("Unexpected Gemini response shape from %s: %s", url, data)
            raise ValueError("Unexpected Gemini response shape") from exc

    def _call_openai(self, url, key, model, prompt, system, max_tok, temp, timeout):
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        payload = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tok,
            "temperature": temp,
        }
        resp = self._session.post(url, headers=headers, json=payload, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"].strip()
