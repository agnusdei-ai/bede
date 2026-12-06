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

# Every physical connection with an address: iface|kind|ip|prefix|speed_mbps|band_ghz|wifi_gen|signal_dbm|default
$links = @()
$wlan = (netsh wlan show interfaces) -join "`n"
foreach ($a in (Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' })) {
  $v4 = Get-NetIPAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '169.254.*' } | Select-Object -First 1
  if (-not $v4) { continue }
  $speed = [string][math]::Round($a.ReceiveLinkSpeed / 1000000)
  $kind = 'wired'; $band = ''; $gen = ''; $sig = ''
  if ($a.PhysicalMediaType -eq 'Native 802.11' -or $a.NdisPhysicalMedium -eq 9) {
    $kind = 'wifi'
    if ($wlan -match 'Band\s*:\s*([0-9.]+) GHz') { $band = $Matches[1] }
    if ($wlan -match 'Radio type\s*:\s*802\.11(\w+)') {
      $gen = @{ 'n' = '4'; 'ac' = '5'; 'ax' = '6'; 'be' = '7' }[$Matches[1]]
      if ($gen -eq '6' -and $band -eq '6') { $gen = '6E' }
    }
    # Windows reports signal as a percentage; about (percent / 2) - 100 in dBm.
    if ($wlan -match 'Signal\s*:\s*(\d+)%') { $sig = [string]([int]$Matches[1] / 2 - 100) }
  }
  $isDefault = if ($cfg -and $cfg.InterfaceIndex -eq $a.ifIndex) { '1' } else { '0' }
  $links += "$($a.Name)|$kind|$($v4.IPAddress)|$($v4.PrefixLength)|$speed|$band|$gen|$sig|$isDefault"
}
"HOST_LAN_IP=$ip"
"HOST_LAN_PREFIX=$prefix"
"HOST_GATEWAY=$gw"
"HOST_DHCP=$dhcp"
"HOST_DNS=$dns"
"HOST_SEARCH_DOMAIN=$search"
"HOST_SHORTNAME=$short"
"HOST_LINKS=$($links -join ';')"
