#Requires -Version 5.1
# Bede's own container engine on Windows: Docker Engine in a small Linux
# environment that belongs to Bede alone, run by Windows' WSL 2. Docker
# Desktop is not used, opened or needed. packaging/windows/engine/ builds it
# and the installer carries it, so nothing is downloaded.
#
# BedeControl.ps1 and Install-Bede.ps1 load this file. `-EngineAction Run` is
# the hidden process that keeps the engine awake and carries two things over
# one local pipe (an SSH connection that never touches the network):
#   - this computer's AI model, on its own address, to Bede;
#   - home devices, on this computer's home address, to Bede.
# The engine sees one folder, %LOCALAPPDATA%\Bede. Its disk, which holds the
# family's records, is in %LOCALAPPDATA%\BedeEngine.
param([ValidateSet('Library', 'Run', 'Stop')][string]$EngineAction = 'Library')

$BedeEngineName = 'bede-engine'
$BedeEngineHome = Join-Path $env:LOCALAPPDATA 'BedeEngine'
$BedeEngineShared = Join-Path $env:LOCALAPPDATA 'Bede'
$BedeEngineCommand = '/usr/local/sbin/bede-engine'
$BedeEngineFolder = $PSScriptRoot
$BedeFirewallRule = 'Bede (home devices)'
# BedeControl.ps1 sets this to run programs without freezing its window.
$script:BedeEngineRunner = $null
$env:WSL_UTF8 = '1'
# Names of the settings that travel into the engine, never their values on a
# command line.
$env:WSLENV = 'COMPOSE_PROJECT_NAME:BEDE_INSTALL_CONTEXT:BEDE_CAMPUS_ID:BEDE_SNAPSHOT_CODE'

#region engine-logic
function ConvertTo-EngineArgument {
    # A Windows path in Bede's folder, as the engine sees it.
    param([string]$Value, [string]$Shared = $BedeEngineShared)
    $at = $Value.IndexOf($Shared, [StringComparison]::OrdinalIgnoreCase)
    if ($at -lt 0) { return $Value }
    $rest = $Value.Substring($at + $Shared.Length)
    if ($rest -and $rest[0] -notin '\', '/', ':', ',') { return $Value }
    return $Value.Substring(0, $at) + '/bede' + $rest.Replace('\', '/')
}

function Get-EngineArguments {
    # The wsl.exe arguments that run `docker <arguments>` in <folder>.
    param([string]$Folder, [string[]]$Arguments)
    $at = ConvertTo-EngineArgument $Folder
    if (-not $at.StartsWith('/bede')) { $at = '/bede' }  # nothing else is visible there
    return @('-d', $BedeEngineName, '--exec', $BedeEngineCommand, 'docker', $at) +
        @($Arguments | ForEach-Object { ConvertTo-EngineArgument $_ })
}

function Test-HomeAddress {
    param([string]$Address)
    return $Address -cmatch '^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)\d{1,3}(\.\d{1,3}){1,2}$'
}

function Get-TunnelArguments {
    param([string]$Key, [string]$Address)
    $all = @('-N', '-T', '-F', 'NUL', '-i', ('"' + $Key + '"'),
        '-o', 'IdentitiesOnly=yes', '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=NUL', '-o', 'LogLevel=ERROR',
        '-o', 'ServerAliveInterval=30',
        '-o', ('"ProxyCommand=wsl.exe -d ' + $BedeEngineName + ' --exec /usr/sbin/sshd -i -f /etc/bede-sshd_config"'),
        '-R', '172.17.0.1:11434:127.0.0.1:11434')
    if ($Address) { foreach ($port in 80, 443) { $all += @('-L', ($Address + ':' + $port + ':127.0.0.1:' + $port)) } }
    return $all + 'root@bede'
}
#endregion engine-logic

function Write-EngineLog([string]$Message) {
    New-Item -ItemType Directory -Force -Path $BedeEngineHome | Out-Null
    Add-Content -Encoding UTF8 -LiteralPath (Join-Path $BedeEngineHome 'engine.log') -Value ((Get-Date -Format s) + ' ' + $Message)
}

function Invoke-Wsl([string[]]$Arguments) {
    if ($script:BedeEngineRunner) { return & $script:BedeEngineRunner $Arguments }
    $ErrorActionPreference = 'Continue'
    $out = @(& wsl.exe @Arguments 2>&1 | ForEach-Object { "$_" })
    return @{ Code = $LASTEXITCODE; Output = $out }
}

function Invoke-EngineDocker {
    # `docker <arguments>` in the current folder; read $LASTEXITCODE after.
    $all = Get-EngineArguments -Folder (Get-Location).ProviderPath -Arguments @($args | ForEach-Object { $_ })
    & wsl.exe @all
}

function Test-BedeEngine { return (Invoke-Wsl (Get-EngineArguments '' @('info'))).Code -eq 0 }

function Test-EngineInstalled {
    $names = (Invoke-Wsl @('-l', '-q')).Output | ForEach-Object { $_.Replace("`0", '').Trim() }
    return @($names) -ccontains $BedeEngineName
}

function Start-Elevated([string]$Program, [string[]]$Arguments) {
    # Windows asks for approval. $false when it was refused.
    try { $process = Start-Process -FilePath $Program -ArgumentList $Arguments -Verb RunAs -WindowStyle Hidden -PassThru -Wait } catch { return $false }
    Write-EngineLog ($Program + ' (elevated) exited ' + $process.ExitCode)
    return $true
}

function Install-BedeEngine {
    # One word: ready, restart, declined, virtualization, damaged or failed.
    $asked = $false
    if ((Invoke-Wsl @('--version')).Code -ne 0) {
        if (-not (Start-Elevated 'wsl.exe' @('--install', '--no-distribution'))) { return 'declined' }
        $asked = $true
    }
    $file = Join-Path $BedeEngineFolder 'bede-engine.tar.gz'
    $expected = Join-Path $BedeEngineFolder 'bede-engine.sha256'
    if (-not (Test-Path -LiteralPath $file) -or -not (Test-Path -LiteralPath $expected) -or
        (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne (Get-Content -LiteralPath $expected -Raw).Trim()) { return 'damaged' }
    New-Item -ItemType Directory -Force -Path $BedeEngineHome | Out-Null
    $import = @('--import', $BedeEngineName, (Join-Path $BedeEngineHome 'disk'), $file, '--version', '2')
    $result = Invoke-Wsl $import
    if ($result.Code -eq 0) { return 'ready' }
    Write-EngineLog ('import exited ' + $result.Code + ' ' + ($result.Output -join ' '))
    if (-not (Get-CimInstance Win32_ComputerSystem).HypervisorPresent -and
        -not @(Get-CimInstance Win32_Processor)[0].VirtualizationFirmwareEnabled) { return 'virtualization' }
    # The Windows part that runs it is off, or waiting for a restart.
    if (-not $asked -and -not (Start-Elevated 'wsl.exe' @('--install', '--no-distribution'))) { return 'declined' }
    return 'restart'
}

function Allow-HomeDevices {
    # Windows Firewall lets devices on this network, and no others, reach the
    # two web ports. Asked once; refusing leaves Bede on this computer only.
    if (Get-NetFirewallRule -DisplayName $BedeFirewallRule -ErrorAction SilentlyContinue) { return }
    $ssh = (Get-Command ssh.exe).Source
    $rule = "New-NetFirewallRule -DisplayName '$BedeFirewallRule' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 80,443 -RemoteAddress LocalSubnet -Program '$ssh'"
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($rule))
    Start-Elevated 'powershell.exe' @('-NoProfile', '-EncodedCommand', $encoded) | Out-Null
}

function Set-HomeDevices([string]$Address) {
    # 'auto' (this computer's home address), one address, or '' for this
    # computer only. The keeper reads it within a few seconds.
    New-Item -ItemType Directory -Force -Path $BedeEngineHome | Out-Null
    Set-Content -LiteralPath (Join-Path $BedeEngineHome 'home-devices') -Value ($Address + ' ') -NoNewline
    if ($Address) { Allow-HomeDevices }
}

function Get-HomeAddress {
    $file = Join-Path $BedeEngineHome 'home-devices'
    $address = if (Test-Path -LiteralPath $file) { (Get-Content -LiteralPath $file -Raw).Trim() } else { '' }
    if ($address -eq 'auto') {
        $network = Get-NetIPConfiguration -ErrorAction SilentlyContinue | Where-Object { $_.IPv4DefaultGateway } | Select-Object -First 1
        $address = if ($network) { @($network.IPv4Address)[0].IPAddress } else { '' }
    }
    if (Test-HomeAddress $address) { return $address }
    return ''
}

function Invoke-EngineStart {
    $key = Join-Path $BedeEngineHome 'key'
    if (-not (Test-Path -LiteralPath $key)) { & cmd.exe /c ('ssh-keygen.exe -q -t ed25519 -N "" -f "' + $key + '"') | Out-Null }
    $public = (Get-Content -LiteralPath ($key + '.pub') -Raw).Trim()
    return Invoke-Wsl @('-d', $BedeEngineName, '--exec', $BedeEngineCommand, 'start', $BedeEngineShared, $public)
}

function Start-BedeEngine {
    # <InstallFolder> is the Bede about to run; <HomeDevices> as Set-HomeDevices.
    param([string]$InstallFolder, [string]$HomeDevices)
    # A finished setup without the mark was made on another engine and its
    # records are there. An empty engine is never put in front of them.
    $mark = Join-Path $InstallFolder '.bede-engine'
    $settings = Join-Path $InstallFolder '.env'
    if ((Test-Path -LiteralPath $settings) -and (Get-Item -LiteralPath $settings).Length -gt 0 -and
        -not (Test-Path -LiteralPath $mark)) { return 'other_engine' }
    if (-not (Test-EngineInstalled)) {
        $installed = Install-BedeEngine
        if ($installed -ne 'ready') { return $installed }
    }
    New-Item -ItemType Directory -Force -Path $InstallFolder, $BedeEngineHome | Out-Null
    Set-Content -LiteralPath $mark -Value '' -NoNewline
    $started = Invoke-EngineStart
    if ($started.Code -ne 0) { Write-EngineLog ('start exited ' + $started.Code + ' ' + ($started.Output -join ' ')); return 'failed' }

    Set-HomeDevices $HomeDevices
    Remove-Item -LiteralPath (Join-Path $BedeEngineHome 'stop') -ErrorAction SilentlyContinue
    # The keeper runs from the engine's own folder, so removing or replacing
    # the installed app never pulls it away.
    $keeper = Join-Path $BedeEngineHome 'BedeEngine.ps1'
    Copy-Item -LiteralPath (Join-Path $BedeEngineFolder 'BedeEngine.ps1') -Destination $keeper -Force
    $line = '-NoLogo -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $keeper + '" -EngineAction Run'
    $signIn = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
    # Missing on a new account. -Force would empty an existing one.
    if (-not (Test-Path $signIn)) { New-Item -Path $signIn | Out-Null }
    Set-ItemProperty -Path $signIn -Name 'BedeEngine' -Value ('powershell.exe ' + $line)
    Start-Process -FilePath 'powershell.exe' -ArgumentList $line -WindowStyle Hidden
    return 'ready'
}

function Stop-Tunnel {
    $file = Join-Path $BedeEngineHome 'tunnel.pid'
    if (-not (Test-Path -LiteralPath $file)) { return }
    $process = Get-Process -Id ([int](Get-Content -LiteralPath $file -Raw)) -ErrorAction SilentlyContinue
    if ($process -and $process.ProcessName -eq 'ssh') { Stop-Process -Id $process.Id -Force }
    Remove-Item -LiteralPath $file -ErrorAction SilentlyContinue
}

if ($EngineAction -eq 'Run') {
    # One keeper at a time; a second start just leaves.
    $only = New-Object System.Threading.Mutex($false, 'Local\BedeEngineKeeper')
    if (-not $only.WaitOne(0)) { exit 0 }
    $stop = Join-Path $BedeEngineHome 'stop'
    while (-not (Test-Path -LiteralPath $stop) -and (Test-Path -LiteralPath $BedeEngineHome)) {
        $started = Invoke-EngineStart
        if ($started.Code -ne 0) { Write-EngineLog ('start exited ' + $started.Code + ' ' + ($started.Output -join ' ')) }
        $address = Get-HomeAddress
        $errors = Join-Path $BedeEngineHome 'tunnel.log'
        $tunnel = Start-Process -FilePath 'ssh.exe' -WindowStyle Hidden -PassThru -RedirectStandardError $errors `
            -ArgumentList (Get-TunnelArguments -Key (Join-Path $BedeEngineHome 'key') -Address $address)
        Set-Content -LiteralPath (Join-Path $BedeEngineHome 'tunnel.pid') -Value $tunnel.Id
        # A new home address (another network, or a change in setup) needs a
        # new tunnel.
        while (-not $tunnel.WaitForExit(10000)) { if ((Get-HomeAddress) -cne $address) { Stop-Tunnel } }
        Start-Sleep -Seconds 3
    }
    exit 0
}
if ($EngineAction -eq 'Stop') {
    # Before Bede is removed. The records stay on the engine's disk.
    New-Item -ItemType File -Force -Path (Join-Path $BedeEngineHome 'stop') | Out-Null
    Remove-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'BedeEngine' -ErrorAction SilentlyContinue
    Stop-Tunnel
    & wsl.exe --terminate $BedeEngineName | Out-Null
    exit 0
}
