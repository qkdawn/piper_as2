# Windows direct cable to the AS2 EDU. No password or private key is stored here.
[CmdletBinding()]
param([int]$InterfaceIndex, [switch]$Check)
$ErrorActionPreference = 'Stop'
$board = '192.168.123.18'
$source = '192.168.123.99'
$adapters = @(Get-NetAdapter -Physical | Where-Object {
    $_.Status -eq 'Up' -and $_.InterfaceType -eq 6 -and
    (!$InterfaceIndex -or $_.ifIndex -eq $InterfaceIndex)
})
if ($adapters.Count -ne 1) {
    throw 'Connect one physical Ethernet adapter to the AS2 or specify -InterfaceIndex <number>.'
}
$nic = $adapters[0]
$idx = [int]$nic.ifIndex
Write-Host "Ethernet $idx ($($nic.Name))  $source -> $board"

if (!(Get-NetIPAddress -InterfaceIndex $idx -IPAddress $source -ErrorAction SilentlyContinue)) {
    if ($Check) { throw "Address $source is missing. Run without -Check to configure the direct link." }
    # Elevate only the address addition. Keep SSH in the original user session.
    # AddIPAddress is temporary and leaves Wi-Fi, DHCP and default routes alone.
    $setup = @'
$ErrorActionPreference = 'Stop'
$idx = __INDEX__
$nic = Get-NetAdapter -Physical | Where-Object { $_.ifIndex -eq $idx }
if ($nic.Status -ne 'Up' -or $nic.InterfaceType -ne 6 -or
    [guid]$nic.InterfaceGuid -ne [guid]'__GUID__') { exit 41 }
if (Get-NetRoute -InterfaceIndex $idx -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue) { exit 42 }
if (Get-NetIPAddress -IPAddress '192.168.123.99' -ErrorAction SilentlyContinue) { exit 43 }
Add-Type -Namespace As2Network -Name IPHelper -MemberDefinition '[System.Runtime.InteropServices.DllImport("iphlpapi.dll")] public static extern uint AddIPAddress(uint Address, uint Mask, uint IfIndex, out uint Context, out uint Instance);'
$addr = [BitConverter]::ToUInt32(([Net.IPAddress]'192.168.123.99').GetAddressBytes(),0)
$mask = [BitConverter]::ToUInt32(([Net.IPAddress]'255.255.255.0').GetAddressBytes(),0)
[uint32]$context = 0
[uint32]$instance = 0
exit ([As2Network.IPHelper]::AddIPAddress($addr,$mask,$idx,[ref]$context,[ref]$instance))
'@
    $setup = $setup.Replace('__INDEX__', "$idx").Replace('__GUID__', ([guid]$nic.InterfaceGuid).ToString())
    $argsText = '-NoProfile -NonInteractive -Command "' + $setup.Replace('"','\"') + '"'
    $child = Start-Process -FilePath "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" `
        -Verb RunAs -WindowStyle Hidden -ArgumentList $argsText -PassThru -Wait
    if ($child.ExitCode -eq 42) { throw 'Ethernet has a gateway. Check the direct cable to the AS2.' }
    if ($child.ExitCode) { throw "Temporary address setup failed ($($child.ExitCode))." }
    Start-Sleep -Seconds 3
}
if (!(Get-NetIPAddress -InterfaceIndex $idx -IPAddress $source -AddressState Preferred -PrefixLength 24 -ErrorAction SilentlyContinue)) {
    throw "The Ethernet address $source/24 is not ready. Check for an address conflict."
}
if ($Check) {
    # Read only the server's identification line. No authentication attempt.
    $client = [Net.Sockets.TcpClient]::new([Net.IPEndPoint]::new([Net.IPAddress]$source, 0))
    try {
        if (!$client.ConnectAsync($board, 22).Wait(5000)) { throw 'SSH connection timed out.' }
        $client.ReceiveTimeout = 5000
        $reader = [IO.StreamReader]::new($client.GetStream())
        $banner = $reader.ReadLine()
        if ($banner -notmatch '^SSH-2\.0-') { throw 'No SSH 2.0 identification received.' }
        Write-Host "SSH ready at ${board}:22 ($banner)"
    } finally { $client.Dispose() }
    return
}
$ssh = "$env:SystemRoot\System32\OpenSSH\ssh.exe"
if ((Test-Path "$HOME\.ssh\id_ed25519_as2_edu") -and
    ((& $ssh -G as2-edu 2>$null) -contains "hostname $board")) {
    & $ssh as2-edu
} else {
    & $ssh -b $source -o ConnectTimeout=8 -o ForwardAgent=no "unitree@$board"
}
