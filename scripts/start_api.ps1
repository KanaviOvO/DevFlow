param([switch]$UseConfiguredLLM, [ValidateRange(1,65535)][int]$Port = 8000)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'backend'
$python = Join-Path $backend '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf) -and $env:DEVFLOW_PYTHON) {
    $python = $env:DEVFLOW_PYTHON
}
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Missing backend/.venv. Create a Python 3.11+ venv and install backend/requirements.txt first.'
}
$data = Join-Path $root '.data'
[void][IO.Directory]::CreateDirectory($data)
$db = (Join-Path $data 'devflow-local-demo.db').Replace('\','/')
$url = "http://127.0.0.1:$Port"
if ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains $Port) {
    throw "Port $Port is already in use. Choose another -Port or stop the previous service."
}
$settings = @{
    DATABASE_URL = "sqlite:///$db"; MILVUS_ENABLED = 'false'; EMBEDDING_PROVIDER = 'deterministic'
    EMBEDDING_MODEL = 'deterministic-demo'; EMBEDDING_DIMENSIONS = '128'; AUTO_SYNC_ENABLED = 'false'
    DEMO_MODE = 'true'; PYTHONPATH = $backend; PYTHONDONTWRITEBYTECODE = '1'
}
if (-not $UseConfiguredLLM) {
    # Use a non-secret empty key in the spawned child even in Windows PowerShell,
    # where SetEnvironmentVariable(name,'') can remove the variable and expose .env.
    $settings['DEVFLOW_DEMO_OFFLINE'] = '1'
    $settings['RAG_LLM_ENABLED'] = 'false'
    $settings['RAGAS_ENABLED'] = 'false'
}
$saved = @{}
$p = $null
try {
    foreach ($k in $settings.Keys) {
        $saved[$k] = [Environment]::GetEnvironmentVariable($k, 'Process')
        [Environment]::SetEnvironmentVariable($k, $settings[$k], 'Process')
    }
    $runner = Join-Path $PSScriptRoot 'demo_child.py'
    $p = Start-Process -FilePath $python -ArgumentList @(('"' + $runner + '"'),'serve',$Port) -WorkingDirectory $backend -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $data 'api.out.log') -RedirectStandardError (Join-Path $data 'api.err.log')
    $ready = $false
    for ($i=0; $i -lt 60; $i++) {
        if ($p.HasExited) { throw "Backend exited. See $data/api.err.log" }
        try {
            $health = Invoke-RestMethod "$url/health" -TimeoutSec 2
            if ($health.status -eq 'ok') { $ready = $true; break }
        } catch { }
        Start-Sleep -Milliseconds 500
    }
    if (-not $ready -or $p.HasExited) { throw "Backend not ready. See $data/api.err.log" }
    Push-Location -LiteralPath $backend
    try {
        & $python $runner seed
        if ($LASTEXITCODE -ne 0) { throw 'Demo seeding failed.' }
    } finally { Pop-Location }
    $repos = Invoke-RestMethod "$url/api/repos" -TimeoutSec 10
    $repo = $repos | Where-Object full_name -eq 'course-demo/devflow-sample-api' | Select-Object -First 1
    if (-not $repo) { throw 'Demo repository not found after seeding.' }
    [void](Invoke-RestMethod -Method Patch -Uri "$url/api/rag/repositories/$($repo.id)/config" -ContentType 'application/json' -Body '{"retrieval_method":"hybrid","score_threshold_enabled":false}' -TimeoutSec 10)
    Write-Output "DevFlow: $url/  |  API: $url/docs  |  health: $url/health  |  demo repo_id: $($repo.id)"
    Write-Output "Stop this backend with: & '$(Join-Path $root 'stop.ps1')' -Port $Port"
} catch {
    if ($p -and -not $p.HasExited) { Stop-Process -Id $p.Id; $p.WaitForExit() }
    throw
} finally {
    foreach ($k in $saved.Keys) { [Environment]::SetEnvironmentVariable($k, $saved[$k], 'Process') }
}
