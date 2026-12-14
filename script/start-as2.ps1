# One local console. Acquisition and device connections require explicit user actions.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv-webrtc\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Missing .venv-webrtc.' }
& npm.cmd --prefix (Join-Path $root 'frontend') run build
if ($LASTEXITCODE) { throw 'Vue build failed. Run python script/setup-dds.py --ui-only first.' }

$network = & (Join-Path $PSScriptRoot 'start-as2-sensors.ps1') -Mode idle -ArgumentsOnly
& $python -B -u -X utf8 (Join-Path $root 'web\dashboard.py') --sensors @network
if ($LASTEXITCODE) { throw "Dashboard exited with code $LASTEXITCODE" }
