import json
import os
import subprocess
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
os.environ["MODE"] = "local"
from fastapi.testclient import TestClient

import state
from app import A, app
from offline import digest
from worker import execute

with tempfile.TemporaryDirectory(dir=state.ROOT) as d:
    state.ROOT = Path(d)
    client = TestClient(app)

    def post(route, body, key=None):
        res = client.post(A + route, json=body, headers={"Idempotency-Key": key or uuid.uuid4().hex})
        if res.status_code >= 400:
            print(res.text)
        res.raise_for_status()
        return res

    p = post(
        "/plans",
        {
            "model": "Qwen/Qwen2.5-0.5B-Instruct",
            "test_question": "Where can I leave blankets?",
            "expected": "North Hall",
        }
        if "--qwen" in sys.argv
        else {},
    ).json()
    i = p["id"]

    def approve():
        return post(
            "/plans/" + i + "/approve", dict(hash=p["hash"], accept_license=True), "once"
        ).json()["id"]

    j = approve()
    assert j == approve()
    execute(j)
    r = client.get(A + "/jobs/" + j).json()
    print(r["status"], r["phase"], flush=True)
    assert r["status"] == "SUCCEEDED"
    execute()
    route = "/deployments/" + i
    body = {"message": "Where can I leave blankets?"}
    req = post(route + "/messages", body).json()
    execute(req["id"])
    answer = client.get(A + "/requests/" + req["id"]).json()["answer"]
    print(answer, flush=True)
    post(route + "/stop", {})
    assert (
        client.post(
            A + route + "/messages", json=body, headers={"Idempotency-Key": "stoptest"}
        ).status_code
        == 410
    )
    for ext in ("gguf", "zip"):
        data = post("/jobs/" + j + "/download-url", dict(preset="Q4_K_M", extension=ext))
        (Path(d) / ("Q4_K_M." + ext)).write_bytes(data.content)
    with zipfile.ZipFile(Path(d) / "Q4_K_M.zip") as z:
        z.extractall(d)
    h = digest(Path(d) / "Q4_K_M.gguf")
    assert h == r["results"]["Q4_K_M"]["sha256"]
    os.environ["PATH"] = str(Path("bin").resolve()) + os.pathsep + os.environ["PATH"]
    result = subprocess.run(
        [sys.executable, "offline.py"],
        input=body["message"] + "\n\n",
        text=True,
        cwd=d,
        capture_output=True,
        check=True,
    )
    print(result.stdout)
    Path("qwen-smoke.json" if "--qwen" in sys.argv else "smoke-result.json").write_text(
        json.dumps(
            dict(
                mode="LOCAL",
                custom=r["results"]["Q4_K_M"]["custom"],
                sha256=h,
                answer=answer,
                offline=result.stdout,
                after_stop=410,
            ),
            indent=2,
        )
    )
