import os
import subprocess
import sys

import uvicorn

if __name__ == "__main__":
    os.environ.update(MODE="local", ALLOW_AWS="false", PROJECT_CAP_USD="0")
    worker = subprocess.Popen([sys.executable, "worker.py"])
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
