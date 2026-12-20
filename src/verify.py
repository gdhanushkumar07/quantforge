import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR if (BASE_DIR / "native").exists() else BASE_DIR.parent
sys.path.insert(0, str(ROOT_DIR / "native/gguf-py"))
import gguf


def verify(path, preset):
    reader = gguf.GGUFReader(str(path))
    field = reader.get_field("general.file_type")
    if (
        not field
        or int(field.parts[field.data[0]][0]) != {"Q4_K_M": 15, "Q5_K_M": 17, "Q8_0": 7}[preset]
    ):
        raise ValueError("Unexpected preset")
    types = {t.tensor_type.name for t in reader.tensors}
    if len(reader.tensors) < 100 or not types.difference({"F16", "F32", "BF16"}):
        raise ValueError("Missing quantized tensors")
    return dict(tensors=len(reader.tensors), types=sorted(types))
