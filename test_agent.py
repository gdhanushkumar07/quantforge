"""Provider contract tests use synthetic responses. No remote calls."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

import app
import providers
import state
from pipeline import SMALL

client = TestClient(app.app)


@pytest.fixture()
def planner(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "ROOT", tmp_path)
    monkeypatch.setattr(
        providers,
        "configured",
        lambda: {
            "gemini": {"key": "private-test-value", "free": True},
            "cf": {"account": "a" * 32, "key": "private-test-value", "free": True},
        },
    )
    monkeypatch.setattr(providers, "discovery", lambda _: {"models": [], "query": "instruct"})
    return dict(
        automatic=True,
        provider="gemini",
        consent=True,
        message="Find a model for 300 MB disk, Q4 only. Download only.",
        knowledge="private attachment",
        profile="private instructions",
    )


def answer():
    return dict(
        action="plan",
        choices=[dict(model=SMALL, reason="Fits your disk")],
        presets=["Q5_K_M"],
        tests=[dict(question="Where?", expected="North Hall")],
        reply="Check the location before publishing.",
    )


def send(plan, key="test-1"):
    return client.post("/api/v1/agent/chat", json=plan, headers={"Idempotency-Key": key})


@pytest.mark.parametrize("provider", ["cf", "gemini"])
def test_selected_provider_and_approval(planner, monkeypatch, provider):
    calls = []

    def remote(url, **kwargs):
        calls.append(url)
        assert ("cloudflare.com" in url) == (provider == "cf")
        assert "private" not in str(kwargs["json"])
        obj = json.dumps(answer())
        body = (
            {"result": {"response": obj}}
            if provider == "cf"
            else {"candidates": [{"content": {"parts": [{"text": obj}]}}]}
        )
        return httpx.Response(200, json=body)

    monkeypatch.setattr(httpx, "post", remote)
    planner.update(provider=provider)
    result = send(planner)
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["status"] == "PENDING" and data["spec"]["model"] == SMALL
    assert data["spec"]["disk"] == 0.3 and data["spec"]["presets"] == ["Q4_K_M"]
    assert not data["spec"]["host"] and data["spec"]["cases"][0]["expected"] == "North Hall"
    assert send(planner).json()["id"] == data["id"] and len(calls) == 1
    assert client.get("/api/v1/jobs").json() == []
    assert "private-test-value" not in client.get("/api/v1/agent/providers").text


def test_no_fallback(planner, monkeypatch):
    sent = []

    def limited(url, **kwargs):
        sent.append(url)
        return httpx.Response(429)

    monkeypatch.setattr(httpx, "post", limited)
    assert send(planner).status_code == 429
    assert send(planner).status_code == 409
    assert len(sent) == 1
    assert client.get("/api/v1/plans").json() == []


def test_no_implicit_permission_or_hallucinated_models(planner, monkeypatch):
    planner.update(consent=False)
    assert send(planner).status_code == 422
    planner.update(consent=True)
    bad = answer()
    bad["choices"][0]["model"] = "unreviewed/repo"
    monkeypatch.setattr(providers, "generate", lambda *a: bad)
    assert send(planner).status_code == 502
    assert client.get("/api/v1/jobs").json() == []
