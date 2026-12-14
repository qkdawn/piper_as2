# One local console. Acquisition and device connections require explicit user actions.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv-webrtc\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Missing .venv-webrtc.' }
& npm.cmd --prefix (Join-Path $root 'frontend') run build
if ($LASTEXITCODE) { throw 'Vue build failed. Run python script/setup-dds.py --ui-only first.' }
foreach ($port in 8765,8780) {
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $port)
    try { $listener.Start() }
    catch { throw "AS2 port $port is in use. Stop the previous instance first." }
    finally { $listener.Stop() }
}

$sensors = Start-Job -ArgumentList $PSScriptRoot -ScriptBlock {
    param($scripts)
    & (Join-Path $scripts 'start-as2-sensors.ps1') -Mode idle -Workspace
}
$ready = $false
try {
    $deadline = [DateTime]::UtcNow.AddSeconds(45)
    while (!$ready) {
        foreach ($line in (Receive-Job -Job $sensors)) {
            Write-Host $line
            if ($line -eq 'AS2 http://127.0.0.1:8780/') { $ready = $true }
        }
        if ($sensors.State -ne 'Running' -or [DateTime]::UtcNow -gt $deadline) {
            throw 'AS2 sensor service failed to start.'
        }
        Start-Sleep -Milliseconds 200
    }
    & $python -B -u -X utf8 (Join-Path $root 'web\dashboard.py')
} finally {
    if ($ready -and $sensors.State -eq 'Running') {
        & (Join-Path $PSScriptRoot 'stop-as2-sensors.ps1')
        Wait-Job -Job $sensors -Timeout 10 | Out-Null
    }
    Remove-Job -Job $sensors -Force
}
