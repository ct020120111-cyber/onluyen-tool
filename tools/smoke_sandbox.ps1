$ErrorActionPreference = "Stop"

Write-Host "[SANDBOX SMOKE] Preparing writable copy under C:\OnLuyenRun..."
$RunDir = "C:\OnLuyenRun"
if (Test-Path $RunDir) { Remove-Item -Recurse -Force $RunDir }
Copy-Item -Path "C:\OnLuyenTool" -Destination $RunDir -Recurse -Force -Exclude ".venv",".git","__pycache__","data","logs"

Set-Location $RunDir
$PyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $PyCmd) {
    Write-Host "[SANDBOX SMOKE] Python not found inside Windows Sandbox. Install Python 3.10+ to run full server smoke."
    exit 0
}

$env:ONLUYEN_HOME = "$RunDir\sandbox_data"
$env:ONLUYEN_DISABLE_DISCORD = "1"
$env:ONLUYEN_DISABLE_AUTO_UPDATE = "1"
$env:PORT = "8765"

& python run.py --doctor
if ($LASTEXITCODE -ne 0) { throw "run.py --doctor failed ($LASTEXITCODE)" }

$proc = Start-Process -FilePath "python" -ArgumentList "run.py --no-discord --port 8765" -PassThru -WindowStyle Hidden
try {
    $ok = $false
    for ($i = 0; $i -lt 30; $i++) {
        try {
            $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8765/api/health" -TimeoutSec 2
            if ($resp.ok -eq $true) {
                $ok = $true
                Write-Host "[SANDBOX SMOKE] /api/health OK version=$($resp.version)"
                break
            }
        } catch {
            Start-Sleep -Milliseconds 500
        }
    }
    if (-not $ok) { throw "Timed out waiting for http://127.0.0.1:8765/api/health" }

    $edge = Get-Command msedge.exe -ErrorAction SilentlyContinue
    if ($edge) {
        Start-Process msedge.exe "http://127.0.0.1:8765/"
        Write-Host "[SANDBOX SMOKE] Opened Edge. In DevTools Console verify: document.documentElement.classList.contains('lite-fx') === true"
    }
} finally {
    if ($proc -and -not $proc.HasExited) {
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
    }
}
