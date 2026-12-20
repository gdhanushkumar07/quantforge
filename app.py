import os
import re
import shutil

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from mangum import Mangum
from pydantic import Field

from coach import explain, route
from pipeline import CAT, ROOT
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
    return FileResponse("index.html")


@app.get("/ui.js")
def script():
    return FileResponse("ui.js", media_type="text/javascript")


@app.get("/style.css")
def css():
    return FileResponse("style.css", media_type="text/css")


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
            tokens_reserved=s.get("tokens" + u + str(now() // 86400), 0),
        )


@app.get(A + "/hf/search")
def search(q: str = "", tested: bool = True, u=U):
    options = [
        dict(
            model=k,
            revision=m["sha"],
            params=m["params"],
            license=m["license"],
            task="text-generation",
            weights=m["files"][
                next(i for i, x in enumerate(m["files"]) if x["rfilename"] == "model.safetensors")
            ]["size"],
            support="Pinned catalog",
        )
        for k, m in sorted(CAT.items())
        if q.lower() in k.lower() or q == "text-generation"
    ]
    if not tested and len(q) <= 80:
        try:
            r = httpx.get(
                "https://huggingface.co/api/models",
                params={"search": q, "pipeline_tag": "text-generation", "limit": 5},
                timeout=3,
                trust_env=False,
            )
            options.extend(
                dict(model=x["id"], support="Unreviewed, inspection only")
                for x in r.json()
                if x["id"] not in CAT
            )
        except Exception:
            return dict(models=options, warning="Hub unavailable")
    return dict(models=options[:5])


@app.get(A + "/hf/models/{org}/{name}")
def inspect(org: str, name: str, u=U):
    k = org + "/" + name
    require(bool(re.fullmatch(r"[\w.-]+/[\w.-]+", k)) and ".." not in k, "Invalid repo", 422)
    if k in CAT:
        return CAT[k]
    try:
        x = httpx.get("https://huggingface.co/api/models/" + k, timeout=4, trust_env=False).json()
        return dict(
            model=x["id"],
            revision=x["sha"],
            task=x.get("pipeline_tag"),
            license=x.get("cardData", {}).get("license"),
            support="Unreviewed, build disabled",
        )
    except Exception:
        require(False, "Hub unavailable", 503)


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
@app.post(A + "/plans")
def propose(f: Form, request: Request, u=U):
    import providers

    ai = request.url.path.endswith("/chat")
    body = f.model_dump()
    info = {}
    if ai:
        if re.fullmatch(r"(yes |please )?(approve|stop|jobs|status|credits)", f.message.strip(), re.I):
            return dict(reply="Use the owner controls below. No action taken.")
        require(
            f.consent and f.provider and f.message.strip() and not f.reuse,
            "Choose Gemini or Cloudflare and confirm sending the request first.",
            422,
        )
        prior = {}
        with transaction() as s:
            key = intent(request, u, body, s)
            if "id" in key:
                return s[key["id"]]
            if "answer" in key:
                return key["answer"]
            if f.previous:
                prev = owned(s, f.previous, u, ["plan"])
                prior = dict(
                    model=prev["spec"]["model"],
                    presets=prev["spec"]["presets"],
                    goal=prev.get("goal", "")[:400],
                )
                if prev.get("job"):
                    job = owned(s, prev["job"], u, ["build"])
                    prior["scores"] = {
                        k: dict(before=v["baseline"].get("score"), after=v.get("score"))
                        for k, v in job.get("results", {}).items()
                    }
        creds = providers.configured().get(f.provider)
        require(creds, "Selected provider is not configured. No other provider was called.", 503)
        remaining = providers.reserve(f.provider, u, sha([u, request.headers["Idempotency-Key"]]))
        hub = providers.discovery(f.message)
        spec, info = providers.advise(f, hub["models"], prior, creds)
        info.update(remaining=remaining, hub=hub)
    else:
        spec = route(f) if f.automatic else recommend(f)
    with transaction() as s:
        key = intent(request, u, body, s)
        if "id" in key:
            return s[key["id"]]
        if ai:
            gate(s)
            if spec is None:
                key["answer"] = info
                return info
        if f.reuse:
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
            mode=info.get("mode", "Manual plan"),
            goal=f.message[:400] if ai else "",
            reply=info.get("reply") or explain(spec),
            hub=info.get("hub"),
            remaining=info.get("remaining"),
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
