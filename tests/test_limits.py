import pytest
from fastapi import HTTPException

import state
from cost import estimate
from planner import Form, recommend
from providers import advise, configured


def test_unknown_pricing():
    assert not estimate()["eligible"]
    assert estimate()["reserve_micro_usd"] > estimate()["illustrative_micro_usd"]
    assert estimate(False)["reserve_micro_usd"] < estimate()["reserve_micro_usd"]


def test_lambda_memory_matches_pricing():
    import json
    from pathlib import Path

    template = Path("infra/template.yaml").read_text()
    prices = json.loads(Path("config/prices.json").read_text())
    for role in ("Build", "Infer"):
        function = template.split(f"\n  {role}:\n")[1].split(f"\n  {role}Config:")[0]
        mb = prices[role.lower() + "_memory_mb"]
        assert f"MemorySize: {mb}\n" in function
        assert mb <= 2560


def test_worker_timeout():
    s = {"a": dict(status="RUNNING", deadline=0, kind="build")}
    state.recover(s)
    assert not state.active(s)
    assert s["a"]["status"] == "TIMED_OUT"


def test_manifest_drift():
    spec = recommend(Form())
    spec["manifest"] = "changed"
    with pytest.raises(HTTPException):
        state.validate({"spec": spec, "hash": state.sha(spec)})


def test_provider_cannot_approve(monkeypatch):
    for name, value in dict(GEMINI_FREE_VERIFIED="true", GEMINI_KEY="test").items():
        monkeypatch.setenv(name, value)
    import httpx

    count = []

    def bad(*args, **kwargs):
        count.append(1)
        return httpx.Response(
            200,
            request=httpx.Request("POST", "https://example.com"),
            json={"candidates": [{"content": {"parts": [{"text": '{"reply":"ok","approve":true}'}]}}]},
        )

    monkeypatch.setattr(httpx, "post", bad)
    f = Form(message="compact", provider="gemini", consent=True)
    result = advise({}, configured()["gemini"])
    assert result._discarded and result.action == "none" and result.selection is None
    assert "approve" not in result.model_dump()
    assert f.presets == ["Q4_K_M"]
    assert len(count) == 1


def test_qwen_kv():
    spec = recommend(Form(message="Qwen 8192 MiB"))
    assert spec["kv_bytes"] == 4 * 24 * 2 * 64 * 1024
    assert spec["choices"][0]["estimated_bytes"] == 397807424


def test_aws_locked(monkeypatch):
    monkeypatch.setattr(state, "CLOUD", True)
    monkeypatch.delenv("NO_LIABILITY_VERIFIED", raising=False)
    with pytest.raises(HTTPException):
        state.gate({})
