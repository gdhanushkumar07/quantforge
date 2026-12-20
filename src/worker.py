import base64
import os
import shutil
import time

from evaluation import select
from offline import digest, evidence, runtime
from pipeline import ROOT, build
from poster import poster
from state import CLOUD, active, aws, gate, now, recover, require, transaction, validate


def execute(i=None):
    with transaction() as s:
        recover(s)
        if not active(s) or s.get("kill"):
            return
        r = active(s)[0]
        if r["status"] != "QUEUED" or i and i != r["id"]:
            return
        if CLOUD and (r["kind"] == "build") != (os.getenv("ROLE") == "Build"):
            return
        i = r["id"]
        p = s[r["plan"]]
        spec = p["spec"]
        gate(s)
        validate(p)
        require(
            p["owner"] == r["owner"]
            and p["status"] == "APPROVED"
            and (not CLOUD or p.get("reserved_micro", 0) > 0),
            "Unauthorized",
        )
        r["status"] = "RUNNING"
        r["execution"] = {
            "mode": "AWS" if CLOUD else "LOCAL",
            "region": os.getenv("AWS_REGION") if CLOUD else None,
            "started": now(),
            "role": os.getenv("ROLE") if CLOUD else "local worker",
        }

    last_check = 0

    def phase(name=None):
        nonlocal last_check
        if CLOUD and not name and time.monotonic() - last_check < 2 and now() < r["deadline"] - 8:
            return
        last_check = time.monotonic()
        with transaction() as t:
            gate(t)
            require(t[i]["status"] == "RUNNING" and now() < r["deadline"] - 5, "Cancelled")
            if r["kind"] != "build":
                require(t[p["id"]]["session"] != "STOPPED" and now() < p["until"], "Stopped")
            if name:
                t[i]["phase"] = name

    folder = ROOT / p["job"]
    out = {}
    try:
        phase("VALIDATE")
        if r["kind"] == "build":
            out["results"] = build(spec, folder, phase)
            if CLOUD:
                for f in folder.iterdir():
                    phase()
                    with f.open("rb") as data:
                        aws("s3").put_object(
                            Bucket=os.environ["BUCKET"],
                            Key="artifacts/" + i + "/" + f.name,
                            Body=data,
                            ChecksumSHA256=base64.b64encode(bytes.fromhex(digest(f))).decode(),
                        )
        else:
            phase("LOAD")
            preset = p.get("selected") or spec["presets"][0]
            path = folder / (preset + ".gguf")
            if CLOUD:
                folder.mkdir(exist_ok=True)
                aws("s3").download_file(
                    os.environ["BUCKET"], "artifacts/" + p["job"] + "/" + path.name, str(path)
                )
            require(digest(path) == s[p["job"]]["results"][preset]["sha256"], "Hash mismatch")
            with runtime(path, spec["context"], phase) as (ask, load):
                phase("GENERATE")
                if r.get("poster"):
                    out = poster(ask, r["question"])
                else:
                    profile, source = evidence(spec, r["question"])
                    history = [dict(role=x["role"], content=x["content"]) for x in p["history"][-2:]]
                    out = ask(profile, r["question"] or "Say hello.", history)
                    out["source"] = source
                out["load_seconds"] = load
                out["verified_sha256"] = s[p["job"]]["results"][preset]["sha256"]
        phase("FINALIZE")
        status = "SUCCEEDED"
    except Exception as e:
        status = "FAILED"
        out = {"error": type(e).__name__}
    with transaction() as s:
        recover(s)
        r = s[i]
        p = s[r["plan"]]
        if r["status"] == "CANCEL_REQUESTED":
            r["status"] = "CANCELLED"
        if r["kind"] != "build" and (p["session"] == "STOPPED" or now() >= p["until"]):
            r["status"] = "CANCELLED"
        if r["status"] == "RUNNING":
            r.update(status=status, ended=now(), **out)
            if status == "SUCCEEDED" and r["kind"] == "build" and p["spec"]["host"]:
                selected = select(spec, out["results"])
                p["selected"] = selected
                if not selected:
                    p.update(
                        session="BLOCKED",
                        reason="No preset met your checks and device limits. Preview skipped.",
                    )
                else:
                    p.update(session="STARTING", until=now() + 900, left=spec.get("prompts", 5))
                    from state import enqueue

                    enqueue(s, p, "warmup")
            elif r["kind"] != "build" and p["session"] != "STOPPED":
                p["session"] = "READY" if status == "SUCCEEDED" and now() < p["until"] else "STOPPED"
                if status == "SUCCEEDED":
                    p["inference"] = {
                        **r["execution"],
                        "verified_sha256": out["verified_sha256"],
                        "load_seconds": out["load_seconds"],
                    }
                if r["question"] and status == "SUCCEEDED":
                    p["history"] += [
                        dict(role="user", content=r["question"]),
                        dict(
                            role="assistant",
                            content=r["answer"],
                            source=r.get("source", ""),
                            art=r.get("art"),
                        ),
                    ]
    if CLOUD or (r["kind"] == "build" and r["status"] != "SUCCEEDED"):
        shutil.rmtree(folder, ignore_errors=True)


def handler(event, context):
    execute(event["id"])


if __name__ == "__main__":
    while True:
        execute()
        time.sleep(0.7)
