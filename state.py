import hashlib
import json
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager

from fastapi import HTTPException

from pipeline import CAT, ROOT

os.environ["AWS_EC2_METADATA_DISABLED"] = "true"
CLOUD = os.getenv("MODE", "local") == "aws"
if os.getenv("AWS_LAMBDA_FUNCTION_NAME") and not CLOUD and os.getenv("AWS_SAM_LOCAL") != "true":
    raise RuntimeError("local auth prohibited")


def require(condition, msg, status=409):
    if not condition:
        raise HTTPException(status, msg)


def now():
    return int(time.time())


def uid():
    return uuid.uuid4().hex


def sha(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()


def aws(service):
    require(
        CLOUD
        and os.getenv("ALLOW_AWS") == "true"
        and os.getenv("AWS_LAMBDA_FUNCTION_NAME")
        and not os.getenv("AWS_SAM_LOCAL"),
        "Cloud locked",
        503,
    )
    import boto3
    from botocore.config import Config

    return boto3.client(
        config=Config(
            signature_version="s3v4" if service == "s3" else "v4",
            retries={"total_max_attempts": 1 if service == "lambda" else 2},
            connect_timeout=3,
            read_timeout=30,
        ),
        service_name=service,
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
        aws_session_token=os.environ["AWS_SESSION_TOKEN"],
    )


@contextmanager
def transaction():
    db = None
    try:
        if CLOUD:
            client = aws("dynamodb")
            key = dict(TableName=os.environ["TABLE"], Key={"pk": {"S": "demo"}})
            row = client.get_item(**key, ConsistentRead=True).get("Item", {})
            old = row.get("payload", {}).get("S", "{}")
        else:
            db = sqlite3.connect(ROOT / "jobs.db", timeout=15)
            db.execute("CREATE TABLE IF NOT EXISTS demo(id INTEGER PRIMARY KEY,payload TEXT)")
            db.execute("BEGIN IMMEDIATE")
            old = (db.execute("SELECT payload FROM demo").fetchone() or ["{}"])[0]
        s = json.loads(old)
        yield s
        new = json.dumps(s)
        if new == old:
            return
        if CLOUD:
            require(len(new) < 380000, "Demo storage full", 503)
            try:
                client.transact_write_items(
                    TransactItems=[
                        {
                            "Put": dict(
                                TableName=key["TableName"],
                                Item={**key["Key"], "payload": {"S": new}, "version": {"S": uid()}},
                                ConditionExpression="version = :v"
                                if row
                                else "attribute_not_exists(pk)",
                                **({"ExpressionAttributeValues": {":v": row["version"]}} if row else {}),
                            )
                        }
                    ]
                )
            except client.exceptions.TransactionCanceledException:
                raise HTTPException(409, "Concurrent update, retry")
        else:
            db.execute("INSERT OR REPLACE INTO demo VALUES(1,?)", (new,))
            db.commit()
    finally:
        if db:
            db.close()


def gate(s):
    require(not s.get("kill"), "Emergency stop active", 503)
    if CLOUD:
        require(
            os.getenv("NO_LIABILITY_VERIFIED") == "true"
            and now() < int(os.getenv("DEMO_END", "0"))
            and now() < int(os.getenv("PRICES_UNTIL", "0")),
            "AWS eligibility or pricing unverified",
            503,
        )


def enqueue(s, p, kind, question=""):
    gate(s)
    i = uid()
    s[i] = dict(
        id=i,
        owner=p["owner"],
        plan=p["id"],
        kind=kind,
        status="QUEUED",
        phase="WAITING",
        created=now(),
        deadline=now() + (600 if kind == "build" else 90),
        question=question,
    )
    return s[i]


def active(s):
    return [
        r
        for r in s.values()
        if isinstance(r, dict) and r.get("status") in ["RUNNING", "QUEUED", "CANCEL_REQUESTED"]
    ]


def recover(s):
    for r in active(s):
        if now() >= r["deadline"] or s.get("kill"):
            r["status"] = "TIMED_OUT" if not s.get("kill") else "CANCELLED"
            if r["kind"] != "build":
                s[r["plan"]]["session"] = "STOPPED"


def validate(p):
    require(
        p["hash"] == sha(p["spec"])
        and p["spec"]["manifest"] == sha(p["spec"].get("source_manifest") or CAT[p["spec"]["model"]]),
        "Changed plan or source",
    )


def dispatch(r):
    if CLOUD:
        with transaction() as s:
            gate(s)
            record = s[r["id"]]
            if (
                record["status"] != "QUEUED"
                or record.get("attempts", 0) >= 2
                or now() < record.get("next_dispatch", 0)
            ):
                return
            record.update(attempts=record.get("attempts", 0) + 1, next_dispatch=now() + 30)
        aws("lambda").invoke(
            FunctionName=os.environ["BUILD" if r["kind"] == "build" else "INFER"],
            InvocationType="Event",
            Payload=json.dumps({"id": r["id"]}).encode(),
        )


def reconcile():
    with transaction() as s:
        recover(s)
        pending = [r for r in active(s) if r["status"] == "QUEUED"]
    for r in pending:
        dispatch(r)
