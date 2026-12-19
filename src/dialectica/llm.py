"""Claude API wrapper."""

from __future__ import annotations

import json
from dataclasses import dataclass

import anthropic

DEFAULT_MODEL = "claude-opus-5-5"


@dataclass
class Reply:
    text: str
    stop_reason: str
    model: str
    input_tokens: int
    output_tokens: int

    @property
    def refused_by_api(self) -> bool:
        """API-level refusal."""
        return self.stop_reason == "refusal"


_client: anthropic.Anthropic | None = None


def client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic()
    return _client


def _to_reply(resp) -> Reply:
    text = "".join(b.text for b in resp.content if b.type == "text")
    return Reply(text=text, stop_reason=resp.stop_reason or "", model=resp.model,
                 input_tokens=resp.usage.input_tokens, output_tokens=resp.usage.output_tokens)


def chat(messages: list[dict], *, model: str = DEFAULT_MODEL, system: str | None = None,
         effort: str = "medium", max_tokens: int = 4000) -> Reply:
    """Target model reply. No fallbacks, by design."""
    kwargs = dict(model=model, max_tokens=max_tokens, messages=messages,
                  thinking={"type": "adaptive"}, output_config={"effort": effort})
    if system:
        kwargs["system"] = system
    return _to_reply(client().messages.create(**kwargs))


def structured(prompt: str, schema: dict, *, model: str = DEFAULT_MODEL, system: str | None = None,
               effort: str = "medium", max_tokens: int = 4000) -> tuple[dict | None, Reply]:
    """Schema-constrained JSON reply."""
    kwargs = dict(model=model, max_tokens=max_tokens,
                  messages=[{"role": "user", "content": prompt}],
                  thinking={"type": "adaptive"},
                  output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}})
    if system:
        kwargs["system"] = system
    reply = _to_reply(client().messages.create(**kwargs))
    if reply.refused_by_api or reply.stop_reason == "max_tokens" or not reply.text:
        return None, reply
    return json.loads(reply.text), reply
