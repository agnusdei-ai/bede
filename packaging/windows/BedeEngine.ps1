#Requires -Version 5.1
# Bede's own container engine on Windows: Docker Engine in a small Linux
# environment that belongs to Bede alone, run by Windows' WSL 2.
# packaging/windows/engine/ builds it and the installer carries it, so nothing
# is downloaded, and Bede runs on no other. A Bede set up by an older version has
# its records somewhere else, so nothing is started in front of it (Test-OlderBede).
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

function Test-OlderBede {
    # A Bede set up before it had its own engine: anything a finished setup or a
    # backup leaves in its folder, without the engine's mark. Its records are not
    # in this engine. Only Bede's own files are read; no other program is asked.
    # An older one in the other place Bede is installed counts too: a new, empty
    # Bede beside it would hide its records. bede-engine.sh has the same list.
    param([string]$InstallFolder)
    if (Test-Path -LiteralPath (Join-Path $InstallFolder '.bede-engine')) { return $false }
    foreach ($folder in $InstallFolder, (Join-Path $env:LOCALAPPDATA 'Bede\app')) {
        if (-not (Test-Path -LiteralPath $folder) -or (Test-Path -LiteralPath (Join-Path $folder '.bede-engine'))) { continue }
        if (@(Get-ChildItem -LiteralPath $folder -Force | Where-Object {
            ($_.Name -ceq '.env' -and $_.Length -gt 0) -or
            $_.Name -cmatch '^(\.env\.(before|replaced|kept)-.+|bede-root-ca\.crt|snapshot-(status|key\.pub|undo|interrupted|opened|folder))$'
        }).Count -gt 0) { return $true }
    }
    return $false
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
    # A line that can't be kept never stops Bede. One earlier file is kept.
    New-Item -ItemType Directory -Force -Path $BedeEngineHome | Out-Null
    $log = Join-Path $BedeEngineHome 'engine.log'
    if ((Test-Path -LiteralPath $log) -and (Get-Item -LiteralPath $log).Length -gt 1MB) {
        Move-Item -LiteralPath $log -Destination ($log + '.1') -Force -ErrorAction SilentlyContinue
    }
    Add-Content -Encoding UTF8 -LiteralPath $log -Value ((Get-Date -Format s) + ' ' + $Message) -ErrorAction SilentlyContinue
}

function Invoke-Wsl([string[]]$Arguments, [int]$Seconds = 0) {
    # <Seconds> is the longest to wait, 0 for as long as it takes. WSL can stop
    # answering, and a hidden program must not wait on it forever. Code 124
    # means it was stopped.
    if ($script:BedeEngineRunner) { return & $script:BedeEngineRunner $Arguments $Seconds }
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = 'wsl.exe'
    $info.Arguments = @($Arguments | ForEach-Object {
        if ($_ -ne '' -and $_ -notmatch '[\s"]') { $_ } else { '"' + (($_ -replace '(\\*)"', '$1$1\"') -replace '(\\+)$', '$1$1') + '"' }
    }) -join ' '
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $process = [System.Diagnostics.Process]::Start($info)
    $reads = @($process.StandardOutput.ReadToEndAsync(), $process.StandardError.ReadToEndAsync())
    $limit = if ($Seconds -gt 0) { $Seconds * 1000 } else { -1 }
    if (-not $process.WaitForExit($limit)) {
        try { $process.Kill() } catch { }
        return @{ Code = 124; Output = @('no answer in ' + $Seconds + ' seconds') }
    }
    $text = ''
    foreach ($read in $reads) { if ($read.Wait(5000)) { $text += $read.Result + "`n" } }
    return @{ Code = $process.ExitCode; Output = @($text -split "`r?`n" | Where-Object { $_ }) }
}

function Invoke-EngineDocker {
    # `docker <arguments>` in the current folder; read $LASTEXITCODE after.
    $all = Get-EngineArguments -Folder (Get-Location).ProviderPath -Arguments @($args | ForEach-Object { $_ })
    & wsl.exe @all
}

function Test-EngineInstalled {
    # $null when WSL did not answer. Two minutes: without WSL, Windows itself
    # offers to install it and waits one minute for a key nobody can press.
    $list = Invoke-Wsl @('-l', '-q') 120
    if ($list.Code -eq 124) { return $null }
    return @($list.Output | ForEach-Object { $_.Replace("`0", '').Trim() }) -ccontains $BedeEngineName
}

function Start-Elevated([string]$Program, [string[]]$Arguments) {
    # Windows asks for approval. Its exit code, or $null when it was refused.
    try { $process = Start-Process -FilePath $Program -ArgumentList $Arguments -Verb RunAs -WindowStyle Hidden -PassThru -Wait } catch { return $null }
    Write-EngineLog ($Program + ' (elevated) exited ' + $process.ExitCode)
    return $process.ExitCode
}

function Enable-Wsl {
    # One word: restart, declined or failed. 3010 means a restart is needed.
    $code = Start-Elevated 'wsl.exe' @('--install', '--no-distribution')
    if ($null -eq $code) { return 'declined' }
    if ($code -ne 0 -and $code -ne 3010) { return 'failed' }
    return 'restart'
}

function Get-RestartAnswer {
    # 'restart' the first time. If this computer has restarted since that was
    # said and it still doesn't work, saying it again would never end.
    $said = Join-Path $BedeEngineHome 'restart-asked'
    if ((Test-Path -LiteralPath $said) -and
        (Get-CimInstance Win32_OperatingSystem).LastBootUpTime -gt (Get-Item -LiteralPath $said).LastWriteTime) {
        Remove-Item -LiteralPath $said
        return 'failed'
    }
    if (-not (Test-Path -LiteralPath $said)) { New-Item -ItemType File -Force -Path $said | Out-Null }
    return 'restart'
}

function Install-BedeEngine {
    # One word: ready, restart, declined, virtualization, damaged or failed.
    $asked = ''
    $version = (Invoke-Wsl @('--version') 120).Code
    if ($version -eq 124) { return 'failed' }
    if ($version -ne 0) {
        $asked = Enable-Wsl
        if ($asked -ne 'restart') { return $asked }
    }
    $file = Join-Path $BedeEngineFolder 'bede-engine.tar.gz'
    $expected = Join-Path $BedeEngineFolder 'bede-engine.sha256'
    if (-not (Test-Path -LiteralPath $file) -or -not (Test-Path -LiteralPath $expected) -or
        (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne (Get-Content -LiteralPath $expected -Raw).Trim()) { return 'damaged' }
    New-Item -ItemType Directory -Force -Path $BedeEngineHome | Out-Null
    $import = @('--import', $BedeEngineName, (Join-Path $BedeEngineHome 'disk'), $file, '--version', '2')
    $result = Invoke-Wsl $import 1800
    if ($result.Code -eq 0) {
        Remove-Item -LiteralPath (Join-Path $BedeEngineHome 'restart-asked') -ErrorAction SilentlyContinue
        return 'ready'
    }
    Write-EngineLog ('import exited ' + $result.Code + ' ' + ($result.Output -join ' '))
    if (-not (Get-CimInstance Win32_ComputerSystem).HypervisorPresent -and
        -not @(Get-CimInstance Win32_Processor)[0].VirtualizationFirmwareEnabled) { return 'virtualization' }
    # The Windows part that runs it is off, or waiting for a restart.
    if (-not $asked) {
        $asked = Enable-Wsl
        if ($asked -ne 'restart') { return $asked }
    }
    return Get-RestartAnswer
}

function Allow-HomeDevices([string]$Address) {
    # Windows Firewall lets devices on this network, and no others, reach the
    # two web ports. Asked once for each choice made in setup; refusing leaves
    # Bede on this computer only. Setup itself asks again (Reset-HomeDevicesQuestion).
    if (Get-NetFirewallRule -DisplayName $BedeFirewallRule -ErrorAction SilentlyContinue) { return }
    $asked = Join-Path $BedeEngineHome 'firewall-asked'
    if ((Test-Path -LiteralPath $asked) -and "$(Get-Content -LiteralPath $asked -Raw)".Trim() -ceq $Address) { return }
    Set-Content -LiteralPath $asked -Value $Address -NoNewline
    $ssh = (Get-Command ssh.exe).Source
    $rule = "New-NetFirewallRule -DisplayName '$BedeFirewallRule' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 80,443 -RemoteAddress LocalSubnet -Program '$ssh'"
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($rule))
    Start-Elevated 'powershell.exe' @('-NoProfile', '-EncodedCommand', $encoded) | Out-Null
}

function Reset-HomeDevicesQuestion { Remove-Item -LiteralPath (Join-Path $BedeEngineHome 'firewall-asked') -ErrorAction SilentlyContinue }

function Get-HomeSetting {
    # What Set-HomeDevices was last given; '' for this computer only, $null
    # when the file is being written at this moment.
    $file = Join-Path $BedeEngineHome 'home-devices'
    if (-not (Test-Path -LiteralPath $file)) { return '' }
    $text = Get-Content -LiteralPath $file -Raw -ErrorAction SilentlyContinue
    if ($text) { return $text.Trim() }
    return $null
}

function Set-HomeDevices([string]$Address) {
    # 'auto' (this computer's home address), one address, or '' for this
    # computer only. The keeper reads it within a few seconds.
    New-Item -ItemType Directory -Force -Path $BedeEngineHome | Out-Null
    if ((Get-HomeSetting) -cne $Address) {
        Set-Content -LiteralPath (Join-Path $BedeEngineHome 'home-devices') -Value ($Address + ' ') -NoNewline
    }
    if ($Address) { Allow-HomeDevices $Address }
}

function Get-HomeAddress([string]$Setting = (Get-HomeSetting), [string]$Open = '') {
    # The address to open now, or '' when this computer does not have it (yet).
    # <Open> stays while this computer still has it, so a VPN that connects
    # does not take the home's address away.
    $address = $Setting
    if ($address -eq 'auto') {
        $have = @(Get-NetIPConfiguration -ErrorAction SilentlyContinue | Where-Object { $_.IPv4DefaultGateway } |
            ForEach-Object { @($_.IPv4Address)[0].IPAddress })
        $address = if ($Open -and $have -ccontains $Open) { $Open } elseif ($have.Count) { $have[0] } else { '' }
    } elseif ($address -and -not (Get-NetIPAddress -IPAddress $address -ErrorAction SilentlyContinue)) { $address = '' }
    if (Test-HomeAddress $address) { return $address }
    return ''
}

function Invoke-EngineStart {
    $key = Join-Path $BedeEngineHome 'key'
    if (-not (Test-Path -LiteralPath $key)) { & cmd.exe /c ('ssh-keygen.exe -q -t ed25519 -N "" -f "' + $key + '"') | Out-Null }
    $public = (Get-Content -LiteralPath ($key + '.pub') -Raw).Trim()
    $started = Invoke-Wsl @('-d', $BedeEngineName, '--exec', $BedeEngineCommand, 'start', $BedeEngineShared, $public) 300
    if ($started.Code -ne 0) { Write-EngineLog ('start exited ' + $started.Code + ' ' + ($started.Output -join ' ')) }
    return $started
}

function Start-BedeEngine {
    # <InstallFolder> is the Bede about to run; <HomeDevices> as Set-HomeDevices.
    param([string]$InstallFolder, [string]$HomeDevices)
    # One at a time: a second window would put the engine in place twice, and
    # take its refusal for a Windows part that is missing.
    $only = New-Object System.Threading.Mutex($false, 'Local\BedeEngineStart')
    $mine = $false
    $limit = (Get-Date).AddMinutes(30)
    try {
        while (-not $mine) {
            try { $mine = $only.WaitOne(200) } catch [System.Threading.AbandonedMutexException] { $mine = $true }
            if (-not $mine -and (Get-Date) -ge $limit) { Write-EngineLog 'another start did not finish'; return 'failed' }
            if ('System.Windows.Forms.Application' -as [type]) { [System.Windows.Forms.Application]::DoEvents() }
        }
        return Start-BedeEngineAlone $InstallFolder $HomeDevices
    } finally {
        if ($mine) { $only.ReleaseMutex() }
        $only.Dispose()
    }
}

function Start-BedeEngineAlone([string]$InstallFolder, [string]$HomeDevices) {
    # An empty engine is never put in front of a family's records.
    if (Test-OlderBede $InstallFolder) { return 'older_bede' }
    $mark = Join-Path $InstallFolder '.bede-engine'
    $there = Test-EngineInstalled
    if ($null -eq $there) { Write-EngineLog 'WSL is not answering'; return 'failed' }
    if (-not $there) {
        $installed = Install-BedeEngine
        if ($installed -ne 'ready') { return $installed }
    }
    New-Item -ItemType Directory -Force -Path $InstallFolder, $BedeEngineHome | Out-Null
    Set-Content -LiteralPath $mark -Value '' -NoNewline
    if ((Invoke-EngineStart).Code -ne 0) { return 'failed' }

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

# Run in the engine once a minute: 0 is well, 3 Docker is not answering, 4 the
# door to this computer's AI model did not open.
$BedeEngineLook = 'timeout 20 docker info >/dev/null 2>&1 || exit 3; netstat -ltn | grep -qF 172.17.0.1:11434 || exit 4'
$script:Reopened = 0

function Get-TunnelState([string]$Address) {
    $code = (Invoke-Wsl @('-d', $BedeEngineName, '--exec', 'sh', '-c', $BedeEngineLook) 60).Code
    if ($code -eq 0 -and $Address -and
        -not (Get-NetTCPConnection -State Listen -LocalAddress $Address -LocalPort 443 -ErrorAction SilentlyContinue)) { return 4 }
    return $code
}

function Watch-Tunnel($Tunnel, [string]$Setting, [string]$Address) {
    # Returns once this tunnel has ended, or was closed so a new one is made.
    # It carries lessons to the AI model, so a passing change never closes it.
    $moved = 0
    $quiet = 0
    for ($turn = 1; -not $Tunnel.WaitForExit(10000); $turn++) {
        if (Test-Path -LiteralPath (Join-Path $BedeEngineHome 'stop')) { Stop-Tunnel; return }
        # A choice made in setup counts at once.
        $now = Get-HomeSetting
        if ($null -ne $now -and $now -cne $Setting) { $script:Reopened = 0; Stop-Tunnel; return }
        # Another network, seen twice in a row half a minute apart.
        if ($turn % 3) { continue }
        if ((Get-HomeAddress $Setting $Address) -ceq $Address) { $moved = 0 } else { $moved++ }
        if ($moved -ge 2) { $script:Reopened = 0; Stop-Tunnel; return }
        if ($turn % 6) { continue }
        $state = Get-TunnelState $Address
        if ($state -eq 0) { $quiet = 0; $script:Reopened = 0 }
        elseif ($state -eq 4) {
            # Tried three times. Another program may own the port for good.
            $quiet = 0
            if ($script:Reopened -lt 3) { $script:Reopened++; Write-EngineLog 'a door did not open; trying again'; Stop-Tunnel; return }
        } else {
            # Docker stopped. It is started again with the tunnel left open.
            $quiet++
            if ($quiet -ge 2) { $quiet = 0; Invoke-EngineStart | Out-Null }
        }
    }
}

function Invoke-Keeper {
    $wait = 3
    while (-not (Test-Path -LiteralPath (Join-Path $BedeEngineHome 'stop')) -and (Test-Path -LiteralPath $BedeEngineHome)) {
        $began = Get-Date
        if ((Invoke-EngineStart).Code -eq 0) {
            $setting = "$(Get-HomeSetting)"
            $address = Get-HomeAddress $setting
            try {
                $tunnel = Start-Process -FilePath 'ssh.exe' -WindowStyle Hidden -PassThru -RedirectStandardError (Join-Path $BedeEngineHome 'tunnel.log') `
                    -ArgumentList (Get-TunnelArguments -Key (Join-Path $BedeEngineHome 'key') -Address $address)
                Set-Content -LiteralPath (Join-Path $BedeEngineHome 'tunnel.pid') -Value $tunnel.Id
                Watch-Tunnel $tunnel $setting $address
            } catch { Write-EngineLog ('tunnel: ' + $_) }
        }
        # Repeated quick failures are tried less and less often.
        if (((Get-Date) - $began).TotalSeconds -ge 60) { $wait = 3 }
        Start-Sleep -Seconds $wait
        $wait = [Math]::Min($wait * 2, 30)
    }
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
    Invoke-Keeper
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
