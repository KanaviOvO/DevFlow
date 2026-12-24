param([ValidateRange(1,65535)][int]$Port=8011)
$ErrorActionPreference='Stop'
$runner=Join-Path $PSScriptRoot 'scripts\demo_child.py'
# Match the loopback listener by both endpoints, regardless of Windows display language.
foreach ($line in (netstat.exe -ano -p TCP)) {
    if ($line -notmatch "^\s*TCP\s+127\.0\.0\.1:$Port\s+0\.0\.0\.0:0\s+\S+\s+(\d+)\s*$") { continue }
    $ownerId=[int]$Matches[1]
    $proc=Get-CimInstance Win32_Process -Filter "ProcessId=$ownerId"
    if ($proc.Name -eq 'python.exe' -and $proc.CommandLine -match ([regex]::Escape($runner)+'"?\s+serve\s+'+$Port+'$')) {
        Stop-Process -Id $proc.ProcessId
        Write-Output "Stopped DevFlow demo PID $($proc.ProcessId) on port $Port."
    } else {
        Write-Warning "Not this project: ignoring PID $ownerId on port $Port."
    }
}
