# Local preparation by default. No deployment or IAM writes.
param([ValidateSet('Prepare','Login','Check','Logout')][string]$Action='Prepare')
$ErrorActionPreference='Stop'
$Root = Split-Path $PSScriptRoot -Parent
Push-Location $Root
try {
    $aws=Join-Path $Root '.cache\aws-local\Amazon\AWSCLIV2\aws.exe'
    if (!(Test-Path -LiteralPath $aws)) { $aws=(Get-Command aws.exe -CommandType Application).Source }
    $python=Join-Path $Root '.venv\Scripts\python.exe'
    $profileName='winter-demo'
    $region='us-east-1'
    if ($Action -eq 'Prepare') {
        & $aws --version
        if ($LASTEXITCODE) {throw 'AWS CLI unavailable'}
        & $python -c 'import boto3, awscrt; print(boto3.__version__, awscrt.__version__)'
        if ($LASTEXITCODE) {throw 'Missing boto3 or awscrt'}
        return
    }
    if ($env:AWS_ACCESS_KEY_ID -or $env:AWS_SECRET_ACCESS_KEY -or $env:AWS_SESSION_TOKEN -or $env:AWS_CONFIG_FILE -or $env:AWS_SHARED_CREDENTIALS_FILE -or (Get-ChildItem Env: | Where-Object Name -Like 'AWS_ENDPOINT_URL*')) {
        throw 'Open a clean PowerShell window without SAM or AWS credential overrides.'
    }
    if ($Action -eq 'Login') {
        & $aws login --profile $profileName --region $region --no-cli-pager
        if ($LASTEXITCODE) {throw 'Browser login did not complete. Use a permitted non-root identity.'}
    }
    if ($Action -eq 'Logout') {
        & $aws logout --profile $profileName --region $region --no-cli-pager
    } else {
        $account=(Read-Host 'Expected AWS account ID from the console account menu (12 digits, local only)').Trim()
        if ($account -notmatch '^[0-9]{12}$') {throw 'Expected 12 digits'}
        & $python scripts/cloud_ops.py check --profile $profileName --account $account
    }
    if ($LASTEXITCODE) {throw 'Check the preceding result. No deployment attempted.'}
} finally {
    Pop-Location
}

