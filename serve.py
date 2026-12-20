import os
import subprocess
import sys
from pathlib import Path

import uvicorn

if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    src = root / "src"
    sys.path.insert(0, str(src))
    os.environ["PYTHONPATH"] = str(src) + os.pathsep + os.environ.get("PYTHONPATH", "")
    os.environ.update(MODE="local", ALLOW_AWS="false", PROJECT_CAP_USD="0")
    worker = subprocess.Popen([sys.executable, str(src / "worker.py")])
    try:
        uvicorn.run(
            "app:app",
            host="0.0.0.0" if os.getenv("IN_CONTAINER") else "127.0.0.1",
            port=8777,
            access_log=False,
        )
    finally:
        worker.terminate()
        worker.wait()
