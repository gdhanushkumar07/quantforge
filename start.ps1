$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$env:UV_CACHE_DIR="$PWD/.cache"
$env:UV_SYSTEM_CERTS='true'
$env:AWS_EC2_METADATA_DISABLED='true'
$env:HF_HUB_DISABLE_IMPLICIT_TOKEN='1'
if (!(Test-Path .venv/Scripts/python.exe)) {
    uv venv --python 3.12
    if ($LASTEXITCODE) {throw 'Install uv and Python 3.12'}
}
if (!(Test-Path .venv/Scripts/uvicorn.exe)) {
    uv pip install -r requirements.txt
    if ($LASTEXITCODE) {throw 'Installation failed'}
}
if (!(Test-Path .venv/Lib/site-packages/awscrt)) {
    uv pip install awscrt==0.38.0
    if ($LASTEXITCODE) {Write-Warning 'AWS browser-login support unavailable. Local mode still works.'}
}
if (!(Test-Path native)) {git clone --depth 1 --branch b5401 https://github.com/ggml-org/llama.cpp.git native}
if ((git -C native rev-parse HEAD) -ne 'bc098c3cf0aac93e57e9bda9d95e2456acf88894') {throw 'Unexpected converter checkout'}
if (!(Test-Path bin/llama-server.exe)) {
    New-Item -ItemType Directory -Force .cache | Out-Null
    curl.exe -fLsS https://github.com/ggml-org/llama.cpp/releases/download/b5401/llama-b5401-bin-win-cpu-x64.zip -o .cache/bin.zip
    if ((Get-FileHash .cache/bin.zip).Hash -ne 'FB9F16041D3B85B99F9E0AF77397013C8F5E1C9AFD6EA7C99DA8FED7B5C745F9') {throw 'Unexpected binary checksum'}
    Expand-Archive .cache/bin.zip bin
}
.venv/Scripts/python.exe serve.py

