"""Streamlit presentation layer for the LaneSure assistant.

The UI contains no authorization or redaction logic. It calls the backend and
renders the backend response. Run with: streamlit run ui/streamlit_app.py
"""
from __future__ import annotations

import os
import uuid
from typing import Any

import requests
import streamlit as st

from session_store import load_active_conversation, load_messages, owner_key, save_active_conversation, save_messages, storage_mode
from voice_input import voice_input

# Streamlit does not automatically load app/.env when launched separately.
for _env_path in (os.path.join(os.path.dirname(__file__), "..", "app", ".env"), os.path.join(os.getcwd(), ".env")):
    if os.path.exists(_env_path):
        with open(_env_path, encoding="utf-8") as _env_file:
            for _line in _env_file:
                _key, _sep, _value = _line.strip().partition("=")
                if _sep and _key and not _key.startswith("#"):
                    os.environ.setdefault(_key.strip(), _value.strip().strip('"').strip("'"))

BACKEND_URL = os.getenv("ASK_API_URL", "http://127.0.0.1:8000/ask")
REQUEST_TIMEOUT = float(os.getenv("ASK_API_TIMEOUT", "60"))
ROLES = {"customer": "Customer", "claims_executive": "Claims Executive", "claims_manager": "Claims Manager"}


def init_state() -> None:
    defaults = {"authenticated": False, "user_id": "", "email": "", "display_name": "", "role": "customer", "messages": [], "conversation_id": str(uuid.uuid4()), "voice_transcript": "", "voice_seq": 0, "store_owner_key": ""}
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def demo_auth() -> None:
    """Demo-only sign-in surface until a verified auth provider is wired in."""
    st.title("LaneSure Assistant")
    st.caption("Demo sign-in for the Streamlit presentation layer")
    mode = st.radio("Account action", ["Sign in", "Sign up"], horizontal=True)
    with st.form("auth_form"):
        email = st.text_input("Email", placeholder="you@example.com")
        # The backend checks this id against its customers / staff tables; an unknown id gets a polite refusal.
        user_id = st.text_input("LaneSure user ID", placeholder="CU-10001 (customer) or ST-001 (staff)")
        password = st.text_input("Password", type="password")
        name = st.text_input("Name", placeholder="Your name") if mode == "Sign up" else ""
        if mode == "Sign up":
            st.info("New accounts are customers. Staff roles must be provisioned by an administrator.")
            role = "customer"
        else:
            role = st.selectbox("Demo role", list(ROLES), format_func=lambda value: ROLES[value])
            st.warning("Demo mode only: role selection is not authentication. Use verified backend claims in production.")
        submitted = st.form_submit_button(mode)
    if submitted:
        if not email or not password or not user_id.strip() or (mode == "Sign up" and not name):
            st.error("Complete all required fields.")
            return
        demo_user_id = user_id.strip().upper()
        store_key = owner_key(demo_user_id, email)
        conversation_id = load_active_conversation(store_key) or str(uuid.uuid4())
        st.session_state.update(authenticated=True, user_id=demo_user_id, email=email, display_name=name or email.split("@", 1)[0], role=role, messages=[], conversation_id=conversation_id, store_owner_key=store_key)
        st.session_state.messages = load_messages(st.session_state.store_owner_key, st.session_state.conversation_id)
        save_active_conversation(store_key, conversation_id)
        st.rerun()


def sign_out() -> None:
    st.session_state.authenticated = False
    st.session_state.user_id = ""
    st.session_state.email = ""
    st.session_state.display_name = ""
    st.session_state.role = "customer"
    st.session_state.messages = []
    st.session_state.voice_transcript = ""
    st.session_state.store_owner_key = ""
    st.session_state.conversation_id = str(uuid.uuid4())
    st.rerun()


def ask_backend(question: str) -> dict[str, Any] | None:
    payload = {"question": question, "user": {"id": st.session_state.user_id, "role": st.session_state.role}, "conversation_id": st.session_state.conversation_id}
    try:
        response = requests.post(BACKEND_URL, json=payload, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        return response.json()
    except requests.RequestException as exc:
        st.error(f"The assistant is unavailable: {exc}")
    except ValueError:
        st.error("The assistant returned an invalid response.")
    return None


def render_response(response: dict[str, Any]) -> None:
    # Deliberately render the backend response; the UI does not authorize or redact.
    if response.get("refused"):
        st.warning(response.get("answer", "The request was refused."))
    else:
        st.markdown(response.get("answer", ""))
    if response.get("value") is not None:
        st.caption(f"Value: {response['value']}")
    if response.get("sources"):
        with st.expander("Sources"):
            for source in response["sources"]:
                st.caption(f"- {source}")
    if response.get("redaction_notice"):
        st.info(response["redaction_notice"])


def render_chat() -> None:
    with st.sidebar:
        st.subheader("Signed in user")
        st.write(st.session_state.display_name or st.session_state.email)
        st.caption(st.session_state.user_id)
        st.caption(ROLES.get(st.session_state.role, st.session_state.role))
        st.caption(f"Chat storage: {storage_mode()}")
        if st.button("New conversation", use_container_width=True):
            st.session_state.messages = []
            st.session_state.conversation_id = str(uuid.uuid4())
            save_active_conversation(st.session_state.store_owner_key, st.session_state.conversation_id)
            st.rerun()
        if st.button("Sign out", use_container_width=True):
            sign_out()
        st.divider()
        st.caption("The backend controls authorization, evidence filtering, and redaction.")
    st.title("LaneSure Claims Assistant")
    st.caption("Ask about policies and claims. The assistant is read-only.")
    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            if message["role"] == "assistant":
                render_response(message["content"])
            else:
                st.markdown(message["content"])
    st.subheader("Voice input")
    voice_result = voice_input(key=f"voice-{st.session_state.conversation_id}", language=os.getenv("VOICE_LANGUAGE", "en-IN"))
    # The component keeps returning its last value on every rerun; adopt a transcript only once (by sequence number).
    if isinstance(voice_result, dict) and voice_result.get("text") and voice_result.get("seq", 0) != st.session_state.voice_seq:
        st.session_state.voice_seq = voice_result.get("seq", 0)
        st.session_state.voice_transcript = voice_result["text"]
    if isinstance(voice_result, dict) and voice_result.get("status") == "unsupported":
        st.caption("Browser speech recognition is unavailable; use the text box below.")
    transcript = st.text_area("Transcript (edit before sending)", value=st.session_state.voice_transcript)
    send_voice = st.button("Send transcript", disabled=not transcript.strip())
    st.session_state.voice_transcript = transcript
    question = st.chat_input("Ask a question about a policy or claim")
    if not question and send_voice:
        question = transcript.strip() or None
    if question:
        st.session_state.messages.append({"role": "user", "content": question})
        save_messages(st.session_state.store_owner_key, st.session_state.conversation_id, st.session_state.messages)
        with st.chat_message("user"):
            st.markdown(question)
        with st.chat_message("assistant"):
            with st.spinner("Checking LaneSure records..."):
                response = ask_backend(question)
            if response is not None:
                render_response(response)
                st.session_state.messages.append({"role": "assistant", "content": response})
                save_messages(st.session_state.store_owner_key, st.session_state.conversation_id, st.session_state.messages)
        if send_voice:
            st.session_state.voice_transcript = ""
            st.rerun()


def main() -> None:
    st.set_page_config(page_title="LaneSure Assistant", page_icon="💬", layout="wide")
    init_state()
    if not st.session_state.authenticated:
        demo_auth()
    else:
        render_chat()


if __name__ == "__main__":
    main()
