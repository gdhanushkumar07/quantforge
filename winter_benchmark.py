"""Run inside the worker image with only a pinned model directory mounted."""
import json
import sys

from pipeline import ROOT, WINTER, build

cases = [
    dict(question="Where can I leave blankets?", expected="North Hall", avoid="East Gate"),
    dict(question="When does East Gate open?", expected="2 pm", avoid="Saturday"),
    dict(question="Can I donate at Pine Lodge?", expected="Unknown", avoid="yes"),
]
plan = dict(model=sys.argv[1], context=1024, presets=["Q4_K_M"], profile=WINTER, cases=cases)
result = build(plan, ROOT / "result", lambda v: None)["Q4_K_M"]
print(json.dumps(result))
