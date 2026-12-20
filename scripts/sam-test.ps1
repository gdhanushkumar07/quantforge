Push-Location (Split-Path $PSScriptRoot -Parent)
try {
$env:SAM_CLI_TELEMETRY='0'
$env:AWS_EC2_METADATA_DISABLED='true'
$env:AWS_CONFIG_FILE="$PWD/.cache/no-config"
$env:AWS_SHARED_CREDENTIALS_FILE="$PWD/.cache/no-credentials"
$env:AWS_ACCESS_KEY_ID='local'
$env:AWS_SECRET_ACCESS_KEY='local'
$env:AWS_SESSION_TOKEN='local'
$env:AWS_DEFAULT_REGION='us-east-1'
$env:AWS_PROFILE=$null
sam validate --lint -t infra/template.yaml
if ($LASTEXITCODE) {throw 'Validation failed'}
sam build -t infra/sam-local.yaml
if ($LASTEXITCODE) {throw 'Build failed'}
$result = sam local invoke Studio -e infra/event.json --skip-pull-image
$result
if ($LASTEXITCODE -or (($result | ConvertFrom-Json).statusCode -ne 200)) {throw 'Local invocation failed'}
} finally {
Pop-Location
}

