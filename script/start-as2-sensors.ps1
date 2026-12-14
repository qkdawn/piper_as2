# Starts the read-only loopback server. The Wi-Fi route is local and non-persistent.
[CmdletBinding()]
param(
    [ValidateSet('wifi','wired','rtc','bridge','idle')][string]$Mode='wifi',
    [ipaddress]$Robot='192.168.1.96',
    [ipaddress]$Source,
    [ipaddress]$Wired,
    [ipaddress]$Bridge,
    [int]$BridgePort=7447,
    [string]$Namespace='as2',
    [int]$Domain=0,
    [int]$Port=8780,
    [string[]]$RelayTopics,
    [ValidateSet('as2-capture')][string]$TaskAlias,
    [switch]$RefreshPeers,
    [switch]$CheckOnly
)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$python=Join-Path $root '.venv-dds310\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Run python script/setup-dds.py first.' }
if (!$PSBoundParameters.ContainsKey('Robot') -and (Test-Path "$root\.env") -and (Test-Path "$root\.venv-webrtc\Scripts\python.exe")) {
    $configured = & "$root\.venv-webrtc\Scripts\python.exe" -B -c "import sys; sys.path.insert(0,sys.argv[1]); from as2_config import local_device; print(local_device()[0])" "$root\web"
    if ($configured) { $Robot = [ipaddress]$configured }
}
$trace=Join-Path $root '.cache\sensors\jetson-current.txt'
$ip = $null
$direct = & "$PSScriptRoot\as2-ssh.ps1" -ResolveOnly -Wired $Wired
if (!$direct -and ($RefreshPeers -or $Mode -eq 'wired')) {
    throw 'No matching AS2 Ethernet address. Check the cable and IPv4 settings.'
}
if ($RefreshPeers) {
    if ($CheckOnly) {throw 'RefreshPeers cannot run in CheckOnly mode.'}
    & "$PSScriptRoot\as2-ssh.ps1" -Check -Wired $direct
    $ssh="$env:SystemRoot\System32\OpenSSH\ssh.exe"
    $config=& $ssh -G as2-edu 2>$null
    if (($config -notcontains 'hostname 192.168.123.18') -or ($config -notcontains 'user unitree')) {
        throw 'Configure the as2-edu SSH alias for the trusted wired Jetson first.'
    }
    $scriptText=[IO.File]::ReadAllText("$PSScriptRoot\inspect-as2-ros.sh").Replace([string][char]13,'')
    $encoded=[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($scriptText))
    $result=& $ssh -b $direct -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=5 -o ForwardAgent=no as2-edu "printf '%s' '$encoded' | base64 -d | bash"
    if ($LASTEXITCODE -ne 0 -or $result -notcontains 'END_GRAPH' -or
        !($result -match 'udp/192\.168\.123\.161:\d+@.*lidar_driver') -or
        !($result -match 'udp/192\.168\.123\.161:\d+@.*basic_service')) {
        throw 'Incomplete discovery. Keeping the previous trace.'
    }
    $tmp="$trace.new"
    $result | Set-Content -LiteralPath $tmp -Encoding UTF8
    Move-Item -LiteralPath $tmp -Destination $trace -Force
    Write-Host 'Updated the local peer list from the wired Jetson.'
}
$cli=@('-X','utf8','-u',"$PSScriptRoot\as2-sensors.py",'--robot',$Robot.IPAddressToString)
if (!$TaskAlias -and (Test-Path "$env:SystemRoot\System32\OpenSSH\ssh.exe")) {
    $target = & "$env:SystemRoot\System32\OpenSSH\ssh.exe" -G as2-capture 2>$null
    if ($target -match '^hostname ' -and $target -notcontains 'hostname as2-capture') { $TaskAlias='as2-capture' }
}
if ($TaskAlias) { $cli+=@('--task-alias',$TaskAlias) }
if ($direct) {
    $cli+=@('--wired',$direct)
    $sshPath = "$env:SystemRoot\System32\OpenSSH\ssh.exe"
    $aliasConfig = if (Test-Path $sshPath) { & $sshPath -G as2-edu 2>$null }
    if ($aliasConfig -contains 'hostname 192.168.123.18' -and $aliasConfig -contains 'user unitree') {
        $cli+='--onboard'
    }
}
$wireless=@(Get-NetAdapter -Physical | Where-Object { $_.InterfaceType -eq 71 -and $_.Status -eq 'Up' })
$wirelessIps=@(foreach ($nic in $wireless) {
    Get-NetIPAddress -InterfaceIndex $nic.ifIndex -AddressFamily IPv4 -AddressState Preferred |
        Where-Object { !$Source -or $_.IPAddress -eq $Source.IPAddressToString }
})
if ($wirelessIps.Count -eq 1) {
    $ip=$wirelessIps[0].IPAddress
    $cli+=@('--wifi',$ip)
    Write-Host "Wi-Fi: $ip / $($wirelessIps[0].InterfaceAlias)"
} elseif ($Mode -eq 'wifi') {throw 'Specify a single physical Wi-Fi IPv4 with -Source.'}
if ($Mode -eq 'wifi' -or ($Mode -eq 'bridge' -and !$Bridge)) {
    if (!$ip) { throw 'A managed wireless relay requires one Wi-Fi address.' }
    if (!(Test-Path -LiteralPath $trace) -or !(Select-String -Quiet -LiteralPath $trace -Pattern 'udp/192\.168\.123\.161:\d+@')) {
        throw 'No peer discovery trace. Connect the AS2 cable once and run with -RefreshPeers.'
    }
}
if ($Mode -eq 'wifi') {
    $r=@(Get-NetRoute -DestinationPrefix '192.168.123.161/32' -PolicyStore ActiveStore -ErrorAction SilentlyContinue)
    if ($r.Count -ne 1 -or $r[0].InterfaceIndex -ne $wirelessIps[0].InterfaceIndex -or $r[0].NextHop -ne $Robot.IPAddressToString) {
        throw 'Missing /32 route via the confirmed AS2 Wi-Fi address.'
    }
}
if ($Mode -eq 'wired' -and (Get-NetRoute -DestinationPrefix '192.168.123.161/32' -ErrorAction SilentlyContinue)) {
    throw 'Remove the temporary AS2 Wi-Fi route with as2-wifi-route.ps1 -Remove before a wired baseline.'
}
$cli+=@('--port',$Port,'--domain',$Domain,'--namespace',$Namespace,'--bridge-port',$BridgePort)
if ($Bridge) { $cli+=@('--bridge',$Bridge.IPAddressToString) }
elseif ($direct -or $ip) {
    $cli+=@('--bridge','127.0.0.1','--manage-relay')
    if ($RelayTopics) { $cli+=@('--relay-topics')+$RelayTopics }
}
if ($Mode -ne 'idle') { $cli+=@('--start',$Mode) }
if ($CheckOnly) {Write-Host 'AS2 preflight passed.';return}
& $python @cli
