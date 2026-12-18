"""Claude provider for the LLM chain, via the official Anthropic SDK.

Env:
  ANTHROPIC_API_KEY   Claude API key (required to enable this provider)
  CLAUDE_MODEL        default claude-opus-5-5
  LANESURE_CLAUDE_EFFORT       default low (short grounded answers; keeps replies well inside the 60 s budget)
  CLAUDE_TIMEOUT_S    default 25

Server-side refusal fallback is on ("fallbacks": "default"): if the model declines, the API re-runs the request on
a fallback model inside the same call. Errors are raised to the caller (llm.complete), which moves on to the next
provider or the template answer.
"""
from __future__ import annotations

import os

import anthropic
from langsmith import traceable

import app.core.config  # noqa: F401  loads app/.env

_client: anthropic.Anthropic | None = None


def model() -> str:
    return os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(timeout=float(os.environ.get("CLAUDE_TIMEOUT_S", 25)), max_retries=1)
    return _client


@traceable(name="lanesure.anthropic.complete", run_type="llm")
def complete(system: str, user: str, max_tokens: int = 600, json_mode: bool = False, model_id: str | None = None) -> str:
    """Return the text of Claude's reply. Raises anthropic errors; returns '' on refusal or no text."""
    if json_mode:
        system = system + "\nReply with the JSON object only, no other text."
    response = _get_client().beta.messages.create(
        model=model_id or model(),
        # thinking runs adaptively on this model; leave room for it on top of the visible answer
        max_tokens=max(max_tokens, 4000),
        system=system,
        messages=[{"role": "user", "content": user}],
        output_config={"effort": os.environ.get("LANESURE_CLAUDE_EFFORT", "low")},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if response.stop_reason == "refusal":
        return ""
    return "".join(b.text for b in response.content if b.type == "text").strip()


def describe_image(image_bytes: bytes, media_type: str, prompt: str, model_id: str | None = None) -> str:
    """Vision: transcribe an image (offline extraction only)."""
    import base64
    response = _get_client().with_options(timeout=120.0).beta.messages.create(
        model=model_id or model(),
        max_tokens=8000,
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                         "data": base64.standard_b64encode(image_bytes).decode("utf-8")}},
            {"type": "text", "text": prompt},
        ]}],
        output_config={"effort": "high"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if response.stop_reason == "refusal":
        return ""
    return "".join(b.text for b in response.content if b.type == "text").strip()
