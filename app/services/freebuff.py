"""Server-side client for the Freebuff Developer API (OpenAI-compatible Chat Completions).

Configuration comes only from FREEBUFF_API_KEY and FREEBUFF_BASE_URL (environment or .env).
Never import this module from browser code and never reuse OPENAI_API_KEY.

Only chat completions are supported by the API: text messages (system/user/assistant/tool),
optional tools/tool_choice, streaming (stream_options.include_usage), temperature, top_p,
max_tokens/max_completion_tokens, stop, frequency_penalty, presence_penalty and seed.
Images, audio, embeddings and the Responses API are not available.
"""
from __future__ import annotations

import os
from typing import Any

from openai import AsyncOpenAI
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_BASE_URL = "https://freebuff.com/api/v1/paid"
DEFAULT_MODEL = "deepseek-v4.1-flash"
KEY_ENV = "FREEBUFF_API_KEY"
BASE_URL_ENV = "FREEBUFF_BASE_URL"


class FreebuffConfigError(RuntimeError):
    """Raised when FREEBUFF_API_KEY is missing."""


class _Config(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    api_key: SecretStr = Field(default=SecretStr(""), alias=KEY_ENV)
    base_url: str = Field(default=DEFAULT_BASE_URL, alias=BASE_URL_ENV)


def config() -> tuple[str, str]:
    """Return (base_url, api_key) from FREEBUFF_BASE_URL / FREEBUFF_API_KEY."""
    cfg = _Config()
    key = (os.environ.get(KEY_ENV) or cfg.api_key.get_secret_value() or "").strip()
    base = (os.environ.get(BASE_URL_ENV) or cfg.base_url or DEFAULT_BASE_URL).strip().rstrip("/")
    if not key:
        raise FreebuffConfigError(f"{KEY_ENV} is not set. Add it to .env.")
    return base, key


def make_client() -> AsyncOpenAI:
    """Async OpenAI SDK client pointed explicitly at the Freebuff base URL and key."""
    base, key = config()
    return AsyncOpenAI(api_key=key, base_url=base, max_retries=2)


# Request parameters accepted by the API. Unknown fields are rejected with HTTP 400,
# so request builders only forward keys explicitly present here.
ALLOWED_PARAMS = (
    "temperature", "top_p", "max_tokens", "max_completion_tokens", "stop",
    "frequency_penalty", "presence_penalty", "seed", "tools", "tool_choice",
    "stream", "stream_options",
)


def build_kwargs(model: str, **params: Any) -> dict[str, Any]:
    unknown = set(params) - set(ALLOWED_PARAMS)
    if unknown:
        raise ValueError("Unsupported chat completion parameter(s): " + ", ".join(sorted(unknown)))
    out: dict[str, Any] = {"model": model or DEFAULT_MODEL}
    for name in ALLOWED_PARAMS:
        value = params.get(name)
        if value is not None:
            out[name] = value
    return out


async def chat_completion(messages: list[dict[str, Any]], *, model: str = DEFAULT_MODEL, **params: Any):
    """Create one chat completion. Errors keep OpenAI's shape and hint (401 key, 402 balance, 429 rate limit)."""
    kwargs = build_kwargs(model, **params)
    client = make_client()
    try:
        return await client.chat.completions.create(messages=messages, **kwargs)
    finally:
        await client.close()


async def reply_text(messages: list[dict[str, Any]], *, model: str = DEFAULT_MODEL, **params: Any) -> str:
    """Convenience: return the assistant text of a non-streamed chat completion."""
    response = await chat_completion(messages, model=model, **params)
    return (response.choices[0].message.content or "").strip() if response.choices else ""
