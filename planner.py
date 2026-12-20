import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from cost import PROMPTS, estimate
from pipeline import CAT, SMALL, WINTER
from state import CLOUD, require, sha

Preset = Literal["Q4_K_M", "Q5_K_M", "Q8_0"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Case(Input):
    question: str = Field(min_length=1, max_length=160)
    expected: str = Field(min_length=1, max_length=80)
    avoid: str = Field(default="", max_length=80)


class Form(Input):
    automatic: bool = False
    name: str = Field(default="My assistant", max_length=60, min_length=1)
    knowledge: str = Field(default="", max_length=10000)
    cases: list[Case] = Field(default_factory=list, max_length=5)
    minimum: int = Field(default=100, ge=1, le=100)

    model: str = SMALL
    presets: list[Preset] = Field(default=["Q4_K_M"], min_length=1, max_length=2)
    ram: float = Field(default=8, gt=0, le=1024)
    disk: float = Field(default=2, gt=0, le=10000)
    context: int = Field(default=1024, ge=512, le=1024)
    profile: str = Field(default=WINTER, max_length=800, min_length=1)
    test_question: str = Field(default="", max_length=160)
    expected: str = Field(default="", max_length=80)
    host: bool = True
    reuse: str = ""
    message: str = Field(default="", max_length=2000)
    consent: bool = False
    provider: Literal["gemini", ""] = ""
    previous: str = Field(default="", max_length=40)


def device_limits(f):
    t = f.message.lower()
    if m := re.search(r"(\d+(?:\.\d+)?)\s*(gib|gb|mib|mb)\b", t):
        size = float(m[1]) * dict(gib=1.073741824, gb=1, mib=0.001048576, mb=0.001)[m[2]]
        if "disk" in t[m.end() : m.end() + 12] or "disk" in t[max(0, m.start() - 10) : m.start()]:
            f.disk = size
        else:
            f.ram = size
    for pair in re.finditer(r"(\d+(?:\.\d+)?)\s*(gib|gb|mib|mb)\s*(ram|memory|disk|storage)", t):
        size = float(pair[1]) * dict(gib=1.073741824, gb=1, mib=0.001048576, mb=0.001)[pair[2]]
        if pair[3] in ("ram", "memory"):
            f.ram = size
        else:
            f.disk = size
    require(0 < f.ram <= 1024 and 0 < f.disk <= 10000, "Check the RAM and disk limits", 422)


def recommend(f, manifest=None):
    require(
        not (f.cases and (f.reuse or f.test_question)), "Run a new build for custom comparisons", 422
    )
    require(
        all(c.question.strip() and re.search(r"\w", c.expected) for c in f.cases),
        "Supply a question and expected answer for every test",
        422,
    )
    f.test_question = f.test_question.strip()
    f.expected = f.expected.strip()
    require(
        bool(f.test_question) == bool(f.expected),
        "Enter both the test question and the phrase you expect",
        422,
    )
    require(not f.reuse or not f.test_question, "A new F16 comparison requires a new build", 422)
    device_limits(f)
    t = f.message.lower()
    for term, q in [
        ("quality", "Q8_0"),
        ("smallest", "Q4_K_M"),
        ("q8", "Q8_0"),
        ("q5", "Q5_K_M"),
        ("q4", "Q4_K_M"),
    ]:
        if term in t and len(f.presets) == 1:
            f.presets = [q]
    if "qwen" in t:
        f.model = next(k for k in CAT if k.startswith("Qwen/"))
    if "smol" in t:
        f.model = SMALL
    if "download only" in t:
        f.host = False
    require(
        (manifest or f.model in CAT) and len(set(f.presets)) == len(f.presets),
        "Select a reviewed model and distinct presets",
        422,
    )
    m = manifest or CAT[f.model]
    small = f.model == SMALL
    kv = 4 * (m.get("kv_heads", 30 * 3 if small else 24 * 2)) * 64 * f.context
    choices = []
    for q, bits in zip(["Q4_K_M", "Q5_K_M", "Q8_0"], [5.6, 6.6, 8.7]):
        size = int(m["params"] * bits / 8) + 10_000_000
        if q == "Q4_K_M" and "kv_heads" not in m:
            size = 105454080 if small else 397807424
        peak = size + kv + 2_600_000_000
        choices.append(
            dict(
                preset=q,
                estimated_bytes=size,
                ram_bytes=peak,
                fit=peak <= f.ram * 1e9 and size <= f.disk * 1e9,
            )
        )
    selected = [x for x in choices if x["preset"] in f.presets]
    require(
        all(x["fit"] for x in selected) and sum(x["estimated_bytes"] for x in selected) <= f.disk * 1e9,
        "Insufficient space. Try SmolLM2 with Q4 or increase available memory or disk.",
        422,
    )
    return dict(
        **f.model_dump(exclude={"message", "consent", "previous", "provider"}),
        choices=choices,
        kv_bytes=kv,
        revision=m["sha"],
        manifest=sha(m),
        **({"source_manifest": m} if manifest else {}),
        license="Apache-2.0",
        source_bytes=sum(x["size"] for x in m["files"]),
        usd=0 if not CLOUD else None,
        session_seconds=900 if f.host else 0,
        prompts=PROMPTS if f.host else 0,
        downloads=6,
        aws_estimate=estimate(f.host, bool(f.reuse)),
        policy=2,
    )
