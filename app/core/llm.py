"""Free open-weight model chain with per-call timeout, a short cooldown on rate-limited providers and an in-memory cache.

LLM_CHAIN (optional) overrides the default: comma-separated "base_url|model|KEY_ENV_NAME".
An entry whose key variable is empty is skipped. If every provider fails, complete() returns (None, None)
and the caller uses a template answer.
"""
import hashlib
import logging
import os
import threading
import time

from openai import OpenAI
from langsmith.wrappers import wrap_openai

import app.core.config  # noqa: F401  loads app/.env

log = logging.getLogger("lanesure.llm")

DEFAULT_CHAIN = ",".join([
    # Claude first: on the scenario set the free models let the manual override the wording (F2) and Groq's free
    # tier rate-limits mid-run. Groq and OpenRouter stay as free fallbacks; LLM_CHAIN overrides the order.
    "anthropic|" + os.environ.get("CLAUDE_MODEL", "claude-opus-5-5") + "|ANTHROPIC_API_KEY",
    "https://api.groq.com/openai/v1|" + os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b") + "|GROQ_API_KEY",
    "https://openrouter.ai/api/v1|nvidia/nemotron-3.5-lightning:free|OPENROUTER_API_KEY",
    "https://openrouter.ai/api/v1|google/gemma-4-31b-it:free|OPENROUTER_API_KEY",
    "https://openrouter.ai/api/v1|nvidia/nemotron-3.5-super-vl:free|OPENROUTER_API_KEY",
])
TIMEOUT_S = float(os.environ.get("LLM_TIMEOUT_S", 8))
COOLDOWN_S = 60
DAILY_CAP_COOLDOWN_S = 30 * 60

_cache: dict[str, tuple[str, str]] = {}
_cooldown: dict[str, float] = {}
_lock = threading.Lock()


def chain() -> list[tuple[str, str, str]]:
    raw = os.environ.get("LLM_CHAIN") or DEFAULT_CHAIN
    return [tuple(e.strip().split("|")) for e in raw.split(",") if e.count("|") == 2]


def available() -> bool:
    return any(k == "NONE" or os.environ.get(k) for _, _, k in chain())


def complete(system: str, user: str, max_tokens: int = 600, json_mode: bool = False) -> tuple[str | None, str | None]:
    """Return (text, provider_label). Deterministic (temperature 0) and cached by prompt."""
    if os.environ.get("LLM_DISABLED"):
        return None, None
    key = hashlib.sha256(f"{json_mode}|{system}\x00{user}".encode()).hexdigest()
    if key in _cache:
        text, prov = _cache[key]
        return text, prov + " (cache)"
    for base_url, model, key_env in chain():
        api_key = os.environ.get(key_env, "") if key_env != "NONE" else "none"
        if not api_key:
            continue
        label = f"anthropic:{model}" if base_url == "anthropic" else f"{base_url.split('//')[1].split('/')[0]}:{model}"
        if _cooldown.get(label, 0) > time.time() or _cooldown.get(key_env, 0) > time.time():
            continue
        try:
            if base_url == "anthropic":
                from app.core import llm_claude
                text = llm_claude.complete(system, user, max_tokens=max_tokens, json_mode=json_mode, model_id=model)
                if not text:
                    raise ValueError("empty completion or refusal")
                with _lock:
                    _cache[key] = (text, label)
                return text, label
            client = wrap_openai(OpenAI(base_url=base_url, api_key=api_key, timeout=TIMEOUT_S, max_retries=0))
            kwargs = dict(model=model, temperature=0, max_tokens=max_tokens,
                          messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
            if json_mode:
                kwargs["response_format"] = {"type": "json_object"}
            if "openrouter.ai" in base_url:  # reasoning models otherwise spend the token budget thinking
                kwargs["extra_body"] = {"reasoning": {"enabled": False}}
            out = client.chat.completions.create(**kwargs)
            text = (out.choices[0].message.content or "").strip()
            if not text:
                raise ValueError("empty completion")
            with _lock:
                _cache[key] = (text, label)
            return text, label
        except Exception as e:  # rate limit, timeout, bad JSON mode support: move to the next provider
            msg = f"{type(e).__name__}: {str(e)[:120]}"
            log.warning(f"llm provider failed {label}: {msg}")
            if "per-day" in msg or "per day" in msg.lower():  # daily cap is per key: skip every model on it
                _cooldown[key_env] = time.time() + DAILY_CAP_COOLDOWN_S
            elif "429" in msg or "rate" in msg.lower() or isinstance(e, TimeoutError) or "Timeout" in type(e).__name__:
                _cooldown[label] = time.time() + COOLDOWN_S
    return None, None
