#Requires -Version 5.1
# Bede's real engine on a throwaway Windows computer: the real BedeEngine.ps1,
# the real engine file, WSL 2 and Docker Engine. No stand-ins. Run by
# build-windows-installer.yml with the engine in engine-build/.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$app = Join-Path $env:RUNNER_TEMP 'app folder'
New-Item -ItemType Directory -Force -Path $app | Out-Null
Copy-Item (Join-Path $root 'packaging\windows\BedeEngine.ps1'), (Join-Path $root 'engine-build\*') -Destination $app
. (Join-Path $app 'BedeEngine.ps1')

$script:bad = 0
function Check([string]$What, [bool]$Passed, $Detail = '') {
    if (-not $Passed) { $script:bad++ }
    Write-Host (@('FAIL', 'PASS')[[int]$Passed] + '  ' + $What + $(if (-not $Passed) { '  ' + ($Detail -join ' | ') }))
}
function Docker([string[]]$Arguments) { return Invoke-Wsl (Get-EngineArguments $install $Arguments) }
function Wait-For([scriptblock]$Probe, [int]$Seconds = 60) {
    for ($i = 0; $i -lt $Seconds; $i++) { if (& $Probe) { return $true }; Start-Sleep 1 }
    return $false
}
# Port 443: GitHub's Windows computers already use port 80 for themselves.
function Get-Page([string]$Address) {
    return "$(& curl.exe -s --max-time 5 ('http://' + $Address + ':443/'))"
}

$install = Join-Path $BedeEngineShared 'A Family''s Bede'
New-Item -ItemType Directory -Force -Path $install | Out-Null

# An older Bede is left alone.
Set-Content (Join-Path $install '.env') 'A=1'
Check 'an older Bede is refused and unmarked' ((Start-BedeEngine $install '') -eq 'older_bede' -and
    -not (Test-Path (Join-Path $install '.bede-engine')))
Remove-Item (Join-Path $install '.env')

# The AI model: a stand-in web server on this computer's own address.
$model = Start-Job { $l = New-Object Net.HttpListener; $l.Prefixes.Add('http://127.0.0.1:11434/'); $l.Start()
    while ($true) { $c = $l.GetContext(); $b = [Text.Encoding]::ASCII.GetBytes('model'); $c.Response.OutputStream.Write($b, 0, 5); $c.Response.Close() } }

$clock = [Diagnostics.Stopwatch]::StartNew()
$said = Start-BedeEngine $install 'auto'
Check ('the engine starts (' + [int]$clock.Elapsed.TotalSeconds + ' s)') ($said -eq 'ready') $said
if ($said -ne 'ready') { Get-Content (Join-Path $BedeEngineHome 'engine.log'); exit 1 }
$version = Docker @('info', '--format', '{{.ServerVersion}}|{{.Architecture}}')
Check 'it is Docker Engine for this processor' ("$($version.Output)" -match '^29\.10\.1\|x86_64') $version.Output

# Everything in compose files and arguments arrives as written.
$odd = 'a b $HOME "q" \. it''s'
Set-Content (Join-Path $install 'compose.yaml') -Encoding ASCII -Value @'
services:
  web:
    image: caddy:2-alpine
    command: ["caddy", "respond", "--listen", ":80", "bede"]
    ports: ["${BEDE_LAN_BIND_IP:-0.0.0.0}:443:80"]
    extra_hosts: ["host.docker.internal:host-gateway"]
    restart: unless-stopped
    volumes: ["kept:/kept", "./:/shared"]
volumes: {kept: {}}
'@
$env:COMPOSE_PROJECT_NAME = 'bede-check'
$up = Docker @('compose', 'up', '-d')
Check 'Bede''s compose files run from a folder with a space and an apostrophe' ($up.Code -eq 0) $up.Output
$names = Docker @('ps', '--format', '{{.Names}}')
Check 'the project name reaches the engine' ("$($names.Output)" -match 'bede-check-web') $names.Output

# The control window's own way of running a program.
$control = Get-Content (Join-Path $root 'packaging\windows\BedeControl.ps1') -Raw -Encoding UTF8
foreach ($name in 'ConvertTo-BedeArgument', 'Invoke-Hidden') {
    $ast = [Management.Automation.Language.Parser]::ParseInput($control, [ref]$null, [ref]$null)
    $function = $ast.Find({ param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $name }, $true)
    . ([scriptblock]::Create($function.Extent.Text))
}
Add-Type -AssemblyName System.Windows.Forms
function Write-BedeLog([string]$Text) { Write-Host $Text }
$env:BEDE_SNAPSHOT_CODE = 'one time code'
$echo = Invoke-Hidden -Program 'wsl.exe' -Arguments (Get-EngineArguments $install @('compose', 'exec', '-T', '-e', 'BEDE_SNAPSHOT_CODE',
    'web', 'sh', '-c', 'cat; printf "%s|%s" "$1" "$BEDE_SNAPSHOT_CODE"', 'x', $odd)) -InputText 'typed'
$env:BEDE_SNAPSHOT_CODE = $null
Check 'arguments, a secret and typed text arrive exactly' (($echo.Output -join '/') -ceq ('typed/' + $odd + '|one time code')) $echo.Output
$file = Docker @('compose', 'exec', '-T', 'web', 'sh', '-c', 'echo made > /shared/made.txt')
Check 'a file written by Bede is in the Windows folder' ((Get-Content (Join-Path $install 'made.txt')) -eq 'made') $file.Output
$out = Join-Path $install 'copied.txt'
Docker @('compose', 'cp', 'web:/shared/made.txt', $out) | Out-Null
Check 'a copy to a Windows path works' (Test-Path -LiteralPath $out)
# The web server's certificates: a folder and a file only their owner may open.
Docker @('compose', 'exec', '-T', 'web', 'sh', '-c', 'umask 077; mkdir -p /kept/pki/authority; echo sample > /kept/pki/authority/root.key') | Out-Null
Docker @('compose', 'cp', 'web:/kept/pki', (Join-Path $install 'copied-pki')) | Out-Null
$sealed = Docker @('compose', 'run', '--rm', '--no-deps', '-T', '--cap-drop', 'ALL', '--user', '0:0', '-v', ($install + ':/work'), '--entrypoint', 'tar', 'web', '-cf', '/work/sealed.tar', '-C', '/work', 'copied-pki')
Check 'a backup can read the certificates it copied out' ($sealed.Code -eq 0) $sealed.Output

Check 'this computer opens Bede' (Wait-For { (Get-Page '127.0.0.1') -eq 'bede' })
$lan = Get-HomeAddress
Check ('a home address was found (' + $lan + ')') ([bool]$lan)
Check 'a home device''s address opens Bede' (Wait-For { (Get-Page $lan) -eq 'bede' })
Check 'the firewall lets in home devices only' ((Get-NetFirewallRule -DisplayName $BedeFirewallRule | Get-NetFirewallAddressFilter).RemoteAddress -eq 'LocalSubnet')
$ask = { "$((Docker @('compose', 'exec', '-T', 'web', 'wget', '-qO-', '-T', '5', 'http://host.docker.internal:11434/')).Output)" -match 'model' }
Check 'Bede reaches the model on this computer' (Wait-For $ask)

# What the engine cannot do.
$drives = Invoke-Wsl @('-d', $BedeEngineName, '--exec', 'sh', '-c', 'ls -d /mnt/?; command -v cmd.exe; ls /bede')
Check 'the engine sees one Windows folder and runs no Windows program' ((@($drives.Output | Where-Object { $_ -notmatch 'No such file' }) -join '|') -ceq 'A Family''s Bede') $drives.Output
$open = Invoke-Wsl @('-d', $BedeEngineName, '--exec', 'sh', '-c', 'netstat -ltn | grep -E '':(22|2375|2376) '' || echo none')
Check 'the engine listens for no commands on any network' ("$($open.Output)" -match 'none') $open.Output

# The keeper survives with nothing else running, and a restart keeps records.
Docker @('compose', 'exec', '-T', 'web', 'sh', '-c', 'echo record > /kept/r') | Out-Null
Start-Sleep 45
Check 'Bede is still up after 45 quiet seconds' ((Get-Page '127.0.0.1') -eq 'bede')
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $app 'BedeEngine.ps1') -EngineAction Stop
Start-Sleep 5
Check 'stopping it stops Bede' (-not (Get-Page '127.0.0.1') -and -not (Get-Page $lan))
Check 'it starts again' ((Start-BedeEngine $install 'auto') -eq 'ready')
$kept = $null
Wait-For { $script:kept = (Docker @('compose', 'exec', '-T', 'web', 'cat', '/kept/r')).Output; "$script:kept" -match 'record' } | Out-Null
Check 'and the records are still there' ("$script:kept" -match 'record') $script:kept
Check 'Bede comes back by itself' (Wait-For { (Get-Page '127.0.0.1') -eq 'bede' })
Check 'home devices come back too' (Wait-For { (Get-Page $lan) -eq 'bede' })
Check 'and so does the model' (Wait-For $ask)

# Bede's real compose file, networks, gate, database and web server, with
# stand-ins for the images Bede builds (engine_layout/stand-ins.yaml).
Docker @('compose', 'stop') | Out-Null
$install = Join-Path $BedeEngineShared 'Layout'
New-Item -ItemType Directory -Force -Path (Join-Path $install 'page') | Out-Null
$parts = Join-Path $root 'packaging\tests\engine_layout'
Copy-Item (Join-Path $root 'docker-compose.yml'), (Join-Path $root 'Caddyfile'), (Join-Path $parts 'stand-ins.yaml'), (Join-Path $parts 'checks.py') -Destination $install
Copy-Item (Join-Path $parts 'sample.env') (Join-Path $install '.env')
Copy-Item (Join-Path $root 'homeschool-api\core') -Destination $install -Recurse
# Git writes Windows line endings here; the installers carry the originals.
foreach ($name in '.env', 'Caddyfile', 'docker-compose.yml', 'stand-ins.yaml') {
    $at = Join-Path $install $name
    [IO.File]::WriteAllText($at, [IO.File]::ReadAllText($at).Replace("`r`n", "`n"))
}
[IO.File]::WriteAllText((Join-Path $install 'page\index.html'), 'bede answers')
New-Item -ItemType File -Path (Join-Path $install '.bede-engine') | Out-Null
$env:COMPOSE_PROJECT_NAME = 'bede-layout'
function Real([string[]]$Arguments) { return Docker (@('compose', '-f', 'docker-compose.yml', '-f', 'stand-ins.yaml') + $Arguments) }
function Test-Secure([string]$Address) { return "$(& curl.exe -sk --max-time 5 ('https://' + $Address + '/'))" -eq 'bede answers' }
Copy-Item (Join-Path $root 'test-images\layout-images.tar') $install
$loaded = Docker @('load', '--quiet', '--input', (Join-Path $install 'layout-images.tar'))
Check 'the stand-in images load' ($loaded.Code -eq 0) $loaded.Output
$up = Real @('up', '-d')
Check 'Bede''s real services start' ($up.Code -eq 0) $up.Output
Check 'its real web server answers this computer over HTTPS' (Wait-For { Test-Secure '127.0.0.1' })
Check 'and a home device''s address' (Wait-For { Test-Secure $lan })
function Check-Walls([string]$When) {
    $walls = Real @('exec', '-T', 'api', 'python', '/checks.py')
    $walls.Output | ForEach-Object { Write-Host ('      ' + $_) }
    Check ('Bede''s network walls hold on this engine' + $When) ($walls.Code -eq 0)
}
Check-Walls ''
$made = Real @('exec', '-T', 'db', 'psql', '-U', 'sage', '-d', 'bede', '-qc', 'create table kept (v text); insert into kept select 1')
Check 'the database takes a record' ($made.Code -eq 0) $made.Output
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $app 'BedeEngine.ps1') -EngineAction Stop
Start-Sleep 5
Check 'the engine starts again under the real services' ((Start-BedeEngine $install 'auto') -eq 'ready')
Check 'they come back by themselves' (Wait-For { Test-Secure '127.0.0.1' } 120)
Check 'home devices too' (Wait-For { Test-Secure $lan })
Check 'the model too' (Wait-For { (Real @('exec', '-T', 'api', 'python', '/checks.py')).Code -eq 0 })
Check-Walls ' after a restart'
$row = Real @('exec', '-T', 'db', 'psql', '-U', 'sage', '-d', 'bede', '-tAc', 'select v from kept')
Check 'and the database still has its record' ("$($row.Output)".Trim() -eq '1') $row.Output

Get-Content (Join-Path $BedeEngineHome 'engine.log'), (Join-Path $BedeEngineHome 'tunnel.log') -ErrorAction SilentlyContinue
Write-Host ([string]$script:bad + ' failed')
exit [int]($script:bad -gt 0)
