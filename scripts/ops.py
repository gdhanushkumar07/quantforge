"""Offline inventory by default. No ambient SDK session."""

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))
sys.path.insert(0, str(ROOT_DIR / "scripts"))

from cost import estimate  # noqa: E402

os.environ["AWS_EC2_METADATA_DISABLED"] = "true"


def inventory():
    return dict(
        locked=True,
        personal_allowance_usd=0,
        services=[
            "Cognito pool + app client",
            "HTTP API",
            "Lambda API, build, inference",
            "DynamoDB on demand",
            "S3 artifacts, packaging",
            "ECR private",
            "CloudWatch logs",
            "IAM execution roles",
        ],
        limits="1 job at once, 600s build, 6 x 90s inference, 6 file grants",
        cost=estimate(),
        cleanup=[
            "disable admission",
            "drain worker deadlines",
            "verify resource IDs and both ownership tags",
            "empty dedicated storage and registry",
            "delete application then packaging stack",
            "audit logs and residual charges",
        ],
    )


def preflight(args):
    if not (
        args.profile
        and args.profile != "default"
        and re.fullmatch("[0-9]{12}", args.account or "")
        and args.region == "us-east-1"
    ):
        raise SystemExit("Explicit temporary profile, expected account and us-east-1 required")
    import time

    from cloud_ops import allowance, report, session_for

    session = session_for(args.profile, args.account)
    allowance(report(session, args.account), args.account, time.time() + 7200)
    print("Free balance check passed. Still locked pending manual service and price review.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command",
        choices=["inventory", "preflight", "bootstrap", "audit", "teardown"],
        default="inventory",
        nargs="?",
    )
    for arg in ("profile", "account", "region"):
        parser.add_argument("--" + arg)
    args = parser.parse_args()
    if args.command == "preflight":
        preflight(args)
    else:
        print(json.dumps(inventory(), indent=2))
        print(
            "Dry run only. Cloud state unknown. Deployment receipt present:",
            Path("data/deployment.json").exists(),
        )


if __name__ == "__main__":
    main()
