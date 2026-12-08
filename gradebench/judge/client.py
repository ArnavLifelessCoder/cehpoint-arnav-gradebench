"""Minimal client for any OpenAI-compatible /chat/completions endpoint.

Works with Gemini (https://generativelanguage.googleapis.com/v1beta/openai),
Groq (https://api.groq.com/openai/v1), OpenRouter, Ollama (http://localhost:11434/v1)
and vLLM.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import httpx

log = logging.getLogger(__name__)

RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


class JudgeError(Exception):
    """fatal=True means retrying will not help (bad key, wrong model name, missing config)."""

    def __init__(self, message: str, *, fatal: bool = False):
        super().__init__(message)
        self.fatal = fatal


@dataclass
class ChatReply:
    text: str
    latency_ms: int


class ChatClient:
    def __init__(self, base_url: str, api_key: str, model: str, *, rpm: int = 15,
                 timeout_s: float = 60.0, max_attempts: int = 4, transport: httpx.BaseTransport | None = None,
                 sleep=time.sleep):  # noqa: ANN001
        if not base_url or not model:
            raise JudgeError("Set JUDGE_BASE_URL and JUDGE_MODEL (see README, 'Configure the judge').", fatal=True)
        self.model = model
        self.max_attempts = max_attempts
        self._min_interval = 60.0 / rpm if rpm > 0 else 0.0
        self._last_call = 0.0
        self._sleep = sleep
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = httpx.Client(base_url=base_url, headers=headers, timeout=timeout_s, transport=transport)

    def close(self) -> None:
        self._http.close()

    def _throttle(self) -> None:
        wait = self._min_interval - (time.monotonic() - self._last_call)
        if wait > 0:
            self._sleep(wait)
        self._last_call = time.monotonic()

    def chat(self, system: str, user: str, temperature: float) -> ChatReply:
        payload = {
            "model": self.model,
            "temperature": temperature,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        last_error = "no attempt made"
        for attempt in range(1, self.max_attempts + 1):
            self._throttle()
            start = time.monotonic()
            try:
                resp = self._http.post("/chat/completions", json=payload)
            except httpx.HTTPError as exc:
                last_error = f"network error: {exc}"
                retry_after = None
            else:
                latency = int((time.monotonic() - start) * 1000)
                if resp.status_code == 200:
                    try:
                        text = resp.json()["choices"][0]["message"]["content"] or ""
                    except (ValueError, KeyError, IndexError, TypeError) as exc:
                        raise JudgeError(f"Unexpected response shape: {exc}; body starts {resp.text[:200]!r}") from exc
                    return ChatReply(text=text, latency_ms=latency)
                last_error = f"HTTP {resp.status_code}: {resp.text[:300]}"
                if resp.status_code not in RETRY_STATUS:
                    # 400/401/403/404 will not fix themselves; fail fast with the API's message.
                    raise JudgeError(last_error, fatal=True)
                retry_after = resp.headers.get("retry-after")
            if attempt < self.max_attempts:
                delay = float(retry_after) if retry_after and retry_after.isdigit() else 2.0 * 2 ** (attempt - 1)
                log.warning("Judge call failed (%s), attempt %d/%d, retrying in %.0fs",
                            last_error, attempt, self.max_attempts, delay)
                self._sleep(delay)
        raise JudgeError(f"Gave up after {self.max_attempts} attempts: {last_error}")
