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

POST /plans is the separate manual benchmark and reuse endpoint. POST /recommendations only estimates. Include Idempotency-Key on proposals, approvals, messages and downloads. Reuse the same key and payload when retrying. New proposals supersede pending ones. Approvals and messages return 202. Poll /jobs/{job} and /requests/{request}. After READY, POST /deployments/{plan}/messages with {"message":"Where can I leave blankets?"}. POST /deployments/{plan}/stop to close it. POST /jobs/{job}/download-url with {"preset":"Q4_K_M","extension":"gguf"} or zip. Local API returns the bytes. AWS grants are private, temporary and reusable until expiry. POST /plans with reuse set to an owned completed job ID and host true to request another preview without converting.

POST /jobs/{job}/cancel is cooperative. GET /me, /usage, /plans, /jobs and /deployments restore activity. GET /admin/stats and POST /admin/killswitch?enabled=true require the local demo admin or Cognito admins group. Errors use FastAPI detail. Lists return at most 20 recent plans or jobs. Incremental chat cursors and comprehensive rate throttles are pending.


## Configure a planner

Set environment variables in the server process before launch. Use a free project without billing. The server does not load a .env file automatically.

* [Gemini](https://aistudio.google.com/apikey) uses `GEMINI_KEY` and `GEMINI_FREE_VERIFIED=true`.

The shared cap is 24 Gemini attempts per UTC day. Provider quotas may stop requests earlier. Builder messages, prior checks and scores can go to Gemini. Public search terms go to Hugging Face. Keep private details out of prompts. Document text stays out of Gemini requests. Hosted chat runs through llama.cpp.

## Builder chat

Send a fresh Idempotency-Key with each new POST /agent/chat. Every typed builder message goes to Gemini, including greetings and selections. For a real task, send a body like this.

    {"message":"Answer questions about my shop. We open at 10 am on weekdays. Download only."}

Use the returned id as previous in the next message. A response with spec and status PENDING is ready for review. When show_results is true, review brief.tests and select a model by number.

    {"previous":"<conversation id>","message":"1"}

The Choose model button sends choice with the one-based position in the stored ranking. This verifies the clicked repository directly. If you want Gemini to choose, use Prepare plan on an unfinished conversation.

    {"previous":"<conversation id>","message":"Prepare a plan using the requirements in this chat.","prepare":true}

GET /me includes last_chat for resuming an unexpired conversation. A chat reply alone never indicates a running build. Check the plan status and job ID.

The server checks the selected repository and pins its manifest before returning a pending plan. Approve it using the hash and license step above. No weights are fetched during ranking or selection.

POST /documents accepts raw PDF or UTF-8 text bytes. Include the extracted text as knowledge when selecting the model to attach it to the build.

GET /jobs/{id} includes per-preset score, tests, baseline, timing and compression measurements. GET /deployments/{plan} reports selected and session. BLOCKED means automatic hosting did not start. POST /deployments/{plan}/messages accepts an optional poster boolean. When true, the request output includes a constrained SVG in art. Use an image element and blob URL, never inject generated text into HTML. SVG mode requires the updated worker. Browser navigation uses #build, #models and #chat/{plan}.
