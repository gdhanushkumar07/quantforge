import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import httpx

from evaluation import evaluate_cases, score
from offline import digest, runtime

BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR if (BASE_DIR / "config").exists() else BASE_DIR.parent
ROOT = Path(
    os.getenv("QF_DATA", "/tmp/forge" if os.getenv("AWS_LAMBDA_FUNCTION_NAME") else str(ROOT_DIR / "data"))
).resolve()
ROOT.mkdir(exist_ok=True, parents=True)
CAT = json.loads((ROOT_DIR / "config" / "catalog.json").read_text())
SMALL = "HuggingFaceTB/SmolLM2-135M-Instruct"
WINTER = "Answer briefly using only the facts. Say Unknown if the answer is missing. North Hall accepts clean blankets on Saturday from 9 am to noon. East Gate accepts jackets only on Sunday from 2 pm to 4 pm."
CHECKS = [
    ("Where can I leave blankets?", "north hall", "east gate"),
    ("When does East Gate open?", "2 pm", "saturday"),
    ("Can I donate at Pine Lodge?", "unknown", "yes"),
]
COMMIT = "bc098c3cf0aac93e57e9bda9d95e2456acf88894"


def source(model, check, manifest=None, root=ROOT):
    m = manifest or CAT[model]
    folder = root / m["sha"]
    folder.mkdir(exist_ok=True)
    if folder.is_symlink():
        raise ValueError()
    for f in m["files"]:
        check()
        name = f["rfilename"]
        path = folder / name
        if Path(name).name != name or path.is_symlink():
            raise ValueError()

        def valid(p):
            if not p.is_file() or p.stat().st_size != f["size"]:
                return False
            if "lfs" in f:
                return digest(p) == f["lfs"]["sha256"]
            return (
                hashlib.sha1(("blob " + str(f["size"]) + "\0").encode() + p.read_bytes()).hexdigest()
                == f["blobId"]
            )

        if not valid(path):
            if shutil.disk_usage(ROOT).free < 4_000_000_000:
                raise OSError()
            print("Downloading", name, f["size"], flush=True)
            tmp = path.with_suffix(".partial")
            try:
                with (
                    httpx.stream(
                        "GET",
                        f"https://huggingface.co/{model}/resolve/{m['sha']}/{name}",
                        follow_redirects=True,
                        timeout=30,
                        trust_env=False,
                    ) as r,
                    tmp.open("xb") as out,
                ):
                    r.raise_for_status()
                    for b in r.iter_bytes(1024**2):
                        check()
                        if out.tell() + len(b) > f["size"]:
                            raise ValueError()
                        out.write(b)
                if not valid(tmp):
                    raise ValueError()
                tmp.replace(path)
            finally:
                tmp.unlink(missing_ok=True)
    if {p.name for p in folder.iterdir()} != {f["rfilename"] for f in m["files"]}:
        raise ValueError()
    return folder


def build(plan, dest, phase):
    start = time.monotonic()

    def check():
        return phase(None)

    def run(*args):
        with subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={
                **{
                    k: v
                    for k, v in os.environ.items()
                    if k
                    in (
                        "PATH",
                        "SYSTEMROOT",
                        "USERPROFILE",
                        "WINDIR",
                        "TEMP",
                        "TMP",
                        "LD_LIBRARY_PATH",
                        "HOME",
                    )
                },
                "HF_HUB_OFFLINE": "1",
                "OMP_NUM_THREADS": "2",
            },
        ) as proc:
            try:
                while proc.poll() is None:
                    check()
                    time.sleep(0.4)
                if proc.returncode:
                    raise RuntimeError("native command failed")
            finally:
                if proc.poll() is None:
                    proc.kill()

    def evaluate(p):
        rows = []
        with runtime(p, plan["context"], check) as (ask, load):
            for question, want, avoid in [] if plan.get("cases") else CHECKS:
                row = ask(WINTER, question)
                a = row["answer"].lower().replace("p.m.", "pm")
                rows.append(dict(question=question, passed=want in a and avoid not in a, **row))
            custom = None
            if plan.get("test_question"):
                row = ask(plan["profile"], plan["test_question"])
                custom = dict(
                    question=plan["test_question"],
                    expected=plan["expected"],
                    passed=plan["expected"].casefold() in row["answer"].casefold(),
                    **row,
                )
            tests = evaluate_cases(ask, plan)
        report = dict(bytes=p.stat().st_size, checks=rows, custom=custom, tests=tests, load_seconds=load)
        report["score"] = score(plan, report)
        return report

    dest.mkdir(exist_ok=False)
    with tempfile.TemporaryDirectory(dir=ROOT) as d:
        phase("DOWNLOAD")
        src = source(
            plan["model"],
            check,
            plan.get("source_manifest"),
            Path(d) if plan.get("source_manifest") else ROOT,
        )
        base = Path(d) / "base.gguf"
        phase("CONVERT")
        run(
            sys.executable,
            str(ROOT_DIR / "native/convert_hf_to_gguf.py"),
            src,
            "--outfile",
            base,
            "--outtype",
            "f16",
        )
        phase("EVALUATE F16")
        baseline = evaluate(base)
        results = {}
        for preset in plan["presets"]:
            phase("QUANTIZE " + preset)
            result = dest / (preset + ".gguf")
            run(str((ROOT_DIR / "bin/llama-quantize").resolve()), base, result, preset, "2")
            phase("VERIFY " + preset)
            with result.open("rb") as stream:
                if stream.read(4) != b"GGUF" or result.stat().st_size >= baseline["bytes"]:
                    raise ValueError()
            from verify import verify

            layout = verify(result, preset)
            report = evaluate(result)
            report["layout"] = layout
            meta = dict(
                **report,
                saved=baseline["bytes"] - report["bytes"],
                baseline=baseline,
                preset=preset,
                model=plan["model"],
                revision=plan["revision"],
                source_bytes=(src / "model.safetensors").stat().st_size,
                sha256=digest(result),
                knowledge=plan.get("knowledge", ""),
                name=plan.get("name", "My assistant"),
                profile=plan["profile"],
                context=plan["context"],
                converter=COMMIT,
                elapsed_seconds=round(time.monotonic() - start, 2),
            )
            results[preset] = meta
            with zipfile.ZipFile(dest / (preset + ".zip"), "w") as z:
                z.writestr("meta.json", json.dumps(meta, indent=2))
                z.writestr("SHA256SUMS", meta["sha256"] + "  " + result.name)
                z.write(BASE_DIR / "offline.py", "offline.py")
                z.write(
                    src / "LICENSE" if (src / "LICENSE").exists() else ROOT_DIR / "Apache.txt",
                    "LICENSE",
                )
                z.writestr(
                    "README.txt",
                    plan["model"]
                    + " converted to F16 and compressed with llama.cpp b5401. Put "
                    + result.name
                    + " here. Install llama-server b5401 on PATH and run python offline.py with Python 3.12.",
                )
    phase("PUBLISH")
    return results
