"""conversation_id -> last claim / policy mentioned, so "what about that one?" works. In-memory, per process."""
import threading
import time
from dataclasses import dataclass

TTL_S = 6 * 3600
MAX_CONVERSATIONS = 10_000


@dataclass
class Turn:
    user_id: str
    claim: str | None = None
    policy: str | None = None
    at: float = 0.0


_store: dict[str, Turn] = {}
_lock = threading.Lock()


def get(conversation_id: str | None, user_id: str) -> Turn | None:
    if not conversation_id:
        return None
    t = _store.get(conversation_id)
    if not t or t.user_id != user_id or time.time() - t.at > TTL_S:  # never leak context across users
        return None
    return t


def remember(conversation_id: str | None, user_id: str, claim: str | None = None, policy: str | None = None):
    if not conversation_id or not (claim or policy):
        return
    with _lock:
        prev = _store.get(conversation_id)
        if prev and prev.user_id == user_id:
            claim, policy = claim or prev.claim, policy or prev.policy
        _store[conversation_id] = Turn(user_id, claim, policy, time.time())
        if len(_store) > MAX_CONVERSATIONS:
            for k in sorted(_store, key=lambda k: _store[k].at)[: len(_store) - MAX_CONVERSATIONS]:
                _store.pop(k, None)


def clear():
    _store.clear()
