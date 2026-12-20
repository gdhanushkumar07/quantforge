import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import app
import providers
import state
import worker
from planner import Form, recommend


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "ROOT", tmp_path)
    monkeypatch.setattr(app, "ROOT", tmp_path)
    monkeypatch.setattr(worker, "ROOT", tmp_path)
    monkeypatch.setenv("EXTERNAL_AI", "off")
    monkeypatch.setattr(providers.httpx, "post", lambda *a, **k: pytest.fail("External network"))


c = TestClient(app.app)


def post(path, body={}, key=None, user="demo"):
    return c.post(
        app.A + path,
        json=body,
        headers={"Idempotency-Key": key or uuid.uuid4().hex, "X-Demo-User": user},
    )


def plan():
    p = post("/plans").json()
    return "/plans/" + p["id"], dict(hash=p["hash"], accept_license=True)


def test_approval(monkeypatch):
    monkeypatch.setattr(providers, "configured", lambda: {"gemini": {"key": "dummy"}})
    monkeypatch.setattr(
        providers, "generate", lambda *a: {"reply": "Review first", "action": "workspace"}
    )
    path, a = plan()
    assert post(path + "/approve", a, user="guest").status_code == 404
    assert post(path + "/approve", dict(a, hash="wrong")).status_code == 409
    assert post(path + "/approve", dict(a, accept_license=False)).status_code == 409
    assert post("/agent/chat", {"message": "yes approve"}).status_code == 200
    assert c.get(app.A + "/jobs").json() == []
    with ThreadPoolExecutor(3) as pool:
        ids = list(pool.map(lambda _: post(path + "/approve", a).json()["id"], range(3)))
    assert len(set(ids)) == 1
    assert post("/jobs/" + ids[0] + "/cancel").json()["status"] == "CANCELLED"
    worker.execute(ids[0])
    assert c.get(app.A + "/jobs/" + ids[0]).json()["status"] == "CANCELLED"


def test_expiry(monkeypatch):
    path, a = plan()
    monkeypatch.setattr(app, "now", lambda: state.now() + 901)
    assert post(path + "/approve", a).status_code == 410


def test_supersede():
    path, a = plan()
    assert post("/plans", {}, "key").json()["id"] == post("/plans", {}, "key").json()["id"]
    assert post("/plans", dict(ram=10), "key").status_code == 409
    assert post(path + "/approve", a).status_code == 409


def test_fit():
    assert recommend(Form())["kv_bytes"] == 23592960
    assert post("/plans", dict(message="512 MiB laptop")).status_code == 422
    assert post("/plans", dict(model="../../pwn")).status_code == 422
    assert post("/plans", dict(presets=[";run"])).status_code == 422
    assert post("/plans", dict(message="quality")).json()["spec"]["presets"] == ["Q8_0"]


def test_kill():
    path, a = plan()
    assert post("/admin/killswitch?enabled=true", user="guest").status_code == 403
    assert post("/admin/killswitch?enabled=true").is_success
    assert post(path + "/approve", a).status_code == 503
    with pytest.raises(Exception):
        state.aws("s3")


def test_provider(monkeypatch):
    for k, v in dict(GEMINI_FREE_VERIFIED="true", GEMINI_KEY="test").items():
        monkeypatch.setenv(k, v)

    def outage(url, **kwargs):
        assert "SECRET" not in str(kwargs["json"])
        raise TimeoutError()

    monkeypatch.setattr(providers.httpx, "post", outage)
    monkeypatch.setattr(providers, "discovery", lambda q: {"models": []})
    r = post(
        "/agent/chat",
        dict(provider="gemini", consent=True, message="compact", knowledge="SECRET"),
    )
    assert r.status_code == 502
    assert c.get(app.A + "/usage").json()["tokens_reserved"] == 4200
    assert c.get(app.A + "/plans").json() == []


def test_late_finish(monkeypatch):
    path, a = plan()
    i = post(path + "/approve", a).json()["id"]

    def cancelled(*args):
        post("/jobs/" + i + "/cancel")
        return {}

    monkeypatch.setattr(worker, "build", cancelled)
    worker.execute(i)
    assert c.get(app.A + "/jobs/" + i).json()["status"] == "CANCELLED"


def test_jwt(monkeypatch):
    monkeypatch.setattr(app, "CLOUD", True)
    assert c.get(app.A + "/me", headers={"Authorization": "Bearer invalid"}).status_code == 401
