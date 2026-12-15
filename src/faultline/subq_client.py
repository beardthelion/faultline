"""Streaming client for SubQ's OpenAI-compatible chat completions endpoint."""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from urllib.parse import urlparse

import httpx

PRICE_INPUT = 0.10
PRICE_CACHED = 0.01
PRICE_OUTPUT = 0.50
DEFAULT_BASE_URL = "https://api.subq.ai/v1"
DEFAULT_MODEL = "subq-savant-1.4"


@dataclass
class Telemetry:
    model: str = ""
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    ttft_s: float = 0.0
    total_s: float = 0.0
    cost_usd: float = 0.0
    finish_reason: str | None = None
    attempts: int = 0
    usage_reported: bool = False

    def finalize(self) -> None:
        uncached = max(0, self.prompt_tokens - self.cached_tokens)
        self.cost_usd = round((uncached * PRICE_INPUT + self.cached_tokens * PRICE_CACHED
                               + self.completion_tokens * PRICE_OUTPUT) / 1_000_000, 5)

    def to_dict(self) -> dict:
        return asdict(self)


class SubqError(RuntimeError):
    """The SubQ call failed or returned nothing usable."""


def check_base_url(base_url: str) -> None:
    """The bearer token and the whole bundle go to this URL, so refuse plain http off localhost."""
    parsed = urlparse(base_url)
    local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
        raise SubqError(f"SUBQ_BASE_URL must be https (got {base_url!r})")


def _warn(msg: str) -> None:
    print(f"warning: {msg}", file=sys.stderr, flush=True)


MAX_ATTEMPTS = 3


def _retry_delay(resp: httpx.Response, attempt: int) -> float:
    header = resp.headers.get("retry-after")
    if header:
        try:
            return min(300.0, max(1.0, float(header)))
        except ValueError:
            pass
    # A 429 here is usually the per-minute input-token limit, so a short wait just fails again.
    return 60.0 * attempt


def chat(system: str, user: str, *, progress: bool = True, transport: httpx.BaseTransport | None = None,
         max_tokens: int | None = None, on_progress: Callable[[dict], None] | None = None) -> tuple[str, Telemetry]:
    """Streams one completion. on_progress gets small status dicts (never the key or the prompt)."""
    api_key = os.environ.get("SUBQ_API_KEY")
    if not api_key:
        raise SubqError("SUBQ_API_KEY is not set")
    base_url = os.environ.get("SUBQ_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
    check_base_url(base_url)
    model = os.environ.get("SUBQ_MODEL", DEFAULT_MODEL)
    body: dict = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if max_tokens:
        body["max_tokens"] = max_tokens

    tel = Telemetry(model=model)
    start = time.perf_counter()
    last_tick = 0.0
    events = 0

    def emit(phase: str, **extra) -> None:
        if on_progress:
            on_progress({"phase": phase, "elapsed_s": round(time.perf_counter() - start, 1), "ttft_s": tel.ttft_s or None,
                         "attempt": tel.attempts, "output_chars": sum(len(x) for x in parts), "reasoning_chars": reasoning_chars,
                         "stream_events": events, **extra})

    parts: list[str] = []
    reasoning_chars = 0
    emit("sending")
    saw_done = False
    timeout = httpx.Timeout(2400.0, connect=30.0)
    with httpx.Client(timeout=timeout, transport=transport) as client:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            tel.attempts = attempt
            parts.clear()
            first = False
            try:
                with client.stream("POST", f"{base_url}/chat/completions",
                                   headers={"Authorization": f"Bearer {api_key}"}, json=body) as resp:
                    if resp.status_code >= 400:
                        detail = resp.read().decode("utf-8", errors="replace")
                        if (resp.status_code == 429 or resp.status_code >= 500) and attempt < MAX_ATTEMPTS:
                            delay = _retry_delay(resp, attempt)
                            _warn(f"SubQ HTTP {resp.status_code}, retrying in {delay:.0f}s: {detail[:200]}")
                            emit("retrying", status=resp.status_code, wait_s=delay)
                            time.sleep(delay)
                            continue
                        raise SubqError(f"SubQ HTTP {resp.status_code}: {detail[:500]}")
                    emit("waiting")
                    for line in resp.iter_lines():
                        if not line.startswith("data: "):
                            continue
                        events += 1
                        now = time.perf_counter()
                        if now - last_tick > 0.5:
                            last_tick = now
                            emit("streaming" if tel.ttft_s else "waiting")
                        data = line[6:].strip()
                        if data == "[DONE]":
                            saw_done = True
                            break
                        try:
                            chunk = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        if chunk.get("error"):
                            raise SubqError(f"SubQ stream error: {json.dumps(chunk['error'])[:500]}")
                        usage = chunk.get("usage")
                        if usage:
                            tel.usage_reported = True
                            tel.prompt_tokens = usage.get("prompt_tokens", 0) or 0
                            tel.completion_tokens = usage.get("completion_tokens", 0) or 0
                            tel.cached_tokens = (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0
                        for choice in chunk.get("choices") or []:
                            tel.finish_reason = choice.get("finish_reason") or tel.finish_reason
                            delta = choice.get("delta") or {}
                            if not first and (delta.get("reasoning") or delta.get("reasoning_content") or delta.get("content")):
                                tel.ttft_s = round(time.perf_counter() - start, 1)
                                first = True
                                if progress:
                                    print(f"  first token after {tel.ttft_s:.1f}s", file=sys.stderr, flush=True)
                                emit("streaming")
                            if delta.get("content"):
                                parts.append(delta["content"])
                            reasoning_chars += len(delta.get("reasoning") or delta.get("reasoning_content") or "")
            except httpx.TransportError as exc:
                if attempt < MAX_ATTEMPTS:
                    _warn(f"transport error ({exc.__class__.__name__}), retrying in 30s")
                    time.sleep(30)
                    continue
                raise SubqError(f"SubQ transport error: {exc}") from None
            if not saw_done and not parts and not tel.usage_reported and attempt < MAX_ATTEMPTS:
                _warn("stream closed before any answer, [DONE] or usage; retrying in 30s")
                emit("retrying", reason="stream closed early", wait_s=30)
                time.sleep(30)
                continue
            break

    tel.total_s = round(time.perf_counter() - start, 1)
    tel.finalize()
    emit("done", prompt_tokens=tel.prompt_tokens, cached_tokens=tel.cached_tokens, completion_tokens=tel.completion_tokens,
         cost_usd=tel.cost_usd, total_s=tel.total_s)
    answer = "".join(parts)
    if not answer.strip():
        raise SubqError(f"SubQ returned no answer text (finish_reason={tel.finish_reason!r})")
    if tel.finish_reason == "length":
        _warn("answer was cut off at the output limit")
    if not tel.usage_reported:
        _warn("SubQ sent no usage block; token counts and cost are zero, not measured")
    elif not saw_done:
        _warn("stream ended without [DONE]; the answer may be incomplete")
    return answer, tel
