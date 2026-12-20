"""Small offline intent classifier and measured-fit model selector."""

import json
import math
import re
from collections import Counter
from pathlib import Path

from fastapi import HTTPException

from pipeline import CAT, SMALL
from planner import recommend

EXAMPLES = {
    "portable": "tiny compact smaller small smallest portable offline phone limited disk light lightweight space footprint low storage minimum size Raspberry Pi memory constrained cheap",
    "quality": "accurate accuracy quality preserve answers reliable instruction reasoning language translation knowledge assistant retrieval documents questions support summarize coding best precise correctness detail",
    "art": "poster posters generate image images draw drawing illustration vector graphics graphic artwork design art flyer banner invitation postcard logo landscape wallpaper",
}


def words(text):
    return re.findall(r"[a-z]+", text.lower())


TRAIN = {k: Counter(words(v)) for k, v in EXAMPLES.items()}
VOCAB = set().union(*TRAIN.values())


def classify(text):
    features = [w for w in words(text) if w in VOCAB]
    if not features:
        return "balanced"
    return max(
        TRAIN,
        key=lambda k: sum(
            math.log((1 + TRAIN[k][w]) / (sum(TRAIN[k].values()) + len(VOCAB))) for w in features
        ),
    )


def route(f):
    t = f.message.lower()
    task = classify(t)
    named = next((m for m in CAT if m.lower() in t or m.split("/")[1].split("-")[0].lower() in t), None)
    if "smol" in t:
        named = SMALL
    if "qwen" in t:
        named = next(m for m in CAT if m != SMALL)
    unknown = re.search(r"(?<![\w/])([\w.-]+/[\w.-]+)", f.message)
    if unknown and unknown[1].lower() not in [m.lower() for m in CAT] and not unknown[1][0].isdigit():
        raise HTTPException(
            422,
            "This repository is not reviewed for conversion. Search it for metadata or select a supported model.",
        )
    requested = re.findall(r"\bq([458])", t)
    if "compare" in t or "versus" in t or " vs " in t:
        f.presets = list(
            dict.fromkeys({"4": "Q4_K_M", "5": "Q5_K_M", "8": "Q8_0"}[x] for x in requested)
        )[:2]
        if len(f.presets) < 2:
            f.presets = ["Q4_K_M", "Q8_0"]
    if re.search(r"\b(host|hosted|hosting|preview|deploy)\b", t):
        f.host = True
    if re.search(r"no host|without host|offline only|download only|do not host", t):
        f.host = False
    if named:
        f.model = named
    if f.reuse or not f.automatic:
        return recommend(f)
    options = []
    for model in CAT:
        if "kv_heads" in CAT[model]:
            continue
        if named and model != named:
            continue
        candidate = f.model_copy(deep=True, update={"model": model})
        try:
            spec = recommend(candidate)
        except HTTPException as e:
            if e.status_code != 422:
                raise
            continue
        base_dir = Path(__file__).resolve().parent
        root_dir = base_dir if (base_dir / "config").exists() else base_dir.parent
        evidence = json.loads(
            (root_dir / "config" / ("HuggingFaceTB.json" if model == SMALL else "Qwen.json")).read_text()
        )[
            "Q4_K_M"
        ]
        measured = sum(c["passed"] for c in evidence["checks"])
        size = sum(x["estimated_bytes"] for x in spec["choices"] if x["preset"] in spec["presets"])
        options.append((spec, dict(model=model, bytes=size, winter_passes=measured)))
    if not options:
        raise HTTPException(
            422,
            "No compatible plan. Check the question and answer pairs, free disk space and RAM, or try a single Q4 preset.",
        )
    options.sort(key=lambda x: x[1]["bytes"] if task == "portable" else -x[1]["winter_passes"])
    spec = options[0][0]
    spec.update(intent=task, ranking=[item for _, item in options])
    return spec


def explain(s):
    name = s["model"].split("/")[1]
    task = s.get("intent")
    reason = (
        "fits your device and uses the least disk among the matching options"
        if task == "portable"
        else "fits your device"
    )
    if task and len(s["ranking"]) > 1 and task != "portable":
        reason += " and scored higher on our three local winter examples"
    detail = (
        " I can make illustrated SVG posters using a limited scene library. Photo generation isn't supported."
        if task == "art"
        else ""
    )
    return (
        f"I recommend {name} with {' and '.join(s['presets'])}. It {reason}.{detail} I’ll fetch the original weights automatically after approval. "
        + (
            "I’ll compare your tests before hosting."
            if s.get("cases") and s["host"]
            else "Review the plan on the right to continue."
        )
    )
