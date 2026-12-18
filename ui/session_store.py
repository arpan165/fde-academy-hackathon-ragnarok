"""Optional Redis-backed chat-history storage for the Streamlit UI."""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any

CHAT_TTL_SECONDS = int(os.getenv("CHAT_TTL_SECONDS", "604800"))
_LOCAL: dict[str, Any] = {}


def _client():
    url = os.getenv("REDIS_URL", "").strip()
    if not url:
        return None
    try:
        import redis
        client = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=2)
        client.ping()
        return client
    except Exception:
        return None


def storage_mode() -> str:
    return "Redis" if _client() is not None else "in-memory fallback"


def owner_key(user_id: str, email: str) -> str:
    return hashlib.sha256(f"{user_id}:{email.strip().lower()}".encode()).hexdigest()[:32]


def _key(user_key: str, conversation_id: str) -> str:
    return f"lanesure:chat:{user_key}:{conversation_id}"


def _active_key(user_key: str) -> str:
    return f"lanesure:active:{user_key}"


def load_active_conversation(user_key: str) -> str | None:
    key = _active_key(user_key)
    client = _client()
    if client is None:
        return _LOCAL.get(key)
    try:
        return client.get(key)
    except Exception:
        return None


def save_active_conversation(user_key: str, conversation_id: str) -> None:
    key = _active_key(user_key)
    client = _client()
    if client is None:
        _LOCAL[key] = conversation_id
        return
    try:
        client.setex(key, CHAT_TTL_SECONDS, conversation_id)
    except Exception:
        pass


def load_messages(user_key: str, conversation_id: str) -> list[dict[str, Any]]:
    key = _key(user_key, conversation_id)
    client = _client()
    if client is None:
        return list(_LOCAL.get(key, []))
    try:
        value = client.get(key)
        return json.loads(value) if value else []
    except Exception:
        return []


def save_messages(user_key: str, conversation_id: str, messages: list[dict[str, Any]]) -> None:
    key = _key(user_key, conversation_id)
    client = _client()
    safe_messages = messages[-100:]
    if client is None:
        _LOCAL[key] = list(safe_messages)
        return
    try:
        client.setex(key, CHAT_TTL_SECONDS, json.dumps(safe_messages, ensure_ascii=False))
    except Exception:
        pass
