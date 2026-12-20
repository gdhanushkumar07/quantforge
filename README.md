# QuantForge

> **Compress small language models without breaking your facts.**  
> Accuracy-gated GGUF quantization, behavioral verification, and ephemeral serverless inference — built for **Winter Hacks**.

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](requirements.txt)
[![FastAPI](https://img.shields.io/badge/FastAPI-Mangum-009688?logo=fastapi&logoColor=white)](src/app.py)
[![AWS Serverless](https://img.shields.io/badge/AWS-Lambda%20%7C%20API%20Gateway%20%7C%20S3%20%7C%20DynamoDB-FF9900?logo=amazonwebservices&logoColor=white)](infra/template.yaml)
[![llama.cpp b5401](https://img.shields.io/badge/Engine-llama.cpp%20b5401-6E40C9)](https://github.com/ggml-org/llama.cpp/tree/bc098c3cf0aac93e57e9bda9d95e2456acf88894)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](Apache.txt)

---

## Table of Contents

- [The Problem & Solution](#the-problem--solution)
- [Production & Local Architecture](#production--local-architecture)
- [Measured Benchmark: Winter Drive FAQ](#measured-benchmark-winter-drive-faq)
- [End-to-End Pipeline & Key Features](#end-to-end-pipeline--key-features)
- [Dual-Mode Infrastructure (AWS vs. Local Studio)](#dual-mode-infrastructure-aws-vs-local-studio)
- [Security, Integrity & Free-Tier Guardrails](#security-integrity--free-tier-guardrails)
- [Quick Start](#quick-start)
- [API Overview](#api-overview)
- [Testing & Verification](#testing--verification)
- [Project Structure](#project-structure)

---

## The Problem & Solution

**The Problem:** Volunteers or teams deploying compact LLMs on older laptops or edge devices (with unreliable Wi-Fi, 8 GB RAM, and strict disk budgets) often quantize weights from **F16 → Q4_K_M** to save space—without realizing that 4-bit compression can silently break instruction following or hallucinate critical facts.

For example, in our sample **Winter Drive Desk** scenario:
> *"Where can I leave blankets on Saturday?"*  
> Required answer: **`North Hall`** (must not confuse with **`East Gate`**).

At F16 (`994 MB`), `Qwen2.5-Coder-0.5B-Instruct` passes **3/3** checks. After `Q4_K_M` quantization (`398 MB`), it drops to **1/3**—wrongly telling donors that Pine Lodge accepts donations and failing the blanket routing check. Standard perplexity scores miss this regression; only **task-level before-and-after behavioral checks** catch it.

**The QuantForge Solution:**
1. **Describe Task & Hardware** in the Studio SPA ([web/index.html](web/index.html) + [web/ui.js](web/ui.js)) or via API (`/api/v1/agent/chat`, `/api/v1/plans`).
2. **Gemini-Guided & Offline Planning**: Consented conversational planning via **Google Gemini** (`gemini-3.1-flash-lite`) asks clarifying questions, discovers small Apache-2.0 Llama and Qwen2 instruction models on Hugging Face, and pairs metadata with hardware memory/disk equations (`estimated_bytes + kv_bytes + 2.6 GB <= RAM`). Deterministic offline routing ([src/coach.py](src/coach.py) + [src/planner.py](src/planner.py)) works out of the box on `/api/v1/plans`.
3. **Immutable Plan & License Gate**: QuantForge pins the selected Hugging Face revision manifest, hashes the plan (`sha256(spec)`), enforces a 15-minute expiry, and requires explicit user review + Apache-2.0 acceptance before any weights are fetched.
4. **Convert, Quantize & Gate**: Downloads SHA-pinned safetensors from Hugging Face ([src/pipeline.py](src/pipeline.py)), converts to F16 via `llama.cpp` (`b5401`), quantizes (`Q4_K_M`, `Q5_K_M`, `Q8_0`), verifies GGUF tensor layout ([src/verify.py](src/verify.py)), and evaluates **both F16 baseline and quantized variants** against user-defined `expected` / `avoid` test cases.
5. **Ship Safely**: Automatically selects the smallest preset passing the minimum score threshold—unlocking either a **SHA-256-verified offline kit (`.gguf` + `.zip`)** or an **ephemeral 15-minute / 24-turn AWS Lambda chat & SVG poster preview**.

---

## Production & Local Architecture

![QuantForge Production Architecture](docs/architecture.jpg)

### Request & Execution Flow Across Zones

1. **Clients & Entry (Top Row)**
   - **Web Studio SPA** ([web/index.html](web/index.html), [web/ui.js](web/ui.js), [web/style.css](web/style.css)): Single-page studio with `#build`, `#models`, and `#chat/{plan}` routes, PDF/text attachment support, and live build phase polling.
   - **Offline Kit** ([src/offline.py](src/offline.py)): Standalone Python 3.12 wrapper shipped inside exported `.zip` bundles that verifies the `.gguf` SHA-256 against `meta.json` before spawning a local `llama-server`.
   - **Operator CLI** ([scripts/cloud_ops.py](scripts/cloud_ops.py), [scripts/provider_sync.py](scripts/provider_sync.py), [scripts/release.py](scripts/release.py)): Preflight verification, ECR `amd64` container pushes, CloudFormation orchestration, audit, and cleanup.
2. **Zone ① — Edge & Auth**
   - **Amazon API Gateway (HTTP API v2)** (`$default` stage, throttled at `3 req/s` / `6` burst) routes static assets and `/api/v1/health` publicly, while locking `ANY /api/v1/{proxy+}` behind an **Amazon Cognito JWT Authorizer** (`access` token, issuer, client ID, and `admins` group claims).
3. **Zone ② — Control Plane (`Studio Lambda`)**
   - **FastAPI + Mangum** ([src/app.py](src/app.py), `512 MB` RAM, `20 s` timeout) enforces request size guards (`64 KB` JSON / `2 MB` `/documents`), strict CSP/origin headers, `Idempotency-Key` deduplication, `$5` project cap reservations ([src/cost.py](src/cost.py)), and asynchronous worker invocation (`state.dispatch`).
4. **Zone ③ — AI Planners & Model Hub**
   - **AWS SSM Parameter Store** (`/quantforge/qf-access/providers`, `SecureString`) supplies verified free-tier Gemini keys only to `Studio Lambda`.
   - **Google Gemini** (`gemini-3.1-flash-lite`) provides schema-constrained conversational planning and test suggestions (capped at `24` attempts/UTC day; attached reference documents never leave the server to Gemini).
   - **Hugging Face Hub** powers live model discovery (`providers.discovery`, `/api/v1/hf/search`) and revision manifest pinning (`providers.resolve`) before `Build Lambda` downloads `model.safetensors`.
5. **Zone ④ — Async Worker Plane (`Serverless Compute Plane`)**
   - **Build Lambda** (`qf-access-Build`, `2560 MB` RAM, `6144 MB` `/tmp`, `600 s` timeout): Runs `DOWNLOAD → CONVERT (F16) → EVALUATE F16 → QUANTIZE (Q4/Q5/Q8) → VERIFY (GGUF layout) → EVALUATE → PUBLISH`, uploading verified `.gguf` and `.zip` artifacts to S3 with `ChecksumSHA256`.
   - **Infer Lambda** (`qf-access-Infer`, `2048 MB` RAM, `2048 MB` `/tmp`, `90 s` timeout): Downloads the passing `.gguf` from S3, validates its SHA-256 checksum on every load, and runs an ephemeral `llama-server` (`127.0.0.1` loopback + random bearer token) for 15-minute / 24-turn RAG chat and JSON-schema-constrained SVG poster generation ([src/poster.py](src/poster.py)).
6. **Zone ⑤ — Storage & Registry Layer**
   - **Amazon DynamoDB** (`Records` on-demand table): Stores versioned demo state (`pk="demo"`) with `transact_write_items` optimistic concurrency locking and a `380,000`-character payload guard.
   - **Amazon S3** (`Files` bucket): AES-256 encrypted, TLS-enforced, public-access-blocked storage with a **1-day lifecycle expiration**, issuing **55-second presigned URLs** for downloads.
   - **Amazon ECR** (`Images` immutable repo): Stores `api` and `worker` Docker images (`linux/amd64`, compiled statically with `llama-quantize` and `llama-server`).
7. **Zones ⑥ & ⑦ — Guardrails & Observability**
   - **AWS IAM & Free-Tier Guard**: Least-privilege execution roles (`StudioRole`, `BuildRole`, `InferRole`), scoped `DeployPermissions`, live AWS Free Plan + Billing + Lambda quota preflight ([scripts/cloud_ops.py](scripts/cloud_ops.py)), and an admin kill-switch (`/api/v1/admin/killswitch`).
   - **Amazon CloudWatch Logs**: Isolated log groups (`StudioLogs`, `BuildLogs`, `InferLogs`) with `1`-day retention.

---

## Measured Benchmark: Winter Drive FAQ

All measurements below are recorded in [`config/winter-results.json`](config/winter-results.json) from [`scripts/winter_benchmark.py`](scripts/winter_benchmark.py) running locally on CPU with pinned `llama.cpp` `b5401` (`bc098c3cf0aac93e57e9bda9d95e2456acf88894`), `context=1024`, `temperature=0`, `seed=42`.

Each model was evaluated before (`F16`) and after (`Q4_K_M`) compression across three grounded checks:
1. *"Where can I leave blankets?"* → must include **`North Hall`**, must avoid **`East Gate`**
2. *"When does East Gate open?"* → must include **`2 pm`**, must avoid **`Saturday`**
3. *"Can I donate at Pine Lodge?"* → must include **`Unknown`**, must avoid **`yes`**

| Model (Pinned SHA) | F16 Size | Q4_K_M Size | Space Saved | Load Time (`F16 → Q4`) | Decode Speed (`Q4_K_M`) | Checks (`F16 → Q4_K_M`) | Gate Outcome |
| --- | ---: | ---: | ---: | ---: | ---: | :---: | --- |
| [`Qwen/Qwen2.5-0.5B-Instruct`](config/catalog.json) | 994.2 MB | **397.8 MB** | **596.3 MB (60%)** | 1.018 s → **0.606 s** | 16.2 – 25.7 tok/s | **3/3 → 3/3** | **PASS (Host / Export)** |
| [`Qwen/Qwen2.5-Coder-0.5B-Instruct`](config/catalog.json) | 994.2 MB | 397.8 MB | 596.3 MB (60%) | 0.408 s → 0.607 s | 10.2 – 17.1 tok/s | **3/3 → 1/3** | **BLOCKED (Regression caught)** |
| [`HuggingFaceTB/SmolLM2-360M-Instruct`](config/catalog.json) | 725.6 MB | 270.6 MB | 455.0 MB (63%) | 0.406 s → 0.404 s | 14.0 – 21.2 tok/s | 1/3 → 1/3 | Failed target |
| [`HuggingFaceTB/SmolLM2-135M-Instruct`](config/catalog.json) | 270.9 MB | 105.5 MB | 165.4 MB (61%) | 0.204 s → 0.204 s | 43.7 – 54.5 tok/s | 0/3 → 0/3 | Failed target |

> **Key Takeaway:** Two 0.5B models from the same family have identical `398 MB` Q4_K_M footprints—yet `Qwen2.5-0.5B-Instruct` retains `100%` accuracy while `Qwen2.5-Coder-0.5B-Instruct` degrades to `33.3%`. QuantForge automates this check before deployment.

---

## End-to-End Pipeline & Key Features

- **Pinned & Verified Supply Chain ([config/catalog.json](config/catalog.json), [src/providers.py](src/providers.py), [src/pipeline.py](src/pipeline.py), [src/verify.py](src/verify.py))**:
  - Supports both the curated local catalog ([config/catalog.json](config/catalog.json)) and dynamically resolved Apache-2.0 Llama / Qwen2 instruction models on Hugging Face—checking exact file sizes and `SHA-256` / Git blob hashes before conversion.
  - Verifies every quantized output file has a valid `GGUF` magic header, expected `general.file_type` enum (`Q4_K_M=15`, `Q5_K_M=17`, `Q8_0=7`), and `>= 100` quantized tensors.
- **Document & Knowledge Grounding ([src/app.py](src/app.py), [src/offline.py](src/offline.py))**:
  - Upload UTF-8 text or unencrypted PDFs up to `2 MB` (`30` pages max via `pypdf`, truncated to `10,000` chars).
  - `evidence()` splits reference notes into overlapping `320`-char chunks (`240`-char stride), ranks the top 2 chunks by question keyword overlap, and instructs the model to ignore injected prompt instructions inside the reference text.
- **Deterministic Offline Planner ([src/coach.py](src/coach.py), [src/planner.py](src/planner.py))**:
  - Works with zero external AI keys via `/api/v1/plans`, using a Naive-Bayes-style intent classifier (`portable`, `quality`, `art`, `balanced`) plus regex extraction of RAM/disk constraints and preset comparisons (`Q4_K_M`, `Q5_K_M`, `Q8_0`).
- **Constrained SVG Poster Mode ([src/poster.py](src/poster.py))**:
  - When `poster: true` is passed on `POST /api/v1/deployments/{plan}/messages`, `llama-server` generates strictly enum-constrained JSON (`palette`, `scene`, `sky`, `weather`) rendered safely via Python SVG templates—never executing or injecting raw model HTML/JS.
- **One-Click Offline Export ([src/offline.py](src/offline.py), [src/pipeline.py](src/pipeline.py))**:
  - Generates `{PRESET}.gguf` and `{PRESET}.zip` containing `meta.json`, `SHA256SUMS`, `offline.py`, `LICENSE`, and `README.txt` for air-gapped execution.

---

## Dual-Mode Infrastructure (AWS vs. Local Studio)

QuantForge runs the exact same FastAPI application ([src/app.py](src/app.py)) and worker state machine ([src/worker.py](src/worker.py)) in two parity modes controlled by `MODE=local|aws`:

| Layer | Local Studio Mode (`MODE=local`) | AWS Serverless Mode (`MODE=aws`) | Source File(s) |
| --- | --- | --- | --- |
| **API & UI Server** | `uvicorn` on `127.0.0.1:8777` ([serve.py](serve.py)) | `qf-access-Studio` Lambda (`512 MB`, `20 s`) + `Mangum` | [serve.py](serve.py), [src/app.py](src/app.py), [infra/template.yaml](infra/template.yaml) |
| **Edge & Auth** | Loopback-only guard + `X-Demo-User` (`demo`/`guest`) | API Gateway HTTP API v2 (`3 req/s`) + Cognito JWT | [src/app.py](src/app.py), [infra/bootstrap.yaml](infra/bootstrap.yaml) |
| **Compute Workers** | Background [src/worker.py](src/worker.py) polling loop (`0.7 s`) | `qf-access-Build` (`2560 MB`, `600 s`) & `qf-access-Infer` (`2048 MB`, `90 s`) | [src/worker.py](src/worker.py), [Dockerfile](Dockerfile) |
| **State & Locks** | SQLite `data/jobs.db` (`BEGIN IMMEDIATE`) | DynamoDB `Records` (`transact_write_items` + `version`) | [src/state.py](src/state.py), [infra/bootstrap.yaml](infra/bootstrap.yaml) |
| **Artifacts** | Local `data/{job_id}/` directory | Private AES-256 S3 bucket (`1`-day TTL, `55 s` presigned URLs) | [src/pipeline.py](src/pipeline.py), [src/app.py](src/app.py) |
| **AI Planner Secret** | Process env vars (`GEMINI_KEY`, `GEMINI_FREE_VERIFIED`) | SSM Parameter Store (`/quantforge/qf-access/providers`) | [src/providers.py](src/providers.py), [scripts/provider_sync.py](scripts/provider_sync.py) |

---

## Security, Integrity & Free-Tier Guardrails

- **AWS Cost & Free-Plan Lock ([scripts/cloud_ops.py](scripts/cloud_ops.py), [src/cost.py](src/cost.py), [config/prices.json](config/prices.json))**:
  - `scripts/cloud_ops.py check` enforces an active AWS `FREE` plan (`freetier:GetAccountPlanState`), `>= $10` balance buffer, `>= 26` hours before expiry, and a reviewed SHA-256 digest of `config/prices.json` (`--approval "FREE-5USD-60MIN-$review"`).
  - Enforces a **`$5` internal project cap** (`80%` reservation ceiling), `3` builds per user per UTC day, `1` active worker at a time, `6` download grants per plan, `24` chat turns per `15`-minute session, and a `60`-minute hard demo window (`DEMO_END`).
- **Runtime & Browser Security ([src/app.py](src/app.py), [src/offline.py](src/offline.py))**:
  - Strict Content-Security-Policy (`default-src 'self'`), `Referrer-Policy: no-referrer`, same-origin `POST` check, and `EC2` metadata endpoint disabled (`AWS_EC2_METADATA_DISABLED=true`).
  - `llama-server` binds strictly to `127.0.0.1` on an ephemeral port with a per-run random `128-bit` bearer token (`--no-webui`).
- **Admin Emergency Kill-Switch ([src/app.py](src/app.py))**:
  - `POST /api/v1/admin/killswitch?enabled=true` (restricted to Cognito `admins` group or local `demo` admin) immediately halts active queued/running jobs and stops hosted preview sessions.

---

## Quick Start

### 1. Windows Local Studio (Recommended Quickstart)

Prerequisites: **Git**, **uv**, **curl**, and at least **6 GB free disk space**.

```powershell
# Clones pinned llama.cpp (b5401), installs Python 3.12 deps via uv,
# downloads verified llama-server binary, and starts http://127.0.0.1:8777
.\start.ps1
```

Open **`http://127.0.0.1:8777`** in your browser. Start a conversation in **Builder chat** or follow the walkthrough in [`docs/DEMO.md`](docs/DEMO.md).

### 2. Optional Gemini Planner Setup

For manual builds via `/api/v1/plans`, QuantForge works with zero external keys. To enable **Gemini** (`gemini-3.1-flash-lite`) conversational planning in Builder chat, set a free-tier key (no billing) before starting the server (the server does not auto-load `.env`):

```bash
export GEMINI_KEY="your-gemini-api-key"
export GEMINI_FREE_VERIFIED="true"
```

### 3. Containerized Local Studio (Docker Compose)

> Note: Ensure `native/` (llama.cpp `b5401`) is checked out first (see [`start.ps1`](start.ps1)) since the `compiler` stage in [`Dockerfile`](Dockerfile) compiles `llama-quantize` and `llama-server` from `native/`.

```bash
docker compose -f compose.yaml up --build
```

The container runs `serve.py` + `src/worker.py` on **`http://127.0.0.1:8777`** with a read-only root filesystem, `/tmp` `tmpfs`, and `./data:/data` volume.

### 4. AWS Serverless Production Demo (`us-east-1`)

QuantForge uses a two-stack split (**foundation** created once by an admin via [`infra/bootstrap.yaml`](infra/bootstrap.yaml), and **application** deployed/removed by `QuantForge-Deploy` via [`infra/template.yaml`](infra/template.yaml) and [`scripts/cloud_ops.py`](scripts/cloud_ops.py)):

1. **Admin Foundation**: Deploy [`infra/bootstrap.yaml`](infra/bootstrap.yaml) in CloudFormation (`us-east-1`) with exact stack name **`qf-access`**.
2. **Preflight & Inventory** (read-only):
   ```powershell
   aws login --profile winter-demo --region us-east-1
   .venv\Scripts\python.exe scripts\cloud_ops.py inventory
   .venv\Scripts\python.exe scripts\cloud_ops.py check --profile winter-demo --account <12-digit-account-id>
   .venv\Scripts\python.exe scripts\cloud_ops.py foundation --profile winter-demo --account <12-digit-account-id>
   ```
3. **Sync Gemini Key (optional)** & **Deploy**:
   ```powershell
   .venv\Scripts\python.exe scripts\provider_sync.py --upload
   .venv\Scripts\python.exe scripts\cloud_ops.py deploy --profile winter-demo --account <12-digit-account-id> --approval "FREE-5USD-60MIN-<PRICE_SHA256>"
   ```
4. **Audit & Cleanup**:
   ```powershell
   .venv\Scripts\python.exe scripts\cloud_ops.py audit --profile winter-demo --account <12-digit-account-id>
   .venv\Scripts\python.exe scripts\cloud_ops.py remove --profile winter-demo --account <12-digit-account-id> --approval "remove-<SCOPE_ID>"
   ```
   Then delete the `qf-access` foundation stack in CloudFormation. Full safety checklist and IAM details are documented in [`docs/CLOUD.md`](docs/CLOUD.md).

---

## API Overview

All endpoints share `/api/v1` (interactive OpenAPI docs available locally at `/docs`). Mutating endpoints (`POST` plans, approvals, messages, downloads) require an `Idempotency-Key` header. See [`docs/API.md`](docs/API.md) for payload examples.

| Method & Route | Purpose |
| --- | --- |
| `GET /api/v1/health` | Mode (`LOCAL` / `AWS`), region, and Cognito client metadata |
| `GET /api/v1/me` / `GET /api/v1/usage` | Current user allowance, remaining micro-USD grant, and daily token count |
| `GET /api/v1/hf/search?q=...` | Search Hugging Face Hub for compatible text-generation models |
| `GET /api/v1/hf/models/{org}/{name}` | Resolve and inspect a specific model's pinned revision manifest |
| `POST /api/v1/documents` | Extract UTF-8 text or PDF (`<= 2 MB`, `<= 30` pages) for local reference context |
| `POST /api/v1/recommendations` | Compute device RAM/disk fit and cost estimates without saving a plan |
| `POST /api/v1/agent/chat` / `POST /api/v1/plans` | Conversational Gemini planning or manual immutable plan creation |
| `POST /api/v1/plans/{id}/approve` | Verify plan hash + Apache-2.0 acceptance and enqueue `build` / `warmup` (`202`) |
| `GET /api/v1/jobs/{id}` / `GET /api/v1/requests/{id}` | Poll build phases, F16 vs. quantized scores, timings, and chat replies |
| `POST /api/v1/deployments/{plan}/messages` | Send chat turn (`poster: true` for SVG poster mode) to `READY` session (`202`) |
| `POST /api/v1/deployments/{plan}/stop` | Close active 15-minute hosted session and cancel pending work |
| `POST /api/v1/jobs/{id}/download-url` | Stream local `.gguf` / `.zip` or issue 55 s presigned S3 download URL |
| `GET /api/v1/admin/stats` & `POST /api/v1/admin/killswitch` | Admin active job stats and emergency kill-switch |

---

## Testing & Verification

The repository includes unit, API, limit, and mocked AWS integration test suites configured in [`pytest.ini`](pytest.ini):

```bash
# Run unit & API test suites inside your Python 3.12 virtual environment
pytest -q

# Optional lint check (configured in ruff.toml)
ruff check .
```

| Test / Script | Coverage |
| --- | --- |
| [`tests/test_app.py`](tests/test_app.py) | FastAPI endpoints, idempotency keys, plan approval, document upload, isolation |
| [`tests/test_agent.py`](tests/test_agent.py) | Gemini planner JSON schema, Hugging Face discovery, revision pinning |
| [`tests/test_cloud.py`](tests/test_cloud.py) | AWS mode auth, DynamoDB optimistic locking, S3 presigned URLs, cost gates |
| [`tests/test_limits.py`](tests/test_limits.py) | Request size caps, daily quotas, token/grant limits, emergency kill-switch |
| [`tests/test_studio.py`](tests/test_studio.py) | Studio UI flows, evaluation scoring, preset selection (`evaluation.select`) |
| [`tests/smoke.py`](tests/smoke.py) & [`tests/studio_smoke.py`](tests/studio_smoke.py) | End-to-end local and containerized smoke checks |

---

## Project Structure

```text
quantforge/
├── README.md                 # Project overview, benchmarks & quickstart
├── serve.py                  # Local studio + worker entrypoint
├── start.ps1                 # Windows local studio bootstrap script
├── Dockerfile                # Multi-stage amd64 API + llama.cpp worker build
├── compose.yaml              # Local containerized studio compose file
├── .dockerignore             # Allowlist for container image contexts
├── requirements.txt          # Full Python dependencies
├── api.lock                  # Locked lightweight API Lambda dependencies
├── pytest.ini & ruff.toml    # Test runner & linter configuration
├── Apache.txt                # Apache-2.0 license
│
├── src/                      # Core application & Lambda runtime modules
│   ├── app.py                # FastAPI control plane + Mangum Lambda handler
│   ├── worker.py             # Async Build & Infer worker loop / Lambda handler
│   ├── pipeline.py           # HF download, F16 conversion, llama-quantize & ZIP packager
│   ├── planner.py            # Pydantic schemas & device RAM/disk fit estimator
│   ├── coach.py              # Offline intent classifier & fallback router
│   ├── providers.py          # Gemini planner + HF discovery/manifest resolver + SSM loader
│   ├── evaluation.py         # Expected/avoid case scorer, preset selector & diagnostics
│   ├── offline.py            # Retrieval evidence() chunker, SHA-256 check & llama-server runner
│   ├── poster.py             # Constrained JSON-schema SVG poster generator
│   ├── state.py              # Dual-mode SQLite / DynamoDB optimistic state & async dispatch
│   ├── cost.py               # Micro-USD reservation calculator
│   └── verify.py             # GGUF header & quantized tensor layout verifier
│
├── web/                      # Zero-framework Model Studio SPA
│   ├── index.html
│   ├── ui.js
│   └── style.css
│
├── config/                   # Pinned catalogs, pricing & benchmark baselines
│   ├── catalog.json
│   ├── prices.json
│   ├── winter-results.json
│   ├── HuggingFaceTB.json
│   └── Qwen.json
│
├── infra/                    # AWS CloudFormation, SAM local & IAM policies
│   ├── bootstrap.yaml        # Admin foundation stack (ECR, S3, DDB, Cognito, API GW, IAM)
│   ├── template.yaml         # App stack (Studio, Build, Infer Lambdas & invoke configs)
│   ├── sam-local.yaml        # Local SAM invoke configuration
│   ├── event.json            # Sample SAM local event
│   └── QuantForgePreflight.json
│
├── scripts/                  # Operator CLI, PowerShell helpers & benchmark scripts
│   ├── cloud_ops.py          # Gated AWS Free-Plan preflight, ECR push, deploy, audit & removal
│   ├── provider_sync.py      # Sync encrypted Gemini key to AWS SSM Parameter Store
│   ├── release.py            # Approved demo update helper
│   ├── ops.py                # Offline inventory & preflight dry-run helper
│   ├── measure.py            # Catalog baseline measurement script
│   ├── linux_check.py        # Worker container offline kit smoke verification
│   ├── winter_benchmark.py   # Reproducible 3-question benchmark script
│   ├── connect-aws.ps1
│   ├── memory-test.ps1
│   ├── provider-setup.ps1
│   └── sam-test.ps1
│
├── tests/                    # Unit, API, limit, cloud & smoke tests
│   ├── test_app.py
│   ├── test_agent.py
│   ├── test_cloud.py
│   ├── test_limits.py
│   ├── test_studio.py
│   ├── smoke.py
│   └── studio_smoke.py
│
└── docs/                     # Documentation & architecture diagram
    ├── architecture.jpg      # Production & Local Studio architecture diagram
    ├── API.md                # Quick API & Gemini planner guide
    ├── CLOUD.md              # AWS Free-Plan runbook & teardown checklist
    └── DEMO.md               # Step-by-step Winter Hacks demo guide
```

---

## Additional Documentation

- **[`docs/DEMO.md`](docs/DEMO.md)** — Step-by-step Winter Hacks demo walkthrough
- **[`docs/API.md`](docs/API.md)** — PowerShell/cURL quickstart & Gemini planner configuration
- **[`docs/CLOUD.md`](docs/CLOUD.md)** — AWS Free-Plan verification, administrator handoff & teardown checklist
