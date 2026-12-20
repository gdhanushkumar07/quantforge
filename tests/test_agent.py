"""Provider contract tests use synthetic responses. No remote calls."""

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
        },
    )
    return dict(
        consent=True,
        message="Our office is in Pune. Answer location questions.",
        knowledge="private attachment",
    )


def send(plan, key="test-1"):
    return client.post("/api/v1/agent/chat", json=plan, headers={"Idempotency-Key": key})


def test_greeting_and_selection(planner, monkeypatch):
    from pipeline import CAT

    calls = []

    def answer(provider, credentials, prompt, **kwargs):
        assert "winter" not in prompt.lower() and "private attachment" not in prompt
        calls.append(prompt)
        if len(calls) == 1:
            assert "Hi!" in prompt
            return {"reply": "Gemini response"}
        if len(calls) == 4:
            assert "live/Small-Instruct" in prompt
            return {"reply": "Your selection", "selection": 1}
        if len(calls) == 2:
            return {"reply": "What should it do?"}
        assert "I need an assistant" in prompt
        return dict(
            reply="Try a small model",
            instructions="Office is in Pune",
            query="instruct",
            tests=[dict(question="Where is the office?", expected="Pune")],
        )

    monkeypatch.setattr(providers, "generate", answer)
    monkeypatch.setattr(providers, "discovery", lambda q: [dict(model="live/Small-Instruct")])
    monkeypatch.setattr(providers, "resolve", lambda name: CAT[SMALL])
    assert send({"message": "Hi!"}).json()["reply"] == "Gemini response"
    assert len(calls) == 1
    first = send(dict(message="I need an assistant", consent=True), "ask").json()
    assert not first["ranking"]
    planner.update(previous=first["id"])
    result = send(planner, "find").json()
    assert result["ranking"] and "spec" not in result
    assert client.get("/api/v1/plans").json() == []
    choice = dict(planner, previous=result["id"], message="first")
    plan = send(choice, "select").json()
    assert plan["status"] == "PENDING" and plan["spec"]["model"] == "live/Small-Instruct"
    assert plan["spec"]["cases"][0]["expected"] == "Pune"
    state.validate(plan)
    assert send(choice, "select").json()["id"] == plan["id"] and len(calls) == 4
    assert client.get("/api/v1/jobs").json() == []
    assert "private-test-value" not in client.get("/api/v1/agent/providers").text


def test_no_fallback(planner, monkeypatch):
    sent = []

    def limited(url, **kwargs):
        sent.append(url)
        return httpx.Response(429)

    monkeypatch.setattr(httpx, "post", limited)
    planner["message"] = "hello"
    assert send(planner).status_code == 429
    assert send(planner).status_code == 409
    assert len(sent) == 1
    assert client.get("/api/v1/plans").json() == []


def test_no_implicit_permission_or_hallucinated_models(planner, monkeypatch):
    planner.update(consent=False)
    assert send(planner).status_code == 422
    planner.update(consent=True)
    monkeypatch.setattr(providers, "generate", lambda *a: {"reply": "ok", "choices": ["unknown/repo"]})
    response = send(planner).json()
    assert response["reply"] == "ok" and response["notice"]
    assert not response["ranking"] and "spec" not in response
    assert client.get("/api/v1/jobs").json() == []


def test_unsupplied_business_answer_removed(monkeypatch):
    monkeypatch.setattr(
        providers,
        "generate",
        lambda *args: dict(
            reply="Check the shop hours",
            query="instruct",
            instructions="Only use supplied facts",
            tests=[
                dict(question="When do you open?", expected="10 am"),
                dict(question="What about Sunday?", expected="closed"),
            ],
        ),
    )
    result = providers.advise({"dialog": [{"user": "We open at 10 am on weekdays."}]}, {})
    assert [c.expected for c in result.tests] == ["10 am"]


def test_unavailable_or_incompatible_hub_never_uses_catalog(monkeypatch):
    monkeypatch.setattr(providers, "search", lambda term: None)
    with pytest.raises(providers.HTTPException) as error:
        providers.discovery("coding")
    assert error.value.status_code == 503
    monkeypatch.setattr(providers, "search", lambda term: [])
    assert providers.discovery("unknown/repo") == []
    row = dict(
        id="example/Small-Instruct",
        pipeline_tag="text-generation",
        tags=["license:apache-2.0"],
        safetensors={"total": 200000000},
        config={"model_type": "llama"},
    )
    assert providers.compatible(row)
    for change in [
        dict(private=True),
        dict(gated="auto"),
        dict(tags=[]),
        dict(safetensors={"total": 7000000000}),
        dict(id="example/Small-Instruct-GGUF"),
    ]:
        assert not providers.compatible({**row, **change})


def test_conversation_isolation(planner, monkeypatch):
    monkeypatch.setattr(providers, "generate", lambda *args: {"reply": "Which task?"})
    first = send(planner).json()
    result = client.post(
        "/api/v1/agent/chat",
        json=dict(planner, previous=first["id"]),
        headers={"Idempotency-Key": "another", "X-Demo-User": "guest"},
    )
    assert result.status_code == 404


@pytest.mark.parametrize("message", ["hi", "hello", "status", "approve", "stop", "credits", "1"])
def test_builder_always_uses_gemini(planner, monkeypatch, message):
    calls = []

    def generate(provider, credentials, prompt):
        calls.append(provider)
        assert message in prompt
        return {"reply": "Response from the configured provider"}

    monkeypatch.setattr(providers, "generate", generate)
    result = send({"message": message})
    assert result.json()["reply"] == "Response from the configured provider"
    assert calls == ["gemini"]
    assert client.get("/api/v1/jobs").json() == []


@pytest.mark.parametrize(
    "fields",
    [
        {"task": "html", "action": "search"},
        {"tests": [{"question": "q", "expected": "x" * 81}]},
        {"selection": 1},
        {"instructions": "a" * 801},
        {"presets": ["Q4_K_M", "Q4_K_M"]},
        {"query": "sample", "host": "yes"},
    ],
)
def test_invalid_optional_data_keeps_gemini_reply_only(planner, monkeypatch, fields):
    monkeypatch.setattr(providers, "generate", lambda *args: dict(reply="Which HTML nodes?", **fields))
    monkeypatch.setattr(providers, "discovery", lambda _: pytest.fail("Unexpected search"))
    data = send(planner).json()
    assert data["reply"] == "Which HTML nodes?" and data["notice"]
    assert not data["show_results"] and not data["ranking"] and data["action"] == "none"
    assert client.get("/api/v1/plans").json() == []


def test_dom_chat_contract(planner, monkeypatch):
    import json

    question = "I want you to chode a model to quantize for dom text understanding"

    def remote(url, **kwargs):
        body = kwargs["json"]
        schema = body["generationConfig"]["responseJsonSchema"]
        assert schema["additionalProperties"] is False
        assert schema["required"] == ["action", "reply"]
        assert schema["properties"]["tests"]["items"]["required"] == ["question", "expected"]
        assert question in body["contents"][0]["parts"][0]["text"]
        reply = dict(reply="Do you mean HTML elements?", query=None)
        return httpx.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(reply)}]}}]}
        )

    monkeypatch.setattr(httpx, "post", remote)
    data = send({"message": question}).json()
    assert data["reply"] == "Do you mean HTML elements?" and not data["notice"]
    assert not data["ranking"] and "spec" not in data


@pytest.mark.parametrize("mode", ["prepare", "proceed", "choose"])
def test_recover_chat_to_pending_plan(planner, monkeypatch, mode):
    from pipeline import CAT

    calls = []

    def remote(provider, creds, prompt, **kwargs):
        calls.append(prompt)
        if len(calls) == 1:
            return dict(reply="Which document elements?")
        assert "DOM text" in prompt
        if mode == "prepare":
            assert "tests" in kwargs["planning"]["required"]
        return dict(
            action="search" if mode == "choose" else "prepare",
            task="general",
            reply="Check the link text.",
            query="instruct",
            instructions="Extract visible text.",
            tests=[dict(question="Read <a>Start</a>", expected="Start")],
        )

    monkeypatch.setattr(providers, "generate", remote)
    monkeypatch.setattr(providers, "discovery", lambda q: [dict(model=SMALL, params=135000000)])
    monkeypatch.setattr(providers, "resolve", lambda name: CAT[name])
    first = send(dict(message="DOM text for my agent")).json()
    assert client.get("/api/v1/me").json()["last_chat"]["id"] == first["id"]
    assert client.get("/api/v1/me", headers={"X-Demo-User": "guest"}).json()["last_chat"] is None
    req = dict(message="proceed", previous=first["id"], prepare=mode == "prepare")
    p = send(req, "next").json()
    if mode == "choose":
        assert p["show_results"]
        assert send(dict(message="other", choice=2, previous=p["id"]), "bad").status_code == 422
        p = send(dict(message=SMALL, choice=1, previous=p["id"]), "choose").json()
    assert p["status"] == "PENDING" and p["spec"]["model"] == SMALL
    assert p["spec"]["cases"][0]["expected"] == "Start"
    state.validate(p)
    assert len(calls) == 2 and client.get("/api/v1/jobs").json() == []


@pytest.mark.parametrize(
    "card_data,tags,expected_ok",
    [
        ({"license": "Apache-2.0"}, ["license:apache-2.0"], True),
        ({"license": ["mit", "apache-2.0"]}, ["license:apache-2.0"], True),
        ({}, ["license:apache-2.0"], True),
        ({"license": "mit"}, ["license:apache-2.0"], False),
    ],
)
def test_resolve_license_formats(monkeypatch, card_data, tags, expected_ok):
    rev = "a" * 40
    blob = "b" * 40
    model_row = dict(
        id="example/Small-Instruct",
        sha=rev,
        pipeline_tag="text-generation",
        tags=tags,
        safetensors={"total": 200_000_000},
        config={"model_type": "llama"},
        cardData=card_data,
        siblings=[
            {"rfilename": name, "size": 100, "blobId": blob}
            for name in ("config.json", "tokenizer.json", "tokenizer_config.json", "model.safetensors")
        ],
    )
    config_row = dict(
        architectures=["LlamaForCausalLM"],
        num_hidden_layers=2,
        num_key_value_heads=2,
        num_attention_heads=4,
        hidden_size=256,
        vocab_size=32000,
    )

    def fake_get(url, **kwargs):
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            json=config_row if url.endswith("config.json") else model_row,
        )

    monkeypatch.setattr(httpx, "get", fake_get)
    if expected_ok:
        assert providers.resolve("example/Small-Instruct")["license"] == "apache-2.0"
    else:
        with pytest.raises(providers.HTTPException) as err:
            providers.resolve("example/Small-Instruct")
        assert err.value.status_code == 422
