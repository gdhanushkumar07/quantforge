"""Windows-only operator helper. Keys never go on the command line, into Docker or receipts."""

import ctypes
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))
sys.path.insert(0, str(ROOT_DIR / "scripts"))

from cloud_ops import RECEIPT, allowance, check, owned, session_for  # noqa: E402
from providers import MODELS, PARAM, generate  # noqa: E402
from state import now  # noqa: E402


def credential(provider):
    class Blob(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("data", ctypes.c_void_p)]

    raw = bytes.fromhex(Path(f"data/{provider}.dpapi").read_text(encoding="ascii").strip())
    buf = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.addressof(buf))
    dest = Blob()
    check(
        ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(source), None, None, None, None, 1, ctypes.byref(dest)
        ),
        "Use the original Windows user.",
    )
    try:
        config = json.loads(ctypes.string_at(dest.data, dest.length).decode("utf-16-le"))
        check(config["free"] is True, "Confirm free plan first.")
        return config
    finally:
        ctypes.memset(dest.data, 0, dest.length)
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dest.data))


def sync(upload):
    r = json.loads(RECEIPT.read_text())
    session = session_for("winter-demo", r["account"])
    plan = session.client("freetier").get_account_plan_state()
    allowance(plan, r["account"], now() + 7200)
    stack = owned(session.client("cloudformation"), r, "pack")
    print("Foundation:", stack["StackStatus"])
    keys = {}
    for provider in MODELS:
        if Path(f"data/{provider}.dpapi").exists():
            keys[provider] = credential(provider)
            sample = generate(
                provider,
                keys[provider],
                'Reply only with the JSON object {"ready":true}.',
                planning=False,
            )
            check(sample.get("ready") is True, "Invalid test response")
            print(provider, MODELS[provider], "responded")
    check(keys, "No credentials")
    if upload:
        check(stack["StackStatus"] == "UPDATE_COMPLETE", "Update qf-access first.")
        client = session.client("ssm")
        result = client.put_parameter(
            Name=PARAM, Type="SecureString", Tier="Standard", Value=json.dumps(keys), Overwrite=True
        )
        print("SecureString stored. Version", result["Version"])
        r["provider_parameter"] = PARAM
        import cloud_ops

        cloud_ops.save(r)


if __name__ == "__main__":
    try:
        sync(sys.argv[1:] == ["--upload"])
    except Exception as exc:
        print(
            type(exc).__name__,
            getattr(exc, "detail", ""),
            getattr(exc, "response", {}).get("Error", {}).get("Code", ""),
        )
        sys.exit(1)
