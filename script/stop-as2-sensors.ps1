param([ValidateRange(1,65535)][int]$Port=8780)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$flag=Join-Path $root ".cache\sensors\stop-$Port"
[IO.File]::WriteAllText($flag,'stop')
Write-Host "Stop requested for the AS2 sensor web server and its managed relay on port $Port."
