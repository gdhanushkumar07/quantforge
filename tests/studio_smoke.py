"""Opt-in local CPU integration. Downloads the pinned Qwen source if missing."""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
os.environ["MODE"] = "local"
from fastapi.testclient import TestClient

import app
import state
import worker
from pipeline import ROOT

with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
    state.ROOT = app.ROOT = worker.ROOT = Path(tmp)
    c = TestClient(app.app)

    def post(path, **payload):
        r = c.post(app.A + path, json=payload, headers={"Idempotency-Key": state.uid()})
        r.raise_for_status()
        return r.json()

    p = post(
        "/plans",
        message="Recommend an accurate winter desk model for 8 GB RAM, compare Q4 and Q5 and host",
        automatic=True,
        profile="Answer briefly using only the reference.",
        knowledge="North Hall accepts clean blankets on Saturdays. East Gate accepts jackets only.",
        cases=[dict(question="Where can I donate blankets?", expected="North Hall", avoid="East Gate")],
    )
    print(p["reply"], flush=True)
    i = p["id"]
    j = post(f"/plans/{i}/approve", hash=p["hash"], accept_license=True)
    worker.execute()
    r = c.get(app.A + "/jobs/" + j["id"]).json()
    print(r["status"], r["phase"], flush=True)
    assert r["status"] == "SUCCEEDED"
    for m in r["results"].values():
        print(m["preset"], m["tests"][0]["answer"], m["score"], flush=True)
    worker.execute()

    def chat(message, poster=False):
        q = post(f"/deployments/{i}/messages", message=message, poster=poster)
        worker.execute()
        res = c.get(app.A + "/requests/" + q["id"]).json()
        print(res.get("answer", res.get("error")), flush=True)
        return res

    assert "North Hall" in chat("Where can I donate blankets?")["answer"]
    assert chat("Snowy village in a sunset palette", True)["art"].startswith("<svg")
    post(f"/deployments/{i}/stop")
