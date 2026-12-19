"""Serves the Streamlit UI (ui/streamlit_app.py) at /ui on the same port as the API.

Cloud Run exposes one port, so the API process starts Streamlit as a child process on 127.0.0.1:UI_PORT with
baseUrlPath=ui and reverse-proxies /ui/* to it: plain HTTP for the page, static files and the voice component, and a
WebSocket bridge for /ui/_stcore/stream (Streamlit's live session). The UI calls POST /ask on this same process over
loopback, so identity, authorisation, rate limiting and redaction stay in the API.

UI_ENABLED=false turns it off (tests do this). UI_PORT defaults to 8501.
"""
from __future__ import annotations

import asyncio
import atexit
import logging
import os
import subprocess
import sys
from pathlib import Path

import httpx
from fastapi import APIRouter, Request, WebSocket
from fastapi.responses import RedirectResponse, Response

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
UI_SCRIPT = ROOT / "ui" / "streamlit_app.py"
BASE_PATH = "ui"
# Headers that describe one hop, not the message; never copied across the proxy.
HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
              "transfer-encoding", "upgrade", "host", "content-length", "content-encoding"}

router = APIRouter(include_in_schema=False)
_proc: subprocess.Popen | None = None
_client: httpx.AsyncClient | None = None


def enabled() -> bool:
    return os.environ.get("UI_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off") and UI_SCRIPT.exists()


def _port() -> int:
    return int(os.environ.get("UI_PORT", "8501"))


def _upstream() -> str:
    return f"127.0.0.1:{_port()}"


def start() -> None:
    """Start Streamlit in the background (idempotent). It takes a few seconds; /ui returns 503 until it answers."""
    global _proc
    if not enabled() or (_proc is not None and _proc.poll() is None):
        return
    env = dict(os.environ)
    env.setdefault("ASK_API_URL", f"http://127.0.0.1:{os.environ.get('PORT', '8000')}/ask")
    cmd = [sys.executable, "-m", "streamlit", "run", str(UI_SCRIPT),
           "--server.address", "127.0.0.1", "--server.port", str(_port()),
           "--server.baseUrlPath", BASE_PATH, "--server.headless", "true",
           # Only reachable through this proxy on loopback; the proxy rewrites Host/Origin, so Streamlit's own
           # origin and XSRF checks would reject every browser request. The UI has no uploads.
           "--server.enableCORS", "false", "--server.enableXsrfProtection", "false",
           "--browser.gatherUsageStats", "false", "--server.fileWatcherType", "none"]
    _proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env)
    atexit.register(stop)
    log.info('{"event": "ui_started", "pid": %d, "port": %d}', _proc.pid, _port())


def stop() -> None:
    global _proc
    if _proc is not None and _proc.poll() is None:
        _proc.terminate()
        try:
            _proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _proc.kill()
    _proc = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=2.0))
    return _client


def _unavailable() -> Response:
    return Response("The UI is starting; refresh in a few seconds.", status_code=503,
                    headers={"Retry-After": "3", "Cache-Control": "no-store"})


@router.get("/ui")
def ui_root() -> RedirectResponse:
    return RedirectResponse("/ui/", status_code=307)


@router.api_route("/ui/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "DELETE", "OPTIONS"])
async def ui_http(path: str, request: Request) -> Response:
    if not enabled():
        return Response("UI disabled", status_code=404)
    url = f"http://{_upstream()}/{BASE_PATH}/{path}"
    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_BY_HOP}
    try:
        upstream = await _http().request(request.method, url, params=request.query_params,
                                         headers=headers, content=await request.body())
    except httpx.HTTPError:
        return _unavailable()
    out = {k: v for k, v in upstream.headers.multi_items() if k.lower() not in HOP_BY_HOP and k.lower() != "set-cookie"}
    resp = Response(upstream.content, status_code=upstream.status_code, headers=out)
    for cookie in upstream.headers.get_list("set-cookie"):
        resp.headers.append("set-cookie", cookie)
    return resp


@router.websocket("/ui/_stcore/stream")
async def ui_ws(ws: WebSocket) -> None:
    """Bridge the browser's Streamlit session socket to the child process, frame for frame."""
    import websockets

    if not enabled():
        await ws.close(code=1008)
        return
    subprotocols = ws.scope.get("subprotocols") or []
    query = ws.scope.get("query_string", b"").decode()
    url = f"ws://{_upstream()}/{BASE_PATH}/_stcore/stream" + (f"?{query}" if query else "")
    cookie = ws.headers.get("cookie")
    try:
        upstream = await websockets.connect(url, subprotocols=subprotocols or None, max_size=None,
                                            additional_headers={"Cookie": cookie} if cookie else None,
                                            open_timeout=5)
    except Exception:
        await ws.close(code=1013)  # try again later: Streamlit still starting
        return
    await ws.accept(subprotocol=upstream.subprotocol)

    async def browser_to_ui():
        while True:  # ends on browser disconnect; errors end the bridge quietly
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                return
            if msg.get("bytes") is not None:
                await upstream.send(msg["bytes"])
            elif msg.get("text") is not None:
                await upstream.send(msg["text"])

    async def ui_to_browser():
        async for data in upstream:
            if isinstance(data, bytes):
                await ws.send_bytes(data)
            else:
                await ws.send_text(data)

    async def quietly(pump):
        try:
            await pump()
        except Exception:  # either side closing mid-frame is a normal end of session
            pass

    tasks = [asyncio.create_task(quietly(browser_to_ui)), asyncio.create_task(quietly(ui_to_browser))]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        await upstream.close()
        try:
            await ws.close()
        except Exception:
            pass  # already closed by the browser
