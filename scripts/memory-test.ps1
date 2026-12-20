# Offline smoke test. Uses only cached models and a locally built Linux image.
param([string]$Image = 'quantforge-worker:lowmem')
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    $prices = Get-Content -Raw config/prices.json | ConvertFrom-Json
    $catalog = Get-Content -Raw config/catalog.json | ConvertFrom-Json
    $common = @('run','--pull=never','--rm','--network','none','--cpus=1',
                '-e','QF_DATA=/tmp/forge','-e','AWS_LAMBDA_FUNCTION_NAME=local',
                '--entrypoint','python','-i')
    $buildLimit = "$($prices.build_memory_mb)m"
    $inferLimit = "$($prices.infer_memory_mb)m"
    foreach ($model in $catalog.PSObject.Properties) {
        $sha = $model.Value.sha
        if ($sha -notmatch '^[0-9a-f]{40}$' -or !(Test-Path "data/$sha/model.safetensors")) {
            throw "Missing cached source for $($model.Name)"
        }
        $source = "${PWD}/data/${sha}:/tmp/forge/${sha}:ro"
        @'
import sys
from pathlib import Path
from pipeline import ROOT, WINTER, build
plan = dict(model=sys.argv[1], context=1024, presets=['Q4_K_M'], profile=WINTER,
            test_question='Where can I leave blankets?', expected='North Hall')
print(plan['model'], flush=True)
r = build(plan, ROOT/'result', lambda v: print(v, flush=True) if v else None)['Q4_K_M']
print('seconds', r['elapsed_seconds'], 'peak bytes', Path('/sys/fs/cgroup/memory.peak').read_text().strip())
print('before', r['baseline']['score'], 'after', r['score'])
assert r['baseline']['custom']['passed'] and r['custom']['passed']
assert r['elapsed_seconds'] < 600
'@ | docker @common --memory $buildLimit --memory-swap $buildLimit --volume $source $Image - $model.Name
        if ($LASTEXITCODE) { throw "Build test failed for $($model.Name)" }
    }
    $artifact = Get-ChildItem data -Recurse -File -Filter Q4_K_M.gguf |
        Sort-Object Length -Descending | Select-Object -First 1
    if (!$artifact) { throw 'Missing cached Q4_K_M artifact' }
    $mount = "$($artifact.FullName):/model.gguf:ro"
    @'
import time
from pathlib import Path
from pipeline import WINTER, runtime
start = time.monotonic()
with runtime(Path('/model.gguf'), 1024) as (ask, load):
    text = ask(WINTER, 'Where can I leave blankets?')['answer']
    assert 'north hall' in text.lower()
elapsed = time.monotonic() - start
print('inference seconds', round(elapsed, 2), 'peak bytes', Path('/sys/fs/cgroup/memory.peak').read_text().strip())
assert elapsed < 90
'@ | docker @common --memory $inferLimit --memory-swap $inferLimit --volume $mount $Image -
    if ($LASTEXITCODE) { throw 'Inference test failed' }
} finally {
    Pop-Location
}
