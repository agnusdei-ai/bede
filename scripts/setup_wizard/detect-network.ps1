# Windows counterpart of detect-network.sh: prints what this computer knows
# about its home or school network, one KEY=VALUE per line, for
# `docker run --env-file` (setup-gui.bat). Reads only, sends nothing, changes
# nothing. Every value may be empty; the wizard then asks rather than guesses.
$ErrorActionPreference = 'SilentlyContinue'
$ip = ''; $prefix = ''; $gw = ''; $dhcp = 'unknown'; $dns = ''; $search = ''; $short = ''
$cfg = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -ne $null -and $_.NetAdapter.Status -eq 'Up' } | Select-Object -First 1
if ($cfg) {
  $gw = [string]$cfg.IPv4DefaultGateway.NextHop
  $addr = $cfg.IPv4Address | Select-Object -First 1
  if ($addr) {
    $ip = [string]$addr.IPAddress
    $prefix = [string]$addr.PrefixLength
    $dhcp = if ($addr.PrefixOrigin -eq 'Dhcp') { 'yes' } else { 'no' }
  }
  $servers = Get-DnsClientServerAddress -InterfaceIndex $cfg.InterfaceIndex -AddressFamily IPv4
  if ($servers) { $dns = (($servers.ServerAddresses | Select-Object -First 3) -join ',') }
  $client = Get-DnsClient -InterfaceIndex $cfg.InterfaceIndex
  if ($client -and $client.ConnectionSpecificSuffix) { $search = [string]$client.ConnectionSpecificSuffix }
}
$short = $env:COMPUTERNAME
"HOST_LAN_IP=$ip"
"HOST_LAN_PREFIX=$prefix"
"HOST_GATEWAY=$gw"
"HOST_DHCP=$dhcp"
"HOST_DNS=$dns"
"HOST_SEARCH_DOMAIN=$search"
"HOST_SHORTNAME=$short"
