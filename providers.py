"""Authenticated planning only. The provider has no execution or credential tools."""

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

import httpx
from fastapi import HTTPException
from pydantic import Field

from planner import Case, Form, Input, Preset, device_limits, recommend
from state import CLOUD, aws, gate, now, require, transaction

PARAM = "/quantforge/qf-access/providers"
MODELS = {"gemini": "gemini-3.1-flash-lite"}
NAMES = {"gemini": "Gemini"}
LIMIT = 24


def configured():
    if CLOUD:
        try:
            value = aws("ssm").get_parameter(Name=PARAM, WithDecryption=True)["Parameter"]["Value"]
            data = json.loads(value)
        except Exception:
            return {}
    else:
        data = {
            p: dict(
                key=os.getenv(p.upper() + "_KEY"),
                free=os.getenv(p.upper() + "_FREE_VERIFIED") == "true",
            )
            for p in MODELS
        }
    return {p: d for p, d in data.items() if p in MODELS and d.get("free") is True and d.get("key")}


def generate(provider, credentials, prompt):
    model = MODELS[provider]
    key = credentials["key"]
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    headers = {"x-goog-api-key": key}
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 1300,
            "responseMimeType": "application/json",
            "thinkingConfig": {"thinkingLevel": "minimal"},
        },
    }
    try:
        response = httpx.post(
            url, headers=headers, json=body, timeout=httpx.Timeout(12, connect=3), trust_env=False
        )
        if response.status_code == 429:
            raise HTTPException(
                429,
                NAMES[provider] + " quota reached. Wait for reset.",
            )
        if response.status_code != 200:
            raise HTTPException(
                503,
                f"{NAMES[provider]} returned HTTP {response.status_code}. Check free access, key and model.",
            )
        result = response.json()
        raw = "".join(
            p.get("text", "")
            for p in result["candidates"][0]["content"]["parts"]
            if not p.get("thought")
        )
        return json.loads(raw) if isinstance(raw, str) else raw
    except HTTPException:
        raise
    except httpx.TimeoutException:
        raise HTTPException(504, "Gemini timed out. Please retry.") from None
    except Exception:
        raise HTTPException(
            502, NAMES[provider] + " did not return usable JSON. Nothing was built."
        ) from None


def reserve(provider, u, key):
    day = str(now() // 86400)
    with transaction() as s:
        gate(s)
        require(s.get("grant" + u, 1) > 0, "No demo allowance remaining", 429)
        count = "agent:" + provider + ":" + day
        require(s.get(count, 0) < LIMIT, NAMES[provider] + " demo limit reached for today.", 429)
        require(
            "ai:" + key not in s, "This provider request was already sent. Start a new request.", 409
        )
        s["ai:" + key] = True
        s[count] = s.get(count, 0) + 1
        tokens = "tokens" + u + day
        s[tokens] = s.get(tokens, 0) + 4200
        return LIMIT - s[count]


class Turn(Input):
    message: str = Field(min_length=1, max_length=2000)
    previous: str = Field(default="", max_length=40)
    consent: bool = True
    provider: Literal["gemini"] = "gemini"
    knowledge: str = Field(default="", max_length=10000)


class Brief(Input):
    selection: int | None = Field(default=None, ge=1, le=4)
    action: Literal["none", "models", "workspace", "download", "host", "budget"] = "none"
    task: Literal["facts", "general"] = "facts"
    reply: str = Field(min_length=1, max_length=650)
    query: str = Field(default="", max_length=90)
    name: str = Field(default="My assistant", min_length=1, max_length=60)
    instructions: str = Field(default="", max_length=800)
    tests: list[Case] = Field(default_factory=list, max_length=3)
    presets: list[Preset] = Field(default=["Q4_K_M"], min_length=1, max_length=2)
    host: bool = False


REPO = r"[a-zA-Z0-9_-]{1,60}/[\w.-]{1,96}"


def compatible(row):
    name = row.get("id", "")
    count = (row.get("safetensors") or {}).get("total", 0)
    return (
        re.fullmatch(REPO, name)
        and ".." not in name
        and not row.get("private")
        and not row.get("gated")
        and row.get("pipeline_tag") == "text-generation"
        and "license:apache-2.0" in row.get("tags", [])
        and (row.get("config") or {}).get("model_type") in ("llama", "qwen2")
        and 100_000_000 <= count <= 500_000_000
        and re.search("instruct|chat", name, re.I)
        and not re.search(r"gguf|gptq|mlx|awq|bnb|quantized|adapter|[48]bit", name, re.I)
    )


def search(query):
    params = {
        "search": query,
        "limit": 80,
        "filter": "safetensors",
        "sort": "downloads",
        "direction": -1,
        "expand": ["safetensors", "config", "tags", "downloads", "pipeline_tag", "gated", "private"],
    }
    try:
        rows = (
            httpx.get("https://huggingface.co/api/models", params=params, timeout=4, trust_env=False)
            .raise_for_status()
            .json()
        )
        return [
            dict(model=r["id"], params=r["safetensors"]["total"], downloads=r.get("downloads", 0))
            for r in rows
            if compatible(r)
        ]
    except Exception:
        return None


def discovery(query):
    exact = bool(re.fullmatch(REPO, query))
    terms = (
        [query]
        if exact
        else list(dict.fromkeys([query, "0.5B-Instruct", "135M-Instruct", "360M-Instruct"]))
    )
    with ThreadPoolExecutor(max_workers=4) as pool:
        groups = list(pool.map(search, terms))
    require(any(g is not None for g in groups), "Hugging Face is unavailable. Please retry.", 503)
    found = {}
    if groups[0] is None:
        raise HTTPException(503, "The requested model search failed. Please retry.")
    for term, group in zip(terms, groups):
        for item in group or []:
            if exact and item["model"].lower() != query.lower():
                continue
            slug = item["model"].split("/")[1].lower()
            if slug in found:
                continue
            found[slug] = dict(
                **item,
                reason=f"Search result for {term}"
                if term == query
                else "Compact general instruction model",
            )
            break
    return list(found.values())


def resolve(name):
    require(re.fullmatch(REPO, name) and ".." not in name, "Invalid repository", 422)
    try:
        row = (
            httpx.get(
                "https://huggingface.co/api/models/" + name,
                params={"blobs": "true"},
                timeout=5,
                trust_env=False,
            )
            .raise_for_status()
            .json()
        )
        rev = row["sha"]
        require(
            row["id"] == name
            and compatible(row)
            and re.fullmatch("[0-9a-f]{40}", rev)
            and row["cardData"]["license"] == "apache-2.0",
            "Unsupported model or license.",
            422,
        )
        files = []
        limits = {
            "config.json": 65536,
            "tokenizer.json": 16000000,
            "tokenizer_config.json": 1000000,
            "special_tokens_map.json": 65536,
            "vocab.json": 5000000,
            "merges.txt": 5000000,
            "LICENSE": 150000,
            "model.safetensors": 1_010_000_000,
            "generation_config.json": 65536,
        }
        for file in row["siblings"]:
            n = file["rfilename"]
            if n not in limits:
                continue
            require(
                0 < file["size"] <= limits[n] and re.fullmatch("[0-9a-f]{40}", file["blobId"]),
                "Unsupported file",
                422,
            )
            if file.get("lfs"):
                require(
                    re.fullmatch("[0-9a-f]{64}", file["lfs"]["sha256"]), "Missing source checksum", 422
                )
            files.append(file)
        require(
            {"config.json", "tokenizer.json", "tokenizer_config.json", "model.safetensors"}
            <= {f["rfilename"] for f in files},
            "This model needs a different converter.",
            422,
        )
        c = (
            httpx.get(
                f"https://huggingface.co/{name}/resolve/{rev}/config.json",
                timeout=4,
                follow_redirects=True,
                trust_env=False,
            )
            .raise_for_status()
            .json()
        )
        require(
            c["architectures"] in (["LlamaForCausalLM"], ["Qwen2ForCausalLM"])
            and not c.get("auto_map")
            and not c.get("quantization_config")
            and 1 <= c["num_hidden_layers"] <= 40
            and 1 <= c["num_key_value_heads"] <= c["num_attention_heads"] <= 32
            and c["hidden_size"] == 64 * c["num_attention_heads"]
            and c.get("head_dim", 64) == 64
            and c["vocab_size"] <= 160000,
            "Unsupported architecture for this worker.",
            422,
        )
        return dict(
            sha=rev,
            files=files,
            license="apache-2.0",
            params=row["safetensors"]["total"],
            kv_heads=c["num_hidden_layers"] * c["num_key_value_heads"],
        )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            503, "Could not verify this Hugging Face revision. Try another model."
        ) from None


def advise(context, credentials):
    prompt = """You help people choose a small text assistant. Return a single JSON object.
For conversation, unclear goals or missing facts return ONLY {"reply":"a natural response or one focused question"}. Never assume a task, hardware or facts. Only mention capability limits when explicitly asked for unsupported image/audio generation or large models. Don't ask for settings or secrets.
Use the latest message in dialog. If the user explicitly chooses one of the numbered candidates, return a natural reply naming the chosen model and requesting review of its checks and license. Include the numeric field selection with the actual one-based index alongside reply. Include host only if changing delivery.
For requests about existing builds, respond using the supplied state and include action to surface the relevant control: models, workspace (status, approval or stop), budget, download or host. You cannot approve, start or stop a job. Never claim an action was completed.
For a new or revised task with a testable example, return:
{"task":"facts","reply":"briefly explain what kind of model suits this task and why","query":"a public model search term","name":"short task title","instructions":"short system prompt including user facts","tests":[{"question":"one natural question","expected":"short exact answer phrase"}],"presets":["Q4_K_M"],"host":false}
Choose a relevant public Hugging Face search keyword for Apache-2.0 Llama or Qwen2 architecture instruct models of 100M to 500M parameters, e.g. coder-0.5B for code. Only use a full repository ID if the user supplied it. Otherwise give a short search keyword. No private data in queries. Never claim a search, score, build or deployment happened. Provide 1 to 3 distinct verifiable examples, grounded in provided facts or simple objective tasks. For personal, reference, organization and business facts set task to facts. Copy expected verbatim as the SHORTEST distinctive phrase from the user. Never infer missing details, opening times, exclusions or policies. Only ask about what is known. For coding, translation, arithmetic or general knowledge set task to general and give objective test cases. Don't include examples of unrelated tasks in your reply. If a reference is attached ask for one sample fact in chat if needed. Do not leak answers in questions. Max lengths: question 160, expected 80, instructions 800, name 60. Choose Q4_K_M for space, Q5_K_M for balance or Q8_0 for fidelity. Compare two if requested. Host only on explicit request. Preserve prior requirements unless revised. Conversation data follows:
"""
    raw = generate("gemini", credentials, prompt + json.dumps(context, ensure_ascii=False))
    try:
        brief = Brief.model_validate(raw)
        if brief.task == "facts":
            messages = [item["user"].casefold() for item in context.get("dialog", []) if "user" in item]
            brief.tests = [
                test
                for test in brief.tests
                if any(test.expected.strip().casefold() in msg for msg in messages)
            ]
        return brief
    except ValueError:
        raise HTTPException(
            502, "Gemini produced an invalid brief. Please rephrase your request."
        ) from None


def select(turn, prior, decision):
    ranking = prior.get("ranking", [])
    require(
        decision.selection and decision.selection <= len(ranking),
        "Invalid Gemini selection. Choose a listed model.",
        502,
    )
    item = ranking[decision.selection - 1]
    b = Brief.model_validate(prior["brief"])
    model = item["model"]
    f = Form(
        name=b.name,
        profile=b.instructions,
        model=model,
        cases=b.tests,
        host=decision.host if "host" in decision.model_fields_set else b.host,
        presets=b.presets,
        knowledge=turn.knowledge,
    )
    for msg in prior["dialog"]:
        if "user" in msg:
            f.message = msg["user"]
            device_limits(f)
    f.message = ""
    spec = recommend(f, resolve(model))
    spec.update(engine=MODELS["gemini"])
    return spec
