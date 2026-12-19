# Streamlit UI

This separate presentation layer calls the existing backend `POST /ask`. It
does not implement authorization, ownership checks, retrieval, or redaction.

## Run

The API serves the UI itself: `python -m app.main` starts Streamlit as a child process and proxies it at
`http://localhost:8000/ui/` (see `app/ui_proxy.py`). The Cloud Run deploy in `docs/INFRASTRUCTURE.md` ships it the
same way, at `https://<service-url>/ui/`. Set `UI_ENABLED=false` to run the API without it.

To run the UI on its own against any backend:

```bash
pip install -r ui/requirements.txt
ASK_API_URL=https://YOUR-BACKEND/ask streamlit run ui/streamlit_app.py
```

Sign in with a LaneSure user ID the backend knows (customers `CU-10001`..., executives `ST-001`..., managers
`ST-031`...); an unknown ID gets the backend's polite refusal.

Voice input uses the browser Web Speech API. The browser creates text, the
user can edit the transcript, and **Send transcript** sends that text to the configurable
`ASK_API_URL`. No `/transcribe` endpoint is required. Chrome and Edge provide
the most consistent support; typed input remains available as a fallback.

## Redis persistence

Set `REDIS_URL` to persist up to the last 100 messages per conversation:

```bash
REDIS_URL=redis://localhost:6379/0 streamlit run ui/streamlit_app.py
```

Set `CHAT_TTL_SECONDS` to control expiry. Redis stores chat presentation state
only; do not store passwords, access tokens, raw audio, or authorization
decisions there. If Redis is absent or unavailable, the UI falls back to
process memory.

The current sign-in/sign-up controls are demo UI state only. They are not a
production authentication system. Before deployment, replace them with
Firebase Identity Platform, Auth0, or another verified token flow. The backend
must derive user ID and role from the verified token rather than trusting the
UI payload.
