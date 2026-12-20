import os
import re
import shutil
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from mangum import Mangum
from pydantic import Field

import providers
from coach import explain, route
from pipeline import ROOT
from planner import Form, Input, recommend
from state import (
    CLOUD,
    active,
    aws,
    dispatch,
    enqueue,
    gate,
    now,
    recover,
    require,
    sha,
    transaction,
    uid,
    validate,
)

app = FastAPI(
    docs_url=None if CLOUD else "/docs", redoc_url=None, openapi_url=None if CLOUD else "/openapi.json"
)
handler = Mangum(app, lifespan="off")
A = "/api/v1"
BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR if (BASE_DIR / "web").exists() else BASE_DIR.parent


@app.middleware("http")
async def protect(req: Request, call_next):
    if int(req.headers.get("content-length", "0")) > (
        2000000 if req.url.path.endswith("/documents") else 64000
    ):
        return JSONResponse({"detail": "Body too large"}, 413)
    if not CLOUD and req.url.hostname not in ["localhost", "127.0.0.1", "testserver"]:
        return JSONResponse({}, 403)
    if (
        req.method == "POST"
        and req.headers.get("origin")
        and req.headers["origin"] != "https://" + req.headers["host"]
        and (CLOUD or req.headers["origin"] != "http://" + req.headers["host"])
    ):
        return JSONResponse({}, 403)
    res = await call_next(req)
    res.headers.update(
        {
            "cache-control": "no-store",
            "content-security-policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob:; connect-src 'self' https://*.amazonaws.com; frame-ancestors 'none'; object-src 'none'",
            "referrer-policy": "no-referrer",
        }
    )
    return res


@app.exception_handler(RequestValidationError)
async def invalid(req, exc):
    return JSONResponse({"detail": "Check input fields and limits"}, 422)


@app.post(A + "/documents")
async def documents(request: Request):
    import io

    from pypdf import PdfReader

    owner(request)
    raw = await request.body()
    require(0 < len(raw) <= 2000000, "Use a PDF or text file up to 2 MB", 422)
    try:
        if raw.startswith(b"%PDF-"):
            pdf = PdfReader(io.BytesIO(raw))
            if pdf.is_encrypted or len(pdf.pages) > 30:
                raise ValueError()
            content = ""
            for i, page_ in enumerate(pdf.pages, 1):
                text = (page_.extract_text() or "").strip()
                if text:
                    content += f"Page {i} " + text + "\n"
                if len(content) > 10000:
                    break
        else:
            content = raw.decode("utf-8-sig")
        if not content.strip() or "\x00" in content:
            raise ValueError()
    except Exception:
        require(
            False, "Use a readable text PDF up to 30 pages or UTF-8 text. Scanned pages need OCR.", 422
        )
    return dict(text=content[:10000], truncated=len(content) > 10000)


@app.get("/")
def page():
    return FileResponse(ROOT_DIR / "web" / "index.html")


@app.get("/ui.js")
def script():
    return FileResponse(ROOT_DIR / "web" / "ui.js", media_type="text/javascript")


@app.get("/style.css")
def css():
    return FileResponse(ROOT_DIR / "web" / "style.css", media_type="text/css")


@app.get(A + "/health")
def health():
    return dict(
        mode="AWS" if CLOUD else "LOCAL",
        client=os.getenv("CLIENT", "") if CLOUD else "",
        region=os.getenv("AWS_REGION", "") if CLOUD else "",
    )


def owner(request: Request):
    if CLOUD:
        c = (
            request.scope.get("aws.event", {})
            .get("requestContext", {})
            .get("authorizer", {})
            .get("jwt", {})
            .get("claims", {})
        )
        require(
            c.get("token_use") == "access"
            and c.get("iss") == os.environ["ISSUER"]
            and c.get("client_id") == os.environ["CLIENT"]
            and int(c.get("exp", 0)) > now()
            and "aws.cognito.signin.user.admin" in c.get("scope", "").split()
            and c.get("sub"),
            "Invalid access token",
            401,
        )
        groups = c.get("cognito:groups", [])
        if isinstance(groups, str):
            groups = groups.strip("[]").replace(",", " ").split()
        request.state.admin = "admins" in groups
        return c["sub"]
    u = request.headers.get("x-demo-user", "demo")
    require(u in ["demo", "guest"], "Unknown demo user", 401)
    request.state.admin = u == "demo"
    return u


U = Depends(owner)


def owned(s, i, u, kind):
    r = s.get(i)
    require(isinstance(r, dict) and r.get("owner") == u and r.get("kind") in kind, "Not found", 404)
    return r


def rows(s, u, k):
    return [r for r in s.values() if isinstance(r, dict) and r.get("owner") == u and r.get("kind") == k][
        ::-1
    ]


def intent(req, u, body, s):
    key = req.headers.get("Idempotency-Key", "")
    require(1 <= len(key) <= 100, "Idempotency-Key required", 422)
    i = "key" + sha([u, key])
    h = sha([req.url.path, body])
    require(s.get(i, {}).get("hash", h) == h, "Key already used")
    return s.setdefault(i, dict(hash=h))


@app.get(A + "/me")
@app.get(A + "/usage")
def me(u=U):
    with transaction() as s:
        recover(s)
        return dict(
            owner=u,
            **health(),
            end=int(os.getenv("DEMO_END", "0")) if CLOUD else None,
            remaining_micro=min(
                s.get("grant" + u, 0),
                max(0, int(os.getenv("PROJECT_CAP_USD", "0")) * 800000 - s.get("held", 0)),
            )
            if CLOUD
            else 0,
            killed=s.get("kill", False),
            cap_usd=os.getenv("PROJECT_CAP_USD", "0") if CLOUD else "0",
            latest=next(iter(rows(s, u, "plan")), None),
            last_chat=max(
                (x for x in rows(s, u, "conversation") if x["expires"] > now() and not x.get("plan_id")),
                key=lambda x: x["expires"],
                default=None,
            ),
            tokens_reserved=s.get("tokens" + u + str(now() // 86400), 0),
        )


@app.get(A + "/hf/search")
def search(q: str = "", u=U):
    if not q.strip():
        return dict(models=[])
    require(len(q) <= 90, "Search term too long", 422)
    return dict(models=providers.discovery(q))


@app.get(A + "/hf/models/{org}/{name}")
def inspect(org: str, name: str, u=U):
    return providers.resolve(org + "/" + name)


@app.post(A + "/recommendations")
def options(f: Form, u=U):
    return recommend(f)


@app.get(A + "/agent/providers")
def provider_list(u=U):
    import providers

    with transaction() as s:
        gate(s)
        counts = {
            k: max(0, providers.LIMIT - s.get("agent:" + k + ":" + str(now() // 86400), 0))
            for k in providers.MODELS
        }
    return {
        k: dict(name=providers.NAMES[k], model=providers.MODELS[k], remaining=counts[k])
        for k in providers.configured()
    }


@app.post(A + "/agent/chat")
def chat(f: providers.Turn, request: Request, u=U):
    text = f.message.strip()
    require(text, "Enter a message.", 422)
    require(f.consent, "Confirm sending this conversation to Gemini.", 422)
    body = f.model_dump()
    with transaction() as s:
        gate(s)
        key = intent(request, u, body, s)
        if "id" in key:
            require(key["id"] in s, "Conversation expired.", 409)
            return s[key["id"]]
        for old in rows(s, u, "conversation"):
            if old["expires"] <= now():
                del s[old["id"]]
        prior = owned(s, f.previous, u, ["conversation", "plan"]) if f.previous else {}
        if prior.get("kind") == "conversation":
            require(prior["expires"] > now(), "Conversation expired. Start a new chat.", 409)
        dialog = prior.get("dialog", [])[-8:]
        if f.choice is not None:
            require(
                not f.prepare and f.choice <= len(prior.get("ranking", [])),
                "Choose a listed model.",
                422,
            )
        if f.prepare:
            require(
                prior.get("kind") == "conversation" and not prior.get("plan_id"),
                "Start with a task in chat.",
                422,
            )
        context = {
            "candidates": [
                dict(number=n, model=item["model"]) for n, item in enumerate(prior.get("ranking", []), 1)
            ]
        }
        current = (
            prior
            if prior.get("spec")
            else owned(s, prior["plan_id"], u, ["plan"])
            if prior.get("plan_id")
            else {}
        )
        if current:
            context["plan_status"] = current["status"]
            context["hosting"] = current["session"]
            previous = current["spec"]
            context["previous_plan"] = {
                k: previous[k] for k in ("model", "cases", "presets", "host", "profile")
            }
        if current.get("job"):
            job = owned(s, current["job"], u, ["build"])
            context["job_status"] = job["status"]
            context["scores"] = {
                k: dict(before=v["baseline"].get("score"), after=v.get("score"))
                for k, v in job.get("results", {}).items()
            }
    if f.choice is not None:
        decision = providers.Brief(selection=f.choice, reply=prior["brief"]["reply"])
        spec = providers.select(f, prior, decision)
        model = spec["model"]
        return save_plan(
            request, u, body, spec, dialog=dialog + [dict(user=model), dict(assistant=decision.reply)]
        )
    creds = providers.configured().get("gemini")
    require(creds, "Gemini is unavailable. No model selected.", 503)
    remaining = providers.reserve("gemini", u, sha([u, request.headers["Idempotency-Key"]]))
    dialog = dialog + [dict(user=text)]
    brief = providers.advise(
        dict(
            prepare_requested=f.prepare,
            dialog=dialog,
            reference_attached=bool(f.knowledge),
            earlier=prior.get("brief"),
            **context,
        ),
        creds,
    )
    if brief.selection is not None:
        spec = providers.select(f, prior, brief)
        return save_plan(
            request, u, body, spec, dialog=dialog + [dict(assistant=brief.reply)], remaining=remaining
        )
    ranking = []
    notice = (
        "The proposed action could not be verified. No changes were made." if brief._discarded else ""
    )
    if brief.query.strip() and brief.tests and brief.instructions.strip():
        query = brief.query.strip()
        if re.fullmatch(providers.REPO, query) and not any(
            query.casefold() in msg.get("user", "").casefold() for msg in dialog
        ):
            query = query.split("/")[-1]
        ranking = providers.discovery(query)
        if ranking and not re.fullmatch(providers.REPO, query):
            limits = Form()
            for msg in dialog:
                if "user" in msg:
                    limits.message = msg["user"]
                    providers.device_limits(limits)
            bits = {"Q4_K_M": 5.6, "Q5_K_M": 6.6, "Q8_0": 8.7}
            for item in ranking:
                item["estimated_bytes"] = sum(
                    int(item.get("params", 0) * bits[q] / 8) + 10_000_000 for q in brief.presets
                )
            ranking = [item for item in ranking if item["estimated_bytes"] <= limits.disk * 1e9]
            if not ranking:
                notice = "No results within the disk limit."
        if not ranking and not notice:
            notice = "No compatible Hugging Face results for this search."
    elif brief.query or brief.action in ("prepare", "search") or f.prepare:
        notice = "No build proposed. A verifiable question and expected answer are required."
    if ranking and (f.prepare or brief.action == "prepare"):
        draft = dict(ranking=ranking, brief=brief.model_dump(), dialog=dialog)
        decision = providers.Brief(selection=1, reply=brief.reply)
        spec = providers.select(f, draft, decision)
        return save_plan(
            request, u, body, spec, dialog=dialog + [dict(assistant=brief.reply)], remaining=remaining
        )
    with transaction() as s:
        gate(s)
        key = intent(request, u, body, s)
        if "id" in key:
            require(key["id"] in s, "Conversation expired.", 409)
            return s[key["id"]]
        i = key["id"] = uid()
        s[i] = dict(
            id=i,
            owner=u,
            kind="conversation",
            expires=now() + 1800,
            dialog=dialog + [dict(assistant=brief.reply)],
            plan_id=current.get("id") if not brief.query else None,
            brief=brief.model_dump() if brief.query else prior.get("brief", brief.model_dump()),
            action=brief.action,
            notice=notice,
            reply=brief.reply,
            ranking=ranking if brief.query else prior.get("ranking", []),
            show_results=bool(ranking),
            remaining=remaining,
        )
        return s[i]


@app.post(A + "/plans")
def propose(f: Form, request: Request, u=U):
    body = f.model_dump()
    manifest = None
    if f.reuse:
        with transaction() as s:
            job = owned(s, f.reuse, u, ["build"])
            original = s[job["plan"]]["spec"]
            manifest = original.get("source_manifest")
    spec = route(f) if f.automatic and not f.reuse else recommend(f, manifest)
    if f.reuse:
        for field in ("profile", "knowledge", "cases", "minimum", "name", "context", "kv_bytes"):
            spec[field] = original[field]
    return save_plan(request, u, body, spec, f)


def save_plan(request, u, body, spec, f=None, dialog=None, remaining=None):
    with transaction() as s:
        key = intent(request, u, body, s)
        if "id" in key:
            require(key["id"] in s, "Conversation expired.", 409)
            return s[key["id"]]
        if dialog:
            gate(s)
        if f and f.reuse:
            job = owned(s, f.reuse, u, ["build"])
            require(
                job["status"] == "SUCCEEDED"
                and f.host
                and len(f.presets) == 1
                and f.presets[0] in job["results"]
                and job["results"][f.presets[0]].get("score", {}).get("percent", 100)
                >= (
                    s[job["plan"]]["spec"]["minimum"]
                    if job["results"][f.presets[0]].get("score", {}).get("basis") == "requirements"
                    else 0
                )
                and s[job["plan"]]["spec"]["model"] == f.model,
                "Invalid reuse",
            )
        for old in rows(s, u, "plan"):
            if old["status"] == "PENDING":
                old["status"] = "SUPERSEDED"
        i = key["id"] = uid()
        spec.update(owner=u, expires=now() + 900, id=i)
        s[i] = dict(
            id=i,
            owner=u,
            kind="plan",
            spec=spec,
            hash=sha(spec),
            status="PENDING",
            history=[],
            session="OFF",
            mode="Gemini" if dialog else "Manual plan",
            dialog=dialog or [],
            goal=dialog[0]["user"][:400] if dialog else "",
            reply=dialog[-1]["assistant"] if dialog else explain(spec),
            remaining=remaining,
        )
        return s[i]


@app.get(A + "/plans/{i}")
@app.get(A + "/agent/chats/{i}")
@app.get(A + "/deployments/{i}")
def details(i: str, u=U):
    if CLOUD:
        from state import reconcile

        reconcile()
    with transaction() as s:
        recover(s)
        p = owned(s, i, u, ["plan"])
        if p.get("until", now() + 1) <= now():
            p["session"] = "STOPPED"
        if p["status"] == "PENDING" and p["spec"]["expires"] <= now():
            p["status"] = "EXPIRED"
        return p


@app.get(A + "/jobs")
def jobs(u=U):
    with transaction() as s:
        recover(s)
        return rows(s, u, "build")[:20]


@app.get(A + "/deployments")
def sessions(u=U):
    return [p for p in plans(u) if p["session"] != "OFF"]


@app.get(A + "/plans")
def plans(u=U):
    with transaction() as s:
        return rows(s, u, "plan")[:20]


@app.get(A + "/jobs/{i}")
@app.get(A + "/requests/{i}")
def operation(i: str, u=U):
    if CLOUD:
        from state import reconcile

        reconcile()
    with transaction() as s:
        recover(s)
        return owned(s, i, u, ["build", "warmup", "message"])


class Approval(Input):
    hash: str
    accept_license: bool


@app.post(A + "/plans/{i}/approve", status_code=202)
def approve(i: str, a: Approval, request: Request, u=U):
    with transaction() as s:
        recover(s)
        p = owned(s, i, u, ["plan"])
        spec = p["spec"]
        intent(request, u, a.model_dump(), s)
        require(a.hash == p["hash"] and a.accept_license, "Check plan hash and license")
        if "operation" in p:
            return s[p["operation"]]
        gate(s)
        validate(p)
        require(now() < spec["expires"], "Expired", 410)
        require(p["status"] == "PENDING" and not active(s), "Plan inactive or worker busy")
        require(
            not spec["host"]
            or not any(
                x.get("until", 0) > now() and x["session"] != "STOPPED" for x in rows(s, u, "plan")
            ),
            "Stop existing preview first",
        )
        n = 0 if spec["reuse"] else len(spec["presets"])
        day = "daily" + u + str(now() // 86400)
        require(s.get(day, 0) + n <= 3, "Daily build limit reached", 429)
        s[day] = s.get(day, 0) + n
        if CLOUD:
            require(
                now() + (900 if spec["host"] else 0) + (0 if spec["reuse"] else 600) + 120
                < int(os.environ["DEMO_END"]),
                "Not enough demo time remaining",
                410,
            )
            from cost import estimate

            current = estimate(spec["host"], bool(spec["reuse"]))
            require(
                current == spec["aws_estimate"] and current["eligible"],
                "Incomplete billing coverage",
                503,
            )
            cost = current["reserve_micro_usd"]
            cap = int(os.getenv("PROJECT_CAP_USD", "0")) * 1000000
            require(
                cost > 0 and cost + s.get("held", 0) <= cap * 8 // 10 and s.get("grant" + u, 0) >= cost,
                "Unfunded",
                429,
            )
            s["held"] = s.get("held", 0) + cost
            s["grant" + u] -= cost
            p["reserved_micro"] = cost
        else:
            require(shutil.disk_usage(ROOT).free > 5_000_000_000, "Need 5 GB working space", 422)
        r = enqueue(s, p, "warmup" if spec["reuse"] else "build")
        p.update(operation=r["id"], job=spec["reuse"] or r["id"], status="APPROVED", downloads=6)
        if spec["reuse"]:
            p.update(session="STARTING", until=now() + 900, left=spec.get("prompts", 5))
    dispatch(r)
    return r


class Question(Input):
    poster: bool = False
    message: str = Field(min_length=1, max_length=300)


@app.post(A + "/deployments/{i}/messages", status_code=202)
def message(i: str, q: Question, request: Request, u=U):
    with transaction() as s:
        recover(s)
        p = owned(s, i, u, ["plan"])
        k = intent(request, u, q.model_dump(), s)
        if "id" in k:
            return s[k["id"]]
        require(p.get("until", 0) > now() and p["session"] != "STOPPED", "Session closed", 410)
        require(p["session"] == "READY" and not active(s), "Worker busy")
        require(p["left"] > 0, "Quota used", 429)
        p["left"] -= 1
        p["session"] = "GENERATING"
        r = enqueue(s, p, "message", q.message)
        r["poster"] = q.poster
        k["id"] = r["id"]
    dispatch(r)
    return r


@app.post(A + "/plans/{i}/reject")
def reject(i: str, u=U):
    with transaction() as s:
        p = owned(s, i, u, ["plan"])
        require(p["status"] == "PENDING", "Not pending")
        p["status"] = "REJECTED"
        return p


def cancel_op(r):
    if r["status"] == "QUEUED":
        r["status"] = "CANCELLED"
    elif r["status"] == "RUNNING":
        r["status"] = "CANCEL_REQUESTED"


@app.post(A + "/jobs/{i}/cancel")
def cancel(i: str, u=U):
    with transaction() as s:
        r = owned(s, i, u, ["build"])
        cancel_op(r)
        return r


@app.post(A + "/deployments/{i}/stop")
def stop(i: str, u=U):
    with transaction() as s:
        p = owned(s, i, u, ["plan"])
        require(p["session"] != "OFF", "No preview")
        p["session"] = "STOPPED"
        for r in active(s):
            if r["plan"] == i:
                cancel_op(r)
        return p


class Export(Input):
    preset: str
    extension: str


@app.post(A + "/jobs/{i}/download-url")
def download(i: str, d: Export, request: Request, u=U):
    with transaction() as s:
        gate(s)
        j = owned(s, i, u, ["build"])
        p = s[j["plan"]]
        require(
            j["status"] == "SUCCEEDED" and d.preset in j["results"] and d.extension in ["zip", "gguf"],
            "Unavailable",
        )
        k = intent(request, u, d.model_dump(), s)
        if "until" not in k:
            require(p["downloads"] > 0, "Download limit", 429)
            p["downloads"] -= 1
            k["until"] = min(now() + 55, int(os.environ["DEMO_END"]) if CLOUD else now() + 55)
        require(k["until"] > now(), "Grant expired", 410)
        name = d.preset + "." + d.extension
        if CLOUD:
            return dict(
                url=aws("s3").generate_presigned_url(
                    "get_object",
                    Params={"Bucket": os.environ["BUCKET"], "Key": "artifacts/" + i + "/" + name},
                    ExpiresIn=k["until"] - now(),
                )
            )
        return FileResponse(ROOT / i / name, filename=name)


@app.get(A + "/admin/stats")
def stats(request: Request, u=U):
    require(request.state.admin, "Forbidden", 403)
    with transaction() as s:
        return dict(active=len(active(s)), held=s.get("held", 0), kill=s.get("kill", False))


@app.post(A + "/admin/killswitch")
def kill(enabled: bool, request: Request, u=U):
    require(request.state.admin, "Forbidden", 403)
    with transaction() as s:
        s["kill"] = enabled
        s["audit" + uid()] = [u, now(), enabled]
        recover(s)
        if enabled:
            for p in list(s.values()):
                if isinstance(p, dict) and p.get("until") and "session" in p:
                    p["session"] = "STOPPED"
        return dict(kill=enabled)
