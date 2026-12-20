"""Explicit operator-only account checks. No SDK session at import time."""

import argparse
import base64
import getpass
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from cost import estimate, price_hash  # noqa: E402

REGION = "us-east-1"
CAP = 25
RECEIPT = Path("data/deployment.json")
os.environ["AWS_EC2_METADATA_DISABLED"] = "true"
os.environ["AWS_IGNORE_CONFIGURED_ENDPOINT_URLS"] = "true"


def check(condition, reason):
    if not condition:
        raise SystemExit("Locked. " + reason)


def allowance(plan, account, until):
    credits = plan.get("accountPlanRemainingCredits") or {}
    expiry = plan.get("accountPlanExpirationDate")
    check(
        plan.get("accountId") == account
        and plan.get("accountPlanType") == "FREE"
        and plan.get("accountPlanStatus") == "ACTIVE",
        "An active Free account plan is required.",
    )
    check(expiry and expiry.timestamp() > until + 86400, "Plan expiry must allow cleanup time.")
    check(
        credits.get("unit") == "USD" and Decimal(str(credits.get("amount", 0))) >= CAP * 2,
        f"Need a verified Free plan balance of at least ${CAP * 2} for this ${CAP} demo policy.",
    )


def session_for(profile, account):
    import boto3

    check(
        profile and profile.lower() != "default" and re.fullmatch("[0-9]{12}", account or ""),
        "Use a named temporary profile and expected account.",
    )
    session = boto3.Session(profile_name=profile, region_name=REGION)
    creds = session.get_credentials()
    check(creds and creds.get_frozen_credentials().token, "Temporary session required.")
    identity = session.client("sts").get_caller_identity()
    check(
        identity["Account"] == account
        and identity["Arn"] == f"arn:aws:iam::{account}:user/QuantForge-Deploy",
        "Expected the QuantForge-Deploy IAM user in the selected account.",
    )
    return session


def report(session, account):
    plan = session.client("freetier").get_account_plan_state()
    print(
        "Plan",
        plan.get("accountPlanType"),
        plan.get("accountPlanStatus"),
        "expires",
        plan.get("accountPlanExpirationDate"),
        "remaining",
        plan.get("accountPlanRemainingCredits"),
    )
    start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    try:
        response = session.client("billing").get_credits(
            accountId=account, startDate=start, payerAccountFlag=False
        )
        print("Individual credits this month (do not add these to the plan balance)")
        for c in response["credits"]:
            print(
                c.get("creditStatus"),
                c.get("remainingAmount"),
                "estimated",
                c.get("estimatedAmount"),
                "expires",
                c.get("endDate"),
                "products",
                c.get("applicableProductNames"),
                "shared",
                c.get("accountHasCreditSharingEnabled"),
            )
    except Exception:
        print("Individual credits unknown. Check Billing > Credits manually.")
    limits = session.client("lambda").get_account_settings()["AccountLimit"]
    print(
        "Lambda regional concurrency",
        limits["ConcurrentExecutions"],
        "Memory eligibility must be checked separately.",
    )
    check(
        limits.get("UnreservedConcurrentExecutions", limits["ConcurrentExecutions"]) >= 2,
        "Insufficient unreserved API and worker capacity.",
    )
    return plan


def save(receipt):
    RECEIPT.parent.mkdir(exist_ok=True)
    tmp = RECEIPT.with_suffix(".tmp")
    tmp.write_text(json.dumps(receipt, indent=2))
    tmp.replace(RECEIPT)


def tags(receipt):
    return [{"Key": "project", "Value": "quantforge"}, {"Key": "demo", "Value": receipt["id"]}]


def outputs(stack):
    return {x["OutputKey"]: x["OutputValue"] for x in stack.get("Outputs", [])}


def foundation(cf, account):
    stack = cf.describe_stacks(StackName="qf-access")["Stacks"][0]
    out = outputs(stack)
    arn = stack["StackId"]
    scope = out.get("Scope", "")
    check(
        arn.startswith(f"arn:aws:cloudformation:{REGION}:{account}:stack/qf-access/")
        and re.fullmatch("[a-f0-9]{12}", scope)
        and arn.endswith("-" + scope)
        and stack["StackStatus"] in ("CREATE_COMPLETE", "UPDATE_COMPLETE")
        and all(
            out.get(k)
            for k in (
                "Gateway",
                "Pool",
                "Client",
                "Artifacts",
                "ImageRepository",
                "StateTable",
                "StudioRole",
                "BuildRole",
                "InferRole",
                "StudioUrl",
            )
        ),
        "Verify qf-access stack identity, status and outputs.",
    )
    return dict(account=account, id=scope, pack=arn, pack_outputs=out, external_pack=True)


def owned(cf, r, role):
    arn = r[role]
    if role == "pack" and r.get("external_pack"):
        current = foundation(cf, r["account"])
        check(all(r[k] == v for k, v in current.items()), "Foundation mismatch")
        return cf.describe_stacks(StackName=arn)["Stacks"][0]
    prefix = f"arn:aws:cloudformation:{REGION}:{r['account']}:stack/qf-{r['id']}-{role}/"
    check(arn.startswith(prefix), "Stack identity mismatch")
    stack = cf.describe_stacks(StackName=arn)["Stacks"][0]
    check(stack["StackId"] == arn and all(t in stack["Tags"] for t in tags(r)), "Stack tags mismatch")
    return stack


def create(cf, r, role, path, params):
    result = cf.create_stack(
        StackName=f"qf-{r['id']}-{role}",
        TemplateBody=Path(path).read_text(),
        Tags=tags(r),
        Parameters=[dict(ParameterKey=k, ParameterValue=str(v)) for k, v in params.items()],
        TimeoutInMinutes=15,
    )
    r[role] = result["StackId"]
    save(r)
    print("Deployment receipt saved for", role, "scope", r["id"])
    cf.get_waiter("stack_create_complete").wait(
        StackName=r[role], WaiterConfig={"Delay": 8, "MaxAttempts": 120}
    )
    r[role + "_outputs"] = outputs(owned(cf, r, role))
    save(r)
    return r[role + "_outputs"]


def push(session, uri, r, release=None):
    check(uri.startswith(r["account"] + ".dkr.ecr." + REGION + ".amazonaws.com/"), "Registry mismatch")
    ecr = session.client("ecr")
    token = ecr.get_authorization_token()["authorizationData"][0]
    password = base64.b64decode(token["authorizationToken"]).split(b":", 1)[1]
    images = {}
    with tempfile.TemporaryDirectory() as config:

        def docker(*args, **kw):
            subprocess.run(["docker", "--config", config, *args], check=True, **kw)

        docker("login", "--username", "AWS", "--password-stdin", uri.split("/")[0], input=password)
        for target in ["api", "worker"]:
            tag = target + "-" + (release or r["id"])
            docker("tag", "quantforge-" + target + ":" + (release or r["id"]), uri + ":" + tag)
            docker("push", uri + ":" + tag, stdout=subprocess.DEVNULL)
            digest = ecr.describe_images(
                repositoryName=uri.split("/", 1)[1], imageIds=[{"imageTag": tag}]
            )["imageDetails"][0]["imageDigest"]
            check(re.fullmatch("sha256:[a-f0-9]{64}", digest), "Image digest missing")
            images[target] = uri + "@" + digest
    return images


def deploy(session, account, approval):
    check(not RECEIPT.exists(), "Resolve existing deployment receipt first.")
    check(
        approval == "FREE-5USD-60MIN-" + price_hash(),
        "Separate scoped approval and price review required.",
    )
    allowance(report(session, account), account, time.time() + 7200)
    cf = session.client("cloudformation")
    r = foundation(cf, account)
    check(
        not RECEIPT.with_name("retired-" + r["id"] + ".json").exists(),
        "Retired demo. Remove the old foundation before creating a new one.",
    )
    for target in ["api", "worker"]:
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
                "quantforge-" + target + ":" + r["id"],
                ".",
            ],
            check=True,
        )
    check(
        input(
            "After verifying coverage, quotas and cleanup, type CREATE FREE DEMO to authorize image pushes and the application stack: "
        )
        == "CREATE FREE DEMO",
        "Cancelled",
    )
    allowance(report(session, account), account, time.time() + 7200)
    boot = outputs(owned(cf, r, "pack"))
    save(r)
    images = push(session, boot["ImageRepository"], r)
    r["images"] = images
    r["end"] = int(time.time()) + 3600
    save(r)
    allowance(report(session, account), account, r["end"])
    out = create(
        cf,
        r,
        "studio",
        str(ROOT_DIR / "infra" / "template.yaml"),
        dict(
            Gateway=boot["Gateway"],
            Users=boot["Pool"],
            Client=boot["Client"],
            Records=boot["StateTable"],
            Files=boot["Artifacts"],
            StudioRole=boot["StudioRole"],
            BuildRole=boot["BuildRole"],
            InferRole=boot["InferRole"],
            ApiImage=images["api"],
            WorkerImage=images["worker"],
            Enabled="true",
            Cap=CAP,
            EndTime=r["end"],
            PriceHash=price_hash(),
        ),
    )
    print(
        "Created",
        out["StudioUrl"],
        "end UTC",
        datetime.fromtimestamp(r["end"], timezone.utc),
        "scope",
        r["id"],
    )
    invite(session, r)


def temporary_password():
    import sys

    if sys.stdin.isatty():
        return getpass.getpass("Choose a new temporary Cognito password locally (hidden): ")
    # A redirected CLI cannot securely collect a password from stdin.
    import tkinter as tk
    from tkinter import simpledialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        while True:
            password = simpledialog.askstring(
                "QuantForge demo - volunteer",
                "Choose a temporary password for the volunteer app login.\n"
                "Use 12-64 characters with uppercase, lowercase, a digit and a symbol.\n"
                "Do not reuse your AWS password. Save this for the first sign-in.",
                show="*",
                parent=root,
            )
            check(password is not None, "Invitation cancelled. Use invite to resume.")
            if re.fullmatch(r"[!-~]{12,64}", password) and all(
                re.search(x, password) for x in ("[A-Z]", "[a-z]", "[0-9]", "[!@#$%&*?]")
            ):
                return password
            from tkinter import messagebox

            messagebox.showwarning(
                "Choose another password",
                "Use 12-64 printable ASCII characters without spaces, including upper and lower case, a digit and one of !@#$%&*?",
                parent=root,
            )
    finally:
        root.destroy()


def invite(session, r):
    check(time.time() < r["end"], "Expired")
    allowance(report(session, r["account"]), r["account"], r["end"])
    out = outputs(owned(session.client("cloudformation"), r, "studio"))
    check(out == r["studio_outputs"], "Inventory mismatch")
    cognito = session.client("cognito-idp")
    user = dict(UserPoolId=out["Pool"], Username="volunteer")
    password = temporary_password()
    check(len(password) >= 12, "Use at least 12 characters.")
    try:
        cognito.admin_create_user(**user, MessageAction="SUPPRESS", TemporaryPassword=password)
    except cognito.exceptions.UsernameExistsException:
        print("Existing user retained. Password unchanged.")
    sub = next(
        x["Value"] for x in cognito.admin_get_user(**user)["UserAttributes"] if x["Name"] == "sub"
    )
    cognito.admin_add_user_to_group(**user, GroupName="admins")
    session.client("dynamodb").put_item(
        TableName=out["StateTable"],
        Item={
            "pk": {"S": "demo"},
            "payload": {"S": json.dumps({"grant" + sub: CAP * 800000})},
            "version": {"S": secrets.token_hex(16)},
        },
        ConditionExpression="attribute_not_exists(pk)",
    )
    print("Single demo allowance initialized. Sign in as volunteer.")


def audit(session, r, remove=False):
    cf = session.client("cloudformation")
    if r.get("external_pack"):
        owned(cf, r, "pack")
    for role in ["studio", "pack"]:
        if role not in r or r.get(role + "_deleted"):
            continue
        stack = owned(cf, r, role)
        print(role, stack["StackStatus"])
        if not remove:
            continue
        if stack["StackStatus"] != "DELETE_COMPLETE":
            out = outputs(stack)
            check(
                out == r.get(role + "_outputs", {})
                and stack["StackStatus"]
                in (
                    "CREATE_COMPLETE",
                    "UPDATE_COMPLETE",
                    "UPDATE_ROLLBACK_COMPLETE",
                    "ROLLBACK_COMPLETE",
                    "DELETE_FAILED",
                ),
                "Inventory drift or stack still changing. Review CloudFormation.",
            )
            if role == "studio" and out:
                db = session.client("dynamodb")
                key = dict(TableName=out["StateTable"], Key={"pk": {"S": "demo"}})
                old = db.get_item(**key, ConsistentRead=True).get("Item")
                if old:
                    s = json.loads(old["payload"]["S"])
                    s["kill"] = True
                    db.update_item(
                        **key,
                        UpdateExpression="SET payload=:p, version=:n",
                        ConditionExpression="version=:v",
                        ExpressionAttributeValues={
                            ":v": old["version"],
                            ":p": {"S": json.dumps(s)},
                            ":n": {"S": secrets.token_hex(16)},
                        },
                    )
                    remaining = max(
                        [0]
                        + [
                            op["deadline"] - time.time() + 70
                            for op in s.values()
                            if isinstance(op, dict)
                            and op.get("status") in ("RUNNING", "CANCEL_REQUESTED", "QUEUED")
                        ]
                    )
                    if remaining > 0:
                        time.sleep(remaining)
            bucket = out.get("Artifacts") or out.get("DeploymentBucket")
            if r.get("external_pack") and role == "studio":
                # Empty the bucket only after all functions have been removed.
                bucket = None
            if bucket:
                s3 = session.client("s3")
                args = dict(Bucket=bucket, ExpectedBucketOwner=r["account"])
                actual = s3.get_bucket_tagging(**args)["TagSet"]
                check(all(t in actual for t in tags(r)), "Bucket ownership mismatch")
                for page in s3.get_paginator("list_multipart_uploads").paginate(**args):
                    for upload in page.get("Uploads", []):
                        check(upload["Key"].startswith("artifacts/"), "Unexpected multipart upload")
                        s3.abort_multipart_upload(**args, Key=upload["Key"], UploadId=upload["UploadId"])
                for page in s3.get_paginator("list_objects_v2").paginate(**args):
                    for obj in page.get("Contents", []):
                        check(obj["Key"].startswith("artifacts/"), "Unexpected storage object")
                        s3.delete_object(**args, Key=obj["Key"])
            if role == "pack" and out:
                ecr = session.client("ecr")
                name = out["ImageRepository"].split("/", 1)[1]
                repo = ecr.describe_repositories(repositoryNames=[name])["repositories"][0]
                check(
                    repo["repositoryUri"] == out["ImageRepository"]
                    and all(
                        t in ecr.list_tags_for_resource(resourceArn=repo["repositoryArn"])["tags"]
                        for t in tags(r)
                    ),
                    "Repository ownership mismatch",
                )
                for page in ecr.get_paginator("list_images").paginate(repositoryName=name):
                    for image in page["imageIds"]:
                        check(
                            image.get("imageTag")
                            in [
                                target + "-" + version
                                for target in ("api", "worker")
                                for version in [r["id"], *r.get("releases", [])]
                            ],
                            "Unexpected image",
                        )
                        result = ecr.batch_delete_image(repositoryName=name, imageIds=[image])
                        check(not result.get("failures"), "ECR cleanup incomplete. Keep the receipt.")
            if role == "pack" and r.get("external_pack"):
                if r.get("provider_parameter"):
                    key = r["provider_parameter"]
                    check(key == "/quantforge/qf-access/providers", "Unexpected parameter path")
                    ssm = session.client("ssm")
                    try:
                        ssm.delete_parameter(Name=key)
                    except ssm.exceptions.ParameterNotFound:
                        pass
                    del r["provider_parameter"]
                    save(r)
                print("Storage cleared. Administrator must delete qf-access in CloudFormation.")
                continue
            cf.delete_stack(StackName=r[role])
            cf.get_waiter("stack_delete_complete").wait(StackName=r[role])
        r[role + "_deleted"] = True
        save(r)
    if remove:
        RECEIPT.replace(RECEIPT.with_name("retired-" + r["id"] + ".json"))
        print("Application cleanup completed. Verify foundation removal and delayed billing manually.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=["inventory", "check", "foundation", "deploy", "invite", "audit", "remove"],
        nargs="?",
        default="inventory",
    )
    parser.add_argument("--profile")
    parser.add_argument("--account")
    parser.add_argument("--approval", default="")
    args = parser.parse_args()
    if args.action == "inventory":
        print(
            "OFFLINE. Free plan only. us-east-1. $5 internal cap. 60 minutes from app stack creation. Review prices.json",
            price_hash(),
            estimate(),
        )
        return
    session = session_for(args.profile, args.account)
    if args.action == "check":
        allowance(report(session, args.account), args.account, time.time() + 7200)
        print(
            "Free plan balance check passed. Verify eligible services, regional quotas and prices. No deployment authorized."
        )
    elif args.action == "foundation":
        foundation(session.client("cloudformation"), args.account)
        print("Foundation ready. No images pushed or functions created by this check.")
    elif args.action == "deploy":
        deploy(session, args.account, args.approval)
    else:
        r = json.loads(RECEIPT.read_text())
        check(r["account"] == args.account, "Wrong account")
        if args.action != "audit":
            check(args.approval == args.action + "-" + r["id"], "Supply scoped approval")
        if args.action == "invite":
            invite(session, r)
        else:
            audit(session, r, args.action == "remove")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit(
            "Stopped: "
            + type(exc).__name__
            + ". Review permissions, local prerequisites and deployment receipt."
        ) from None
