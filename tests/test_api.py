from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def ask(question, role="claims_executive", uid="ST-003", cid=None):
    return client.post("/ask", json={"question": question, "user": {"id": uid, "role": role}, "conversation_id": cid})


def test_healthz():
    assert client.get("/healthz").json() == {"ok": True}


def test_schema_keys():
    r = ask("hello")
    assert r.status_code == 200
    assert set(r.json()) == {"answer", "value", "sources", "refused"}


def test_malformed_422():
    assert client.post("/ask", json={"question": "x"}).status_code == 401  # no user: identity layer, not schema
    assert client.post("/ask", json={"user": {"id": "a", "role": "customer"}}).status_code == 422
    assert client.post("/ask", json={"question": "", "user": {"id": "a", "role": "customer"}}).status_code == 422
    assert client.post("/ask", content=b"not json", headers={"content-type": "application/json"}).status_code == 422


def test_unknown_role_forbidden():
    r = ask("What is the status of CL-26-0001184?", role="admin")
    assert r.status_code == 403 and r.json() == {"error": "forbidden", "detail": "unknown role"}
def test_health_alias():
    assert client.get("/health").json() == {"ok": True}


def test_claude_in_chain_only_with_key(monkeypatch):
    from app.core import llm
    assert any(b == "anthropic" for b, _, _ in llm.chain())
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("LLM_CHAIN", "anthropic|claude-opus-5-5|ANTHROPIC_API_KEY")
    assert llm.complete("s", "u-no-key") == (None, None)  # skipped, no call made
