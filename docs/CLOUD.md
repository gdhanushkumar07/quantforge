# Winter Hacks · Free plan runbook

The site at http://127.0.0.1:8777 stays local. It cannot switch to AWS with a chat instruction. A live demo would have a separate HTTPS address printed by the deployment tool. Do not submit credentials, credit codes, billing screenshots, full account IDs or signed links in chat.

## Administrator handoff

The preflight-only QuantForge-Deploy user cannot provision its own permissions. Ask the account administrator to check for an existing qf-access stack in us-east-1 before creating anything. If it already exists, verify CREATE_COMPLETE, its exact template and the attached DeployPermissions policy on the intended IAM user. If absent, complete the checks in sections 1–3 first, then follow 3b with bootstrap.yaml. Never send credentials. Decline all plan upgrades. The administrator must also be available to remove the foundation at the end of the demo.

For AWS Support, ask “Can you confirm the current per-function x86_64 Lambda memory limit for this Free plan account in us-east-1? Our container functions need up to 2560 MB of RAM, 6144 MB of ephemeral storage and a 600-second timeout. Please only confirm the existing limit. Do not change quotas or the account plan.” MicroVM memory and concurrency quotas do not answer this question.

## 1. Verify the account before any deployment

1. Sign in to the intended AWS Management Console account. AWS Builder ID / student verification is separate. Open [Billing](https://console.aws.amazon.com/costmanagement/), then Free Tier. Check the plan badge, status, remaining credits and account expiration. Also check the Cost and Usage widget on Console Home. Record the earlier of credit expiry and plan expiry. A zero bill or a Free Tier offer alone does not establish a Free account plan.
2. Choose Credits. Inspect Amount remaining and the detail view for each credit, including the expiration, applicable products and sharing. Check Bills for current activity. Treat the Free plan balance as a total, never add a promotional code or prize amount. Billing updates can lag. See [credit details](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/credits-view-balance.html).
3. Continue only with an active Free account plan. [AWS plan rules](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html) exclude additional promotional credits. Do not redeem event codes, upgrade, join Organizations, set up Control Tower or accept an upgrade prompt. If the event issued separate credits, request an organizer-owned sandbox with no personal liability. This operator script only supports the personal Free plan branch. The [Winter Hacks brief](https://www.wemakedevs.org/aws/winter) also explicitly allows local SAM CLI.
4. Select US East (N. Virginia), us-east-1. Check Lambda in Service Quotas and the Lambda console for this account. Verify that x86_64 container functions at 2560 MB RAM, 6144 MB ephemeral storage and 600 s, plus 2048 MB RAM, 2048 MB storage and 90 s are permitted. New accounts can have [reduced quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html). Do not request an increase. If unavailable or uncertain, stay local.
5. Verify permission and Free plan availability for private ECR, Lambda, HTTP API Gateway, Cognito user pools, DynamoDB on demand, S3, CloudWatch Logs, CloudFormation and scoped IAM role creation and passing. No NAT, GPU, EC2, always-running inference endpoint or SageMaker is involved. Check whether organizer rules restrict these services. Do not proceed past an upgrade prompt.

## 2. Verify locally with a read-only check

Use a fresh PowerShell window. Do not use the shell where SAM dummy credentials were set. Install [AWS CLI v2](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) if unavailable. Use QuantForge-Deploy. For a non-root identity with permission for [temporary AWS CLI browser login](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html), run the following. Skip login if you already have a suitable named temporary profile. Do not create long-lived IAM keys or use the default profile.

    Set-Location D:\QuantForge
    $aws = '.\.cache\aws-local\Amazon\AWSCLIV2\aws.exe'
    & $aws --version
    & $aws login --profile winter-demo --region us-east-1
    $account = Read-Host 'Expected 12-digit account ID from your AWS console'
    $operator = @('--profile','winter-demo','--account',$account)
    .venv\Scripts\python.exe scripts\cloud_ops.py inventory
    .venv\Scripts\python.exe scripts\cloud_ops.py check @operator

The inventory is offline. The check calls STS GetCallerIdentity, Free Tier GetAccountPlanState, Billing GetCredits and Lambda GetAccountSettings. Permissions include freetier:GetAccountPlanState, billing:GetCredits and lambda:GetAccountSettings. The credit query uses this account only and the current month. Inspect the local output privately. An unknown individual credit list requires manual verification. The Free plan API must independently return ACTIVE, FREE, the expected account, USD balance and expiration. The tool requires at least $10 remaining and over 26 hours before expiry at initial preflight. These are project buffers for a short demo, not AWS requirements. Missing login support on a fresh install can be fixed with uv pip install awscrt==0.38.0.

## 3. Scope and separate approval

Stop here until the above checks are verified. No live deploy, registration, push, or cleanup was performed during development. Live use consumes credits. A Free plan is the protection against personal usage charges while it remains Free. Application estimates, expiration and budgets cannot enforce an AWS invoice limit.

Review config/prices.json and src/cost.py against the listed official price pages, including the region, traffic, logs, storage, image sizes, control plane requests, authentication and cleanup. The estimate is a planning scenario, not a verified maximum. Do not approve if coverage or gross exposure is unknown. Correct any assumptions and rerun inventory. The SHA printed by inventory binds operator review to the exact price table. It does not verify prices by itself.

The proposed scope is two stacks, a private ECR repository, a private artifact bucket, one on-demand table, Cognito pool/client/admin group, HTTP API, three Lambda functions, execution roles and one-day logs. The grant is for a single invited volunteer. $5 internal project cap, 80% available for plans, one heavy operation at once, three conversions per user per UTC day, one 15-minute session with 24 turns and a warm-up, six download grants. The current illustrative reservation is about $1.77 per combined plan. Reservations are held for the whole demo, including failures. There is no automatic refund. The API can still receive traffic after the workload cutoff. The clock starts before the application stack creation, lasts 60 minutes and does not delete resources.

### 3a. Local preparation, no AWS writes

Open Docker Desktop with the Linux engine. Run these commands in the same PowerShell session. If the pinned source is missing, use start.ps1 to prepare it first.

    docker version --format '{{.Server.Version}}'
    Test-Path .\native\convert_hf_to_gguf.py
    sam validate --lint -t infra/bootstrap.yaml
    sam validate --lint -t infra/template.yaml

If the console only shows concurrency, ask AWS to confirm existing Lambda memory limits without a quota increase or upgrade. The standard Lambda maximum does not establish account eligibility. Do not use a trial deployment to test billing. Stop here if eligibility, prices or coverage are uncertain.

### 3b. One-time administrator setup, creates AWS resources

Use an authorized administrator console session. Keep root credentials out of the CLI. Do not give QuantForge-Deploy AdministratorAccess. Stop if qf-access or any qf-access-Studio, qf-access-Build or qf-access-Infer function already exists.

1. In [CloudFormation in N. Virginia](https://us-east-1.console.aws.amazon.com/cloudformation/home?region=us-east-1#/stacks), choose Create stack, With new resources (standard), Choose an existing template, Upload a template file. Choose D:\QuantForge\infra\bootstrap.yaml. The console stores a template object in S3. Record its URL for cleanup. Upload and storage can consume credits.
2. Set the stack name to exactly **qf-access**. Leave the optional service role blank. Keep rollback enabled. Review the resources and IAM permissions before acknowledging IAM creation. Submit only when ready to consume credits. Wait for CREATE_COMPLETE. On failure inspect Events, roll back, then remove the failed stack.
3. The foundation creates private ECR and S3 storage, DynamoDB, log groups, Cognito, the HTTP API and routes, and three runtime roles. It automatically attaches a customer-managed policy to QuantForge-Deploy. Do not paste the YAML into IAM. Only the regional ECR token uses a wildcard resource in the deployment policy. Permission to push, change repository policy and remove images is limited to this repository. PassRole is limited to the three roles for Lambda. The deployer can run code with those roles and manage demo users and data. Treat this as privileged access.
4. Return to the deployer PowerShell session. This command checks the foundation identity and outputs without testing writes.

    .venv\Scripts\python.exe scripts\cloud_ops.py foundation @operator

### 3c. Publish once, consumes credits

Only for an independently approved deployment with verified coverage and a cleanup window, use the reviewed digest locally. This command creates resources after a second interactive confirmation. It is not part of the check.

    $review = Read-Host 'Reviewed price table SHA-256'
    .venv\Scripts\python.exe scripts\cloud_ops.py deploy @operator --approval "FREE-5USD-60MIN-$review"

At the prompt, enter CREATE FREE DEMO only after reviewing the scope. Keep Docker Desktop running. The tool builds amd64 images locally, pushes with a temporary Docker config, passes immutable digests to CloudFormation and writes data/deployment.json. Keep this private receipt until cleanup. The new volunteer user has no email notification. Enter a unique temporary password only in the local terminal. If invitation failed after provisioning, inspect the receipt and use the invite command with --approval "invite-$scope" only after review. It never overwrites an existing grant.

## 4. Verify the AWS flow

The app creates three shared functions once. Users need no AWS credentials or new stack. For download only, disable preview. When a user requests hosting, an approved build publishes a private GGUF. A failed custom check blocks preview. Passing the check allows on-demand inference and short authenticated chat. One requirement check cannot certify overall accuracy. This is an invited text demo with temporary hosting. It provides neither permanent endpoints nor diffusion image hosting.

Open the printed HTTPS address, check AWS mode, sign in as volunteer and change the temporary password. Select Qwen and Q4_K_M, leave preview enabled, and enter the custom question “Where can I leave blankets?” with required text “North Hall”. Review the plan and license. Approve once if acceptable.

Keep the page open during initial testing. The signed-in browser polls the API to dispatch pending warm-up work. The build runs in the Build Lambda. Its source is the pinned full-precision safetensors. It publishes the compressed file and ZIP to private S3. Infer downloads and hashes that file before each generation. Check the conversion and preview regions, the fingerprint, the actual answer and the paired check. Compare Get-FileHash .\Q4_K_M.gguf with the full SHA-256. Stop hosting, sign out and perform cleanup. A presigned S3 URL can be reused until it expires within 55 seconds. Stop does not revoke an existing URL. Do not share URLs or invite credentials.

## 5. Remove only the approved demo

Audit first, even after an interrupted creation. The following audit reads the receipt and checks stack identities and tags. It does not delete anything.

    $scope = (Get-Content -Raw data/deployment.json | ConvertFrom-Json).id
    .venv\Scripts\python.exe scripts\cloud_ops.py audit @operator

Only with explicit authorization to erase this demo's data and resources, and after saving any needed files, run

    .venv\Scripts\python.exe scripts\cloud_ops.py remove @operator --approval "remove-$scope"

The tool checks account, region, stack ARNs, ownership tags and outputs, disables admission, waits for active deadlines, removes the application stack and clears dedicated model storage and images. A failed image push may leave only a foundation receipt. It archives the receipt after application cleanup. **The administrator must then delete qf-access** from the same regional CloudFormation console and wait for DELETE_COMPLETE. This removes the API, roles, deployment policy, demo user pool and storage. If you stopped after setup without pushing anything, delete only the empty foundation. Remove the exact uploaded CloudFormation template object from S3. Keep unrelated objects and any shared bucket. The demo clock does not delete resources. Recheck CloudFormation stack events, S3 buckets, ECR, Lambda, log groups, API Gateway, Cognito and DynamoDB. Verify Bills and Credits again after billing catches up. If interrupted, keep the receipt and inspect the exact stack before retrying. Manual recovery may be necessary for partial creation, drift or expired credentials. Never delete by prefix.

    & $aws logout --profile winter-demo

## Limits of this build

Cloud integration is tested with simulated service responses, Docker and SAM local. Live service access, Cognito challenges, image promotion, cold-start and memory requirements, billing coverage, IAM, account quotas and teardown still require live verification. A single versioned DynamoDB document has a 380,000-character guard. Recovery depends on polling. No scheduled deletion, exact billing settlement, multi-tenant scaling or public production readiness is implied. The operator check does not monitor a later change to Paid. Stop immediately if the plan changes. Existing ops.py inventory, bootstrap, audit and teardown are offline previews only. cloud_ops.py provides the separate gated operations.


## Update a running demo

In an administrator session, update the existing qf-access stack with bootstrap.yaml if it predates provider support. Review IAM changes and stop if resources would be replaced. Keep your original deployment receipt outside Git.

Run `.\scripts\provider-setup.ps1 -Provider gemini`. Only confirm free access for accounts with billing disabled. This stores encrypted settings under data for the current Windows user. Run `.venv\Scripts\python.exe scripts\provider_sync.py --upload` to test Gemini and write one Standard SecureString. This replaces the parameter with the complete locally configured set. Only Studio needs read access among the app functions. A new installation can use the same command after setup. Review the current estimates with scripts/cloud_ops.py inventory. For an approved one-hour update use `.venv\Scripts\python.exe scripts\release.py --approve "FREE-5USD-60MIN-$review"` with the reviewed price hash. The existing allowance stays in place. The app cannot enforce an AWS billing limit.

The removal command deletes the recorded provider parameter. Verify it is gone before removing qf-access. Revoke unneeded provider keys and remove their local encrypted copies separately.
