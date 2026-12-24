param([ValidateRange(1,65535)][int]$Port=8011, [switch]$UseConfiguredLLM)
$ErrorActionPreference='Stop'
$oldPython=$env:DEVFLOW_PYTHON
try {
    # Optional interpreter fallback for the original development machine.
    $existing=Join-Path $PSScriptRoot '../../devflow-python-api/backend/.venv/Scripts/python.exe'
    if (!$oldPython -and (Test-Path -LiteralPath $existing -PathType Leaf)) {
        $env:DEVFLOW_PYTHON=(Resolve-Path -LiteralPath $existing).Path
    }
    & (Join-Path $PSScriptRoot 'scripts/start_api.ps1') -Port $Port -UseConfiguredLLM:$UseConfiguredLLM
} finally {
    $env:DEVFLOW_PYTHON=$oldPython
}
