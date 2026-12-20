"""Update the existing one-hour demo without replacing the pool, data, or spending grants."""

import json
import secrets
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))
sys.path.insert(0, str(ROOT_DIR / "scripts"))

from cloud_ops import CAP, RECEIPT, allowance, check, outputs, owned, push, save, session_for, tags  # noqa: E402
from cost import price_hash  # noqa: E402
from providers import PARAM  # noqa: E402


def release():
    r = json.loads(RECEIPT.read_text())
    check(
        sys.argv[1:] == ["--approve", "FREE-5USD-60MIN-" + price_hash()],
        "Review the current price table.",
    )
    check(r.get("provider_parameter") == PARAM, "Run provider_sync.py --upload first")
    s = session_for("winter-demo", r["account"])
    cf = s.client("cloudformation")

    def verify():
        allowance(s.client("freetier").get_account_plan_state(), r["account"], time.time() + 7200)
        check(owned(cf, r, "pack")["StackStatus"] == "UPDATE_COMPLETE", "Check the updated access stack")
        stack = owned(cf, r, "studio")
        check(
            stack["StackStatus"] in ("CREATE_COMPLETE", "UPDATE_COMPLETE", "UPDATE_ROLLBACK_COMPLETE")
            and outputs(stack) == r["studio_outputs"],
            "Review the studio stack first",
        )
        row = s.client("dynamodb").get_item(
            TableName=r["studio_outputs"]["StateTable"], Key={"pk": {"S": "demo"}}, ConsistentRead=True
        )["Item"]
        data = json.loads(row["payload"]["S"])
        check(not data.get("kill") and data.get("held", 0) < CAP * 800000, "Demo stopped or spent")
        check(
            not any(
                isinstance(x, dict) and x.get("status") in ("QUEUED", "RUNNING", "CANCEL_REQUESTED")
                for x in data.values()
            ),
            "A job is active",
        )
        return stack

    verify()
    tag = r["id"] + "-" + secrets.token_hex(4)
    for target in ["worker", "api"]:
        subprocess.run(
            [
                "docker",
                "build",
                "--platform",
                "linux/amd64",
                "--provenance=false",
                "--target",
                target,
                "-t",
                f"quantforge-{target}:{tag}",
                ".",
            ],
            check=True,
        )
    verify()
    r.setdefault("releases", []).append(tag)
    save(r)
    images = push(s, r["pack_outputs"]["ImageRepository"], r, tag)
    stack = verify()
    end = int(time.time()) + 7200
    updates = dict(
        ApiImage=images["api"],
        WorkerImage=images["worker"],
        PriceHash=price_hash(),
        EndTime=str(end),
        Cap=str(CAP),
    )
    params = [
        dict(
            ParameterKey=x["ParameterKey"],
            **(
                {"ParameterValue": updates[x["ParameterKey"]]}
                if x["ParameterKey"] in updates
                else {"UsePreviousValue": True}
            ),
        )
        for x in stack["Parameters"]
    ]
    print("Updating studio in place. Existing usage retained.", flush=True)
    cf.update_stack(
        StackName=r["studio"],
        TemplateBody=(ROOT_DIR / "infra" / "template.yaml").read_text(),
        Parameters=params,
        Tags=tags(r),
    )
    cf.get_waiter("stack_update_complete").wait(
        StackName=r["studio"], WaiterConfig={"Delay": 7, "MaxAttempts": 100}
    )
    updated = owned(cf, r, "studio")
    check(outputs(updated) == r["studio_outputs"], "Unexpected output change")
    r.update(images=images, end=end)
    save(r)
    print("Release verified", datetime.fromtimestamp(end, timezone.utc).isoformat())


if __name__ == "__main__":
    try:
        release()
    except Exception as error:
        print(
            "Update stopped",
            type(error).__name__,
            getattr(error, "response", {}).get("Error", {}).get("Code", ""),
        )
        sys.exit(1)
