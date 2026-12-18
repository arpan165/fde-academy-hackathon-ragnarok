"""Browser speech-to-text Streamlit component."""
from pathlib import Path

import streamlit.components.v1 as components

_voice_input = components.declare_component("lanesure_voice_input", path=str(Path(__file__).parent))


def voice_input(key: str | None = None, language: str = "en-IN") -> dict:
    return _voice_input(key=key, language=language, default={"text": "", "status": "idle"})
