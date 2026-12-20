"""Run in the worker container with --network none and a read-only artifact mount."""

import os
import subprocess
import sys
import zipfile
from pathlib import Path

os.environ["PATH"] = "/app/bin:" + os.environ["PATH"]
subprocess.run(
    ["python", "native/convert_hf_to_gguf.py", "--help"], check=True, stdout=subprocess.DEVNULL
)
subprocess.run(["bin/llama-quantize", "--help"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
kit = Path("/artifact/Q4_K_M.zip")
with zipfile.ZipFile(kit) as bundle:
    for name in ["meta.json", "offline.py"]:
        bundle.extract(name, "/tmp")
Path("/tmp/Q4_K_M.gguf").symlink_to("/artifact/Q4_K_M.gguf")
subprocess.run(
    [sys.executable, "offline.py"],
    cwd="/tmp",
    input="Where can I leave blankets?\n\n",
    text=True,
    check=True,
)
