"""The /ui routes exist on the API app; with UI_ENABLED=false (set in conftest) they never touch Streamlit."""
from fastapi.testclient import TestClient

from app.main import app


def test_ui_root_redirects_to_trailing_slash():
    r = TestClient(app).get("/ui", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/ui/"


def test_ui_disabled_returns_404_and_api_unaffected():
    c = TestClient(app)
    assert c.get("/ui/").status_code == 404
    assert c.get("/health").json() == {"ok": True}


def test_ui_routes_hidden_from_openapi():
    assert not any(p.startswith("/ui") for p in TestClient(app).get("/openapi.json").json()["paths"])
