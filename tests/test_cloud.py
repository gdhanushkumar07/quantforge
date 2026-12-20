import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app
import planner
import state
import worker
from cloud_ops import allowance, owned, report
from cost import price_hash


def free():
    return dict(
        accountId="123456789012",
        accountPlanType="FREE",
        accountPlanStatus="ACTIVE",
        accountPlanRemainingCredits={"amount": 100, "unit": "USD"},
        accountPlanExpirationDate=datetime.now(timezone.utc) + timedelta(days=5),
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("accountPlanType", "PAID"),
        ("accountPlanStatus", "EXPIRED"),
        ("accountPlanExpirationDate", None),
        ("accountId", "000000000000"),
        ("accountPlanRemainingCredits", {"amount": 0, "unit": "USD"}),
    ],
)
def test_free_only(field, value):
    plan = free()
    allowance(plan, "123456789012", state.now() + 3600)
    plan[field] = value
    with pytest.raises(SystemExit):
        allowance(plan, "123456789012", state.now() + 3600)


def test_check_redacted(capsys):
    class Billing:
        def client(self, name):
            return self

        def get_account_plan_state(self):
            return free()

        def get_account_settings(self):
            return {"AccountLimit": {"ConcurrentExecutions": 10}}

        def get_credits(self, **kwargs):
            assert kwargs["accountId"] == "123456789012" and kwargs["startDate"].day == 1
            return {
                "credits": [
                    {
                        "creditId": "SECRET",
                        "creditStatus": "ENABLED",
                        "applicableProductNames": ["Lambda"],
                    }
                ]
            }

    report(Billing(), "123456789012")
    output = capsys.readouterr().out
    assert "ENABLED" in output and "SECRET" not in output and "123456789012" not in output


def test_refuse_unowned_stack():
    arn = "arn:aws:cloudformation:us-east-1:123456789012:stack/qf-abc-pack/uuid"
    cf = SimpleNamespace(describe_stacks=lambda **kw: {"Stacks": [{"StackId": arn, "Tags": []}]})
    with pytest.raises(SystemExit):
        owned(cf, dict(account="123456789012", id="abc", pack=arn), "pack")


@pytest.mark.parametrize("passes", [True, False])
def test_cloud_dispatch_and_quality_gate(tmp_path, monkeypatch, passes):
    class Backend:
        row = {"version": {"S": "0"}, "payload": {"S": json.dumps({"grantdemo": 4000000})}}
        events = []
        objects = {}

        def get_item(self, **kwargs):
            return {"Item": self.row}

        def transact_write_items(self, TransactItems):
            put = TransactItems[0]["Put"]
            assert self.row["version"] == put["ExpressionAttributeValues"][":v"]
            self.row = put["Item"]

        def invoke(self, FunctionName, InvocationType, Payload):
            assert InvocationType == "Event"
            self.events.append((FunctionName, json.loads(Payload)))

        def put_object(self, Key, Body, **kwargs):
            self.objects[Key] = Body.read()

        def download_file(self, bucket, key, path):
            from pathlib import Path

            Path(path).write_bytes(self.objects[key])

    backend = Backend()
    for mod in (app, worker, state, planner):
        monkeypatch.setattr(mod, "CLOUD", True)
    for mod in (app, worker, state):
        monkeypatch.setattr(mod, "aws", lambda service: backend)
    end = str(state.now() + 3600)
    for k, v in dict(
        TABLE="local",
        BUCKET="mock",
        BUILD="Build",
        INFER="Infer",
        AWS_REGION="us-east-1",
        NO_LIABILITY_VERIFIED="true",
        DEMO_END=end,
        PRICES_UNTIL=end,
        PROJECT_CAP_USD="5",
        REVIEWED_PRICE_HASH=price_hash(),
    ).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(worker, "ROOT", tmp_path)

    def build(spec, folder, phase):
        folder.mkdir()
        file = folder / "Q4_K_M.gguf"
        file.write_bytes(b"test")
        return {"Q4_K_M": {"custom": {"passed": passes}, "sha256": worker.digest(file)}}

    monkeypatch.setattr(worker, "build", build)
    from contextlib import nullcontext

    monkeypatch.setattr(
        worker, "runtime", lambda *args: nullcontext((lambda *args: {"answer": "test"}, 0))
    )
    monkeypatch.setitem(app.app.dependency_overrides, app.owner, lambda: "demo")
    client = TestClient(app.app)

    def post(path, body):
        response = client.post(app.A + path, json=body, headers={"Idempotency-Key": state.uid()})
        assert response.is_success, response.text
        return response.json()

    p = post("/plans", dict(test_question="Where?", expected="Hall"))
    assert not backend.events
    post("/plans/" + p["id"] + "/approve", dict(hash=p["hash"], accept_license=True))
    assert len(backend.events) == 1

    def run(role):
        name, event = backend.events.pop()
        assert name == role
        monkeypatch.setenv("ROLE", role)
        worker.handler(event, None)
        worker.handler(event, None)

    run("Build")
    route = "/deployments/" + p["id"]
    current = client.get(app.A + route).json()
    assert current["reserved_micro"] > 0
    if not passes:
        assert not backend.events and current["session"] == "BLOCKED"
        # Explicit user deployment of an already-built preset is allowed after inspecting metrics.
        spec = current["spec"]
        rehost = post(
            "/plans",
            dict(
                model=spec["model"],
                profile=spec["profile"],
                context=spec["context"],
                knowledge=spec["knowledge"],
                name=spec["name"],
                minimum=spec["minimum"],
                ram=spec["ram"],
                disk=spec["disk"],
                host=True,
                reuse=current["job"],
                presets=["Q4_K_M"],
            ),
        )
        post("/plans/" + rehost["id"] + "/approve", dict(hash=rehost["hash"], accept_license=True))
        run("Infer")
        ready = client.get(app.A + "/deployments/" + rehost["id"]).json()
        assert ready["session"] == "READY" and ready["selected"] == "Q4_K_M"
        return
    run("Infer")
    assert client.get(app.A + route).json()["session"] == "READY"
    req = post(route + "/messages", {"message": "Where?"})
    run("Infer")
    assert client.get(app.A + "/requests/" + req["id"]).json()["answer"] == "test"
    post(route + "/stop", {})
    assert client.get(app.A + route).json()["session"] == "STOPPED"

def test_foundation_scope_and_drift():
    from cloud_ops import foundation

    account = "123456789012"
    scope = "12345678abcd"
    stack = {
        "StackId": f"arn:aws:cloudformation:us-east-1:{account}:stack/qf-access/abc-{scope}",
        "StackStatus": "CREATE_COMPLETE",
        "Outputs": [{"OutputKey": "Scope", "OutputValue": scope}] + [
            {"OutputKey": k, "OutputValue": k}
            for k in "Gateway Pool Client Artifacts ImageRepository StateTable StudioRole BuildRole InferRole StudioUrl".split()
        ],
    }
    cf = SimpleNamespace(describe_stacks=lambda **kw: {"Stacks": [stack]})
    receipt = foundation(cf, account)
    assert owned(cf, receipt, "pack") == stack
    with pytest.raises(SystemExit):
        foundation(cf, "000000000000")
    stack["Outputs"][-1]["OutputValue"] = "changed"
    with pytest.raises(SystemExit):
        owned(cf, receipt, "pack")
    stack["StackStatus"] = "ROLLBACK_COMPLETE"
    with pytest.raises(SystemExit):
        foundation(cf, account)


def test_foundation_policy_and_routes():
    from pathlib import Path

    foundation_template = Path("infra/bootstrap.yaml").read_text()
    deploy = foundation_template.split("  DeployPermissions:")[1].split("Outputs:")[0]
    assert "AWS::IAM::ManagedPolicy" in deploy
    assert "iam:PassRole" in deploy and "iam:PassedToService: lambda.amazonaws.com" in deploy
    assert "iam:CreateRole" not in deploy and "iam:PutRolePolicy" not in deploy
    assert "Users: [QuantForge-Deploy]" in deploy
    assert deploy.count("Resource: '*'") == 1
    assert "RouteKey: 'ANY /api/v1/{proxy+}'" in foundation_template
    assert "AuthorizationType: JWT" in foundation_template
    app_template = Path("infra/template.yaml").read_text()
    assert "AWS::IAM::" not in app_template
    assert app_template.count("Type: AWS::Lambda::Function") == 3
    for role in ["Studio", "Infer", "Build"]:
        assert f"FunctionName: qf-access-{role}" in app_template
        assert f"Role: !Ref {role}Role" in app_template
