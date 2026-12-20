# API quick start

All application endpoints share /api/v1. Open /docs for schemas locally. Identity defaults to demo, or use X-Demo-User guest to test isolation. Local identities are for loopback development only. Cloud uses an HTTP API JWT authorizer and Cognito access tokens.

    $base = 'http://127.0.0.1:8777/api/v1'
    Invoke-RestMethod "$base/hf/search?q=Qwen"
    $headers = @{'Idempotency-Key'=[guid]::NewGuid().ToString()}
    $body = @{model='Qwen/Qwen2.5-0.5B-Instruct';message='8 GB laptop, Q4';host=$true} | ConvertTo-Json
    $p = Invoke-RestMethod "$base/plans" -Method Post -Headers $headers -ContentType application/json -Body $body
    $p.spec

Only after reviewing that exact plan and accepting its license

    $approval = @{hash=$p.hash;accept_license=$true} | ConvertTo-Json
    $headers = @{'Idempotency-Key'=[guid]::NewGuid().ToString()}
    $j = Invoke-RestMethod "$base/plans/$($p.id)/approve" -Method Post -Headers $headers -ContentType application/json -Body $approval
    Invoke-RestMethod "$base/jobs/$($j.id)"
    Invoke-RestMethod "$base/deployments/$($p.id)"

    curl.exe http://127.0.0.1:8777/api/v1/jobs

POST /plans accepts the same fields as /agent/chat. POST /recommendations only estimates. Include Idempotency-Key on proposals, approvals, messages and downloads. Reuse the same key and payload when retrying. New proposals supersede pending ones. Approvals and messages return 202. Poll /jobs/{job} and /requests/{request}. After READY, POST /deployments/{plan}/messages with {"message":"Where can I leave blankets?"}. POST /deployments/{plan}/stop to close it. POST /jobs/{job}/download-url with {"preset":"Q4_K_M","extension":"gguf"} or zip. Local API returns the bytes. AWS grants are private, temporary and reusable until expiry. POST /plans with reuse set to an owned completed job ID and host true to request another preview without converting.

POST /jobs/{job}/cancel is cooperative. GET /me, /usage, /plans, /jobs and /deployments restore activity. GET /admin/stats and POST /admin/killswitch?enabled=true require the local demo admin or Cognito admins group. Errors use FastAPI detail. Lists return at most 20 recent plans or jobs. Incremental chat cursors and comprehensive rate throttles are pending.


## Configure a planner

Set environment variables in the server process before launch. Use a free project without billing. The server does not load a .env file automatically.

* [Gemini](https://aistudio.google.com/apikey) uses `GEMINI_KEY` and `GEMINI_FREE_VERIFIED=true`.
* [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/get-started/rest-api/) uses `CF_ACCOUNT`, `CF_KEY` and `CF_FREE_VERIFIED=true`. Scope the token to Workers AI read and edit on one free account.

GET /agent/providers returns the available planners. Choose `gemini` or `cf` explicitly. The server never switches providers on failure. Each has a shared cap of 24 attempts per UTC day. Provider quotas may stop requests earlier. The planner receives the current message, device limits, model metadata and a summary of prior plans and scores. Keep private information out of prompts. Attached documents stay out of planner calls. Public model IDs or category terms go to Hugging Face. Chat with a quantized model runs through llama.cpp.

## Builder chat

POST /documents accepts raw PDF or UTF-8 text bytes. The response contains text and a truncated flag. POST /agent/chat supports automatic selection. A sample body follows.

    {
      "message":"Compare Q4 and Q5 on an 8 GB laptop and host",
      "automatic":true,
      "provider":"gemini",
      "consent":true,
      "name":"Winter drive desk",
      "profile":"Answer only from the reference.",
      "knowledge":"North Hall accepts clean blankets. East Gate accepts jackets only.",
      "minimum":100,
      "cases":[{"question":"Where can I bring blankets?", "expected":"North Hall","avoid":"East Gate"}]
    }

GET /jobs/{id} includes per-preset score, tests, baseline, timing and compression measurements. GET /deployments/{plan} reports selected and session. BLOCKED means automatic hosting did not start. POST /deployments/{plan}/messages accepts an optional poster boolean. When true, the request output includes a constrained SVG in art. Use an image element and blob URL, never inject generated text into HTML. SVG mode requires the updated worker. Browser navigation uses #build, #models and #chat/{plan}.
