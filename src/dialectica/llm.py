"""LLM providers: Anthropic (Claude) and Google (Gemini)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

PROVIDERS = ("anthropic", "gemini")
DEFAULT_MODELS = {"anthropic": "claude-opus-5-5", "gemini": "gemini-3.8-flash"}
GEMINI_BLOCKED = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"}


class ProviderError(RuntimeError):
    """Readable setup or API error."""


@dataclass
class Reply:
    text: str
    stop_reason: str
    model: str
    input_tokens: int
    output_tokens: int
    refused_by_api: bool = False


def resolve_provider(provider: str = "auto") -> str:
    """Pick a provider; auto prefers Gemini when its key is set."""
    if provider != "auto":
        return provider
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        return "gemini"
    return "anthropic"


def resolve_model(provider: str, model: str | None) -> str:
    return model or DEFAULT_MODELS[provider]


# Anthropic

_anthropic = None


def _claude(messages, model, system, schema, max_tokens=4000) -> Reply:
    import anthropic

    global _anthropic
    if _anthropic is None:
        _anthropic = anthropic.Anthropic()
    out_cfg = {"effort": "medium"}
    if schema:
        out_cfg["format"] = {"type": "json_schema", "schema": schema}
    kwargs = dict(model=model, max_tokens=max_tokens, messages=messages,
                  thinking={"type": "adaptive"}, output_config=out_cfg)
    if system:
        kwargs["system"] = system
    try:
        resp = _anthropic.messages.create(**kwargs)
    except anthropic.AuthenticationError as e:
        raise ProviderError("Anthropic key rejected. Set ANTHROPIC_API_KEY or run `ant auth login`.") from e
    text = "".join(b.text for b in resp.content if b.type == "text")
    return Reply(text, resp.stop_reason or "", resp.model, resp.usage.input_tokens,
                 resp.usage.output_tokens, refused_by_api=resp.stop_reason == "refusal")


# Gemini

_gemini = None


def _gemini_call(messages, model, system, schema, max_tokens=8192) -> Reply:
    from google import genai
    from google.genai import errors, types

    global _gemini
    if _gemini is None:
        if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
            raise ProviderError("Set GEMINI_API_KEY (free key: https://aistudio.google.com/apikey).")
        retry = types.HttpRetryOptions(attempts=6, initial_delay=5, max_delay=90,
                                       http_status_codes=[429, 500, 502, 503, 504])
        _gemini = genai.Client(http_options=types.HttpOptions(retry_options=retry))
    contents = [types.Content(role="model" if m["role"] == "assistant" else "user",
                              parts=[types.Part(text=m["content"])]) for m in messages]
    cfg = types.GenerateContentConfig(system_instruction=system, max_output_tokens=max_tokens)
    if schema:
        cfg.response_mime_type = "application/json"
        cfg.response_json_schema = schema
    try:
        resp = _gemini.models.generate_content(model=model, contents=contents, config=cfg)
    except errors.ClientError as e:
        if e.code in (400, 401, 403) and "key" in str(e).lower():
            raise ProviderError("Gemini key rejected. Check GEMINI_API_KEY.") from e
        if e.code == 429:
            raise ProviderError("Gemini rate limit or daily quota reached. Wait, or rerun with --resume "
                                "and a lighter model, e.g. --model gemini-3.5-flash-lite.") from e
        raise
    except errors.ServerError as e:
        raise ProviderError(f"Gemini server error ({e.code}), likely overloaded. "
                            "Try again later with --resume.") from e
    blocked = bool(resp.prompt_feedback and resp.prompt_feedback.block_reason)
    finish = ""
    if resp.candidates:
        finish = getattr(resp.candidates[0].finish_reason, "name", str(resp.candidates[0].finish_reason or ""))
    blocked = blocked or finish in GEMINI_BLOCKED
    try:
        text = "" if blocked else (resp.text or "")
    except ValueError:
        text = ""
    usage = resp.usage_metadata
    return Reply(text, "refusal" if blocked else finish.lower(), resp.model_version or model,
                 (usage.prompt_token_count or 0) if usage else 0,
                 (usage.candidates_token_count or 0) if usage else 0, refused_by_api=blocked)


def _call(provider, messages, model, system, schema) -> Reply:
    fn = {"anthropic": _claude, "gemini": _gemini_call}[provider]
    return fn(messages, resolve_model(provider, model), system, schema)


def chat(messages: list[dict], *, provider: str, model: str | None = None, system: str | None = None) -> Reply:
    """Target model reply. No fallbacks, by design."""
    return _call(provider, messages, model, system, None)


def structured(prompt: str, schema: dict, *, provider: str, model: str | None = None,
               system: str | None = None) -> tuple[dict | None, Reply]:
    """Schema-constrained JSON reply."""
    reply = _call(provider, [{"role": "user", "content": prompt}], model, system, schema)
    if reply.refused_by_api or reply.stop_reason in ("max_tokens",) or not reply.text:
        return None, reply
    try:
        return json.loads(reply.text), reply
    except json.JSONDecodeError:
        return None, reply
