"""Sliding-window rate limit for /ask (and /chat/ask), as pure ASGI middleware.

- Key: user.id from the JSON body when present, else the client IP (first hop of X-Forwarded-For on Cloud Run).
  It runs before identity checks, so unauthenticated requests are counted by IP before their 401.
- RATE_LIMIT_RPM (default 100) requests per 60 s; RATE_LIMIT_ENABLED=true|false.
- Over the limit: 429, Retry-After header, {"error": "rate_limited", "detail": "100 requests per minute", "retry_after": s}.
- Thread-safe (one lock), O(1) amortised per request (deque per key, expired timestamps popped from the left),
  memory bounded (idle keys swept; at most MAX_KEYS keys, oldest dropped first).
- In-memory: correct for one instance (Cloud Run max-instances 1). Several instances would need a shared store
  (Redis / Memorystore).
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
from collections import OrderedDict, deque

WINDOW_S = 60.0
MAX_KEYS = 50_000
LIMITED_PATHS = ("/ask", "/chat/ask")


class SlidingWindowLimiter:
    def __init__(self, limit: int, window: float = WINDOW_S, max_keys: int = MAX_KEYS, clock=time.monotonic):
        self.limit, self.window, self.max_keys, self.clock = limit, window, max_keys, clock
        self._hits: OrderedDict[str, deque] = OrderedDict()
        self._lock = threading.Lock()
        self._last_sweep = clock()

    def hit(self, key: str) -> tuple[bool, int]:
        """Record a request; return (allowed, retry_after_seconds)."""
        now = self.clock()
        with self._lock:
            q = self._hits.get(key)
            if q is None:
                q = self._hits[key] = deque()
            else:
                self._hits.move_to_end(key)  # most recently used last
            cutoff = now - self.window
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= self.limit:
                return False, max(1, math.ceil(q[0] + self.window - now))
            q.append(now)
            self._maybe_sweep(now)
            return True, 0

    def _maybe_sweep(self, now: float):
        if len(self._hits) > self.max_keys:
            while len(self._hits) > self.max_keys:
                self._hits.popitem(last=False)
        if now - self._last_sweep >= self.window:
            cutoff = now - self.window
            for k in [k for k, q in self._hits.items() if not q or q[-1] <= cutoff]:
                del self._hits[k]
            self._last_sweep = now

    def reset(self):
        with self._lock:
            self._hits.clear()

    def __len__(self):
        return len(self._hits)


def _enabled() -> bool:
    return os.environ.get("RATE_LIMIT_ENABLED", "true").strip().lower() not in ("false", "0", "no", "off")


def _rpm() -> int:
    try:
        return max(1, int(os.environ.get("RATE_LIMIT_RPM", "100")))
    except ValueError:
        return 100


limiter = SlidingWindowLimiter(_rpm())


def client_ip(scope) -> str:
    headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
    xff = headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    client = scope.get("client")
    return client[0] if client else "unknown"


class RateLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].rstrip("/") not in LIMITED_PATHS or not _enabled():
            return await self.app(scope, receive, send)
        # read the body once, then replay it to the app
        chunks, more = [], True
        while more:
            msg = await receive()
            if msg["type"] == "http.disconnect":
                return
            chunks.append(msg.get("body", b""))
            more = msg.get("more_body", False)
        body = b"".join(chunks)
        key = None
        try:
            uid = (json.loads(body or b"{}").get("user") or {}).get("id")
            if isinstance(uid, str) and uid.strip():
                key = "user:" + uid.strip()
        except (ValueError, AttributeError):
            pass
        key = key or "ip:" + client_ip(scope)
        if limiter.limit != _rpm():
            limiter.limit = _rpm()
        allowed, retry = limiter.hit(key)
        if not allowed:
            payload = json.dumps({"error": "rate_limited", "detail": f"{limiter.limit} requests per minute",
                                  "retry_after": retry}).encode()
            await send({"type": "http.response.start", "status": 429,
                        "headers": [(b"content-type", b"application/json"), (b"retry-after", str(retry).encode()),
                                    (b"content-length", str(len(payload)).encode())]})
            await send({"type": "http.response.body", "body": payload})
            return

        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)
