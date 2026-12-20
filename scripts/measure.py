import json
import sys
import tempfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from pipeline import CAT, ROOT, WINTER, build  # noqa: E402

for model in sorted(CAT):
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        report = build(
            dict(model=model, profile=WINTER, context=1024, presets=["Q4_K_M"]),
            Path(tmp) / "test",
            lambda x: print(x, flush=True) if x else None,
        )
        (ROOT_DIR / "config" / (model.split("/")[0] + ".json")).write_text(json.dumps(report, indent=2))
