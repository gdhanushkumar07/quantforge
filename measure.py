import json
import tempfile
from pathlib import Path

from pipeline import CAT, ROOT, WINTER, build

for model in sorted(CAT):
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        report = build(
            dict(model=model, profile=WINTER, context=1024, presets=["Q4_K_M"]),
            Path(tmp) / "test",
            lambda x: print(x, flush=True) if x else None,
        )
        Path(model.split("/")[0] + ".json").write_text(json.dumps(report, indent=2))
