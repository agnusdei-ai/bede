#Requires -Version 5.1
# Source-free Bede Windows Standard operator launcher, installed by BedeRelease.iss.
# Not a trusted distribution or a declaration of Pilot GO.
param(
    [ValidateSet('homeschool','campus')][string]$Context = 'homeschool',
    [string]$CampusId = ''
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$packageRoot = $PSScriptRoot
Set-Location -LiteralPath $packageRoot

# One line BedeControl.ps1 reads: a name, never a detail. It holds the wording
# for each name in English and Spanish (result_<name>).
function Write-BedeResult([string]$result) { [Console]::Out.WriteLine('BEDE_RESULT|' + $result) }
function Stop-Install([string]$result, [string]$message) {
    Write-BedeResult $result
    throw ("Bede installation incomplete: " + $message)
}
function Invoke-BedeDocker([string]$result, [string[]]$arguments) {
    Invoke-EngineDocker @arguments
    if ($LASTEXITCODE -ne 0) { Stop-Install $result ("Docker command failed: " + $arguments[0]) }
}
function Invoke-BedeProbe([string]$program, [string[]]$arguments) {
    if ($program -eq 'docker') { $program = 'wsl.exe'; $arguments = Get-EngineArguments (Get-Location).ProviderPath $arguments }
    # For a command that may fail and be tried again; read $LASTEXITCODE after.
    # Under 'Stop', Windows PowerShell 5.1 turns any line a program writes to a
    # redirected error stream into a terminating error.
    $ErrorActionPreference = 'Continue'
    & $program @arguments 2>$null
}
function Read-BedeValue([string]$path) {
    $value = (Get-Content -LiteralPath $path -Raw).Trim()
    if (-not $value) { Stop-Install 'package' ("Missing metadata: " + $path) }
    return $value
}

# Validate immutable source identity and the complete digest-pinned payload
# BEFORE invoking any engine command or opening the browser.
foreach ($file in @('RELEASE','ARCH','IMAGE_DIGESTS','WIZARD_IMAGE','compose.yaml',
                   'compose.lan.yaml','Caddyfile','RELEASE_PROVENANCE.json','.env.example','BedeEngine.ps1')) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
        Stop-Install 'package' ("Missing sealed operator file: " + $file)
    }
}
$sourceSha = Read-BedeValue 'RELEASE'
if ($sourceSha -cnotmatch '^[a-f0-9]{40}$') { Stop-Install 'package' 'Invalid source SHA' }
if ((Read-BedeValue 'ARCH') -cne 'amd64') { Stop-Install 'package' 'Windows x64 requires an amd64 runtime' }
$wizard = Read-BedeValue 'WIZARD_IMAGE'
if ($wizard -cne ('ghcr.io/agnusdei-ai/bede-wizard:sha-' + $sourceSha + '-amd64')) {
    Stop-Install 'package' 'Wrong wizard image or unpinned source'
}
$provenance = Get-Content -LiteralPath 'RELEASE_PROVENANCE.json' -Raw | ConvertFrom-Json
if ($provenance.source_sha -cne $sourceSha -or $provenance.architecture -cne 'amd64' -or
    $provenance.pilot_go -cne 'HOLD') { Stop-Install 'package' 'Invalid package provenance' }

$entries = @(Get-Content -LiteralPath 'IMAGE_DIGESTS' | Where-Object { $_.Trim() -ne '' })
$components = @('api','ui','trust','voice','wizard')
$allowedThirdParty = @('postgres:16-alpine','caddy:2-alpine')
if ($entries.Count -ne ($components.Count + $allowedThirdParty.Count)) {
    Stop-Install 'package' 'Wrong number of pinned application/runtime images'
}
$seen = @{}
foreach ($line in $entries) {
    if ($line -cmatch '^(\S+) (sha256:[0-9a-f]{64})$') {
        $image = $Matches[1]
    } else {
        Stop-Install 'package' 'Invalid image digest manifest'
    }
    if ($seen.ContainsKey($image)) { Stop-Install 'package' 'Duplicate image manifest entry' }
    if (-not ($image -cin $allowedThirdParty) -and
        $image -cnotmatch ('^ghcr\.io/agnusdei-ai/bede-(api|ui|trust|voice|wizard):sha-' + $sourceSha + '-amd64$')) {
        Stop-Install 'package' 'Unexpected image or wrong release SHA'
    }
    $seen[$image] = $true
}
foreach ($component in $components) {
    $name = 'ghcr.io/agnusdei-ai/bede-' + $component + ':sha-' + $sourceSha + '-amd64'
    if (-not $seen.ContainsKey($name)) { Stop-Install 'package' ("Missing pinned component: " + $component) }
}
foreach ($name in $allowedThirdParty) {
    if (-not $seen.ContainsKey($name)) { Stop-Install 'package' ("Missing pinned runtime: " + $name) }
}

# Separate protected installation data and database volumes per context.
# BedeControl.ps1 asks which in a dialog and passes the answer in.
$env:BEDE_INSTALL_CONTEXT = 'homeschool'
$env:BEDE_CAMPUS_ID = ''
$env:COMPOSE_PROJECT_NAME = 'bede_homeschool_local'
if ($Context -eq 'campus') {
    $campus = $CampusId
    if ($campus -cnotmatch '^[a-z0-9][a-z0-9_-]{2,63}$') { Stop-Install 'bad_campus' 'Invalid campus ID' }
    $env:BEDE_INSTALL_CONTEXT = 'campus'
    $env:BEDE_CAMPUS_ID = $campus
    $env:COMPOSE_PROJECT_NAME = 'bede_campus_' + $campus.Replace('-','_')
    $runtimeDir = Join-Path (Join-Path (Join-Path $env:LOCALAPPDATA 'Bede\Campus') $campus) 'bede-operator'
} else {
    $runtimeDir = Join-Path $env:LOCALAPPDATA 'Bede\Homeschool\local\bede-operator'
}
# The engine, which BedeControl.ps1 has started.
. (Join-Path $packageRoot 'BedeEngine.ps1')
if (Test-OlderBede $runtimeDir) { Stop-Install 'older_bede' 'This Bede was set up by an older version, and its records are not in Bede''s own engine' }
# A stopped engine can print nothing at all, so join before trimming.
$dockerArch = (@(Invoke-EngineDocker info --format '{{.Architecture}}') -join '').Trim().ToLowerInvariant()
if ($LASTEXITCODE -ne 0) { Stop-Install 'engine' 'Bede''s engine is not running' }
if ($dockerArch -eq 'x86_64') { $dockerArch = 'amd64' }
if ($dockerArch -cne 'amd64') { Stop-Install 'engine_type' 'Container engine architecture does not match Windows package' }
Invoke-BedeDocker 'engine' @('compose','version')

New-Item -ItemType Directory -Force -Path $runtimeDir | Out-Null
$priorShaPath = Join-Path $runtimeDir 'RELEASE'
$priorConfig = Join-Path $runtimeDir '.env'
if (Test-Path -LiteralPath $priorShaPath -PathType Leaf) {
    $priorSha = (Get-Content -LiteralPath $priorShaPath -Raw).Trim()
    # A setup that was never finished has nothing to keep, as on Mac and Linux.
    $wasSetUp = @('.env', 'bede-root-ca.crt', 'snapshot-status' | Where-Object { Test-Path -LiteralPath (Join-Path $runtimeDir $_) }).Count -gt 0
    if ($priorSha -cne $sourceSha -and $wasSetUp) {
        Stop-Install 'other_version' 'An existing installation uses another SHA. A separately authorized, non-destructive upgrade is required.'
    }
} elseif (Test-Path -LiteralPath $priorConfig -PathType Leaf) {
    Stop-Install 'unknown_settings' 'Unidentified existing configuration: refusing to overwrite or adopt learner data'
}
foreach ($file in @('RELEASE','ARCH','IMAGE_DIGESTS','WIZARD_IMAGE','RELEASE_PROVENANCE.json',
                    'compose.yaml','compose.lan.yaml','Caddyfile','.env.example')) {
    Copy-Item -LiteralPath (Join-Path $packageRoot $file) -Destination (Join-Path $runtimeDir $file) -Force
}
Set-Location -LiteralPath $runtimeDir

# A restore that was cut off before it opened Bede (Get-RestoreNotes in
# BedeControl.ps1): what is there now is half of two things, and work done in it
# would be set aside.
if (Test-Path -LiteralPath 'snapshot-interrupted') {
    $begun = @(Get-ChildItem -LiteralPath $runtimeDir -Force -File |
        Where-Object { $_.Length -gt 0 -and $_.Name -cmatch '^\.env\.before-[0-9]{14}$' } | Sort-Object Name)
    $opened = if (Test-Path -LiteralPath 'snapshot-opened') { "$(Get-Content -LiteralPath 'snapshot-opened' -TotalCount 1)".Trim() } else { '' }
    if ($begun.Count -gt 0 -and $begun[-1].Name -cne ('.env.before-' + $opened)) {
        Stop-Install 'unfinished_restore' 'A restore did not finish, so Bede was not started. Do not delete anything. Choose Restore from a backup in the Bede window.'
    }
}

# Bede's engine pulls only digest-pinned images and tags them to the exact source SHA.
# No Git, floating image tags, build-from-source or unsigned installer downloads.
foreach ($line in $entries) {
    $parts = $line -split ' ', 2
    $image = $parts[0]
    $reference = $image + '@' + $parts[1]
    Invoke-BedeDocker 'download' @('pull',$reference)
    Invoke-BedeDocker 'download' @('tag',$reference,$image)
}
# An empty .env is a setup that was abandoned while saving (as in start.sh).
if (-not (Test-Path -LiteralPath '.env' -PathType Leaf) -or (Get-Item -LiteralPath '.env').Length -eq 0) {
    # Records without their settings file: the wizard would make new secrets
    # that cannot open them (the same check as start.sh).
    $volumes = @(Invoke-EngineDocker volume ls -q)
    if ($LASTEXITCODE -ne 0) { Stop-Install 'records_unknown' 'Bede could not tell whether this computer already has Bede records. Nothing was changed. Restart this computer, then try again.' }
    if ($volumes -ccontains ($env:COMPOSE_PROJECT_NAME + '_pgdata')) {
        Stop-Install 'lost_settings' 'The settings file is missing, but this computer still has Bede records. Your records were not changed. Do not delete anything. Keep your backups and your Recovery Kit, and write to bede@agnusdei.ai for help.'
    }
    # BedeControl.ps1 opens the page once it answers, and stops this container
    # by its name when the person closes the window instead of finishing.
    Write-Host 'Opening the Bede browser wizard: http://127.0.0.1:8765/'
    $mount = 'type=bind,src=' + (Get-Location).Path + ',dst=/repo'
    Invoke-EngineDocker run --rm --name bede-setup-wizard-run --network bridge -p 127.0.0.1:8765:8765 `
        --env BEDE_INSTALL_CONTEXT --env BEDE_CAMPUS_ID --mount $mount $wizard
    # 130: canceled in the browser. 137: the window was closed.
    if ($LASTEXITCODE -eq 130 -or $LASTEXITCODE -eq 137) { Stop-Install 'canceled' 'Setup was canceled. Nothing was started.' }
    if ($LASTEXITCODE -ne 0) { Stop-Install 'wizard' ('Setup wizard exited ' + $LASTEXITCODE) }
}
if (-not (Test-Path -LiteralPath '.env' -PathType Leaf) -or
    (Get-Item -LiteralPath '.env').Length -eq 0) { Stop-Install 'wizard' 'Wizard did not save approved setup' }

$compose = @('-f','compose.yaml')
$envLines = @(Get-Content -LiteralPath '.env')
if ($envLines -ccontains 'BEDE_LAN_ENABLED=true') {
    $lanLine = @($envLines | Where-Object { $_ -cmatch '^BEDE_LAN_BIND_IP=' })
    $ip = if ($lanLine.Count -eq 1) { $lanLine[0].Substring(17) } else { '' }
    $octets = $ip -split '\.'
    if ($octets.Count -ne 4 -or @($octets | Where-Object { $_ -cnotmatch '^\d{1,3}$' }).Count -gt 0) {
        Stop-Install 'lan_address' 'Invalid LAN address'
    }
    $o = @($octets | ForEach-Object { [int]$_ })
    if (@($o | Where-Object { $_ -gt 255 }).Count -gt 0) { Stop-Install 'lan_address' 'Invalid LAN octet' }
    $private = ($o[0] -eq 10) -or ($o[0] -eq 192 -and $o[1] -eq 168) -or
        ($o[0] -eq 172 -and $o[1] -ge 16 -and $o[1] -le 31)
    if (-not $private) { Stop-Install 'lan_address' 'Refusing public or wildcard LAN bind' }
    $compose += @('-f','compose.lan.yaml')
    Set-HomeDevices $ip
}
Invoke-BedeDocker 'start' (@('compose','--env-file','.env') + $compose + @('config','--quiet'))
Invoke-BedeDocker 'start' (@('compose','--env-file','.env') + $compose + @('up','-d','--no-build','--pull','never'))

# The first local probe only triggers certificate issuance; it is not health proof.
Invoke-BedeProbe 'curl.exe' @('-k','-s','--max-time','5','https://localhost/api/health') | Out-Null
# Windows' curl also asks whether a certificate was revoked. Bede makes its own,
# so there is no list to ask, and without this option the check can never pass.
# An untrusted, expired, revoked or wrong-name certificate is still refused.
$verified = $false; $curlSaid = 'no certificate yet'
$certPath = Join-Path (Get-Location).Path 'bede-root-ca.crt'
$deadline = (Get-Date).AddMinutes(3)
while ((Get-Date) -lt $deadline) {
    $certificate = Invoke-BedeProbe 'docker' (@('compose','--env-file','.env') + $compose +
        @('exec','-T','caddy','cat','/data/caddy/pki/authorities/local/root.crt'))
    if ($LASTEXITCODE -eq 0 -and $certificate) {
        [System.IO.File]::WriteAllText(
            $certPath, (($certificate -join [Environment]::NewLine) + [Environment]::NewLine),
            [System.Text.Encoding]::ASCII)
        Invoke-BedeProbe 'curl.exe' @('-fsS','--max-time','5','--ssl-revoke-best-effort','--cacert',$certPath,'https://localhost/api/health') | Out-Null
        $curlSaid = $LASTEXITCODE
        if ($curlSaid -eq 0) { $verified = $true; break }
    }
    Start-Sleep -Seconds 2
}
if (-not $verified) { Stop-Install 'health' ('Bede did not become healthy with verified HTTPS (curl: ' + $curlSaid + ')') }
# "Ready" means a lesson could start: the API can reach its AI model
# (GET /api/health's "ready" and "model", services/model_readiness.py), not
# only that the containers answer. The API checks at once and retries every
# few seconds, so wait briefly while it is still making its first check.
$modelState = 'unknown'; $modelReason = ''
$modelDeadline = (Get-Date).AddSeconds(45)
while ((Get-Date) -lt $modelDeadline) {
    $raw = Invoke-BedeProbe 'curl.exe' @('-fs','--max-time','5','--ssl-revoke-best-effort','--cacert',$certPath,'https://localhost/api/health')
    if ($LASTEXITCODE -eq 0 -and $raw) {
        try {
            $health = ($raw -join '') | ConvertFrom-Json
            if ($health.model) {
                # A healthy Bede sends no reason, and StrictMode refuses a missing one.
                $modelState = [string]$health.model.state; $modelReason = ''
                if ($health.model.PSObject.Properties['reason']) { $modelReason = [string]$health.model.reason }
            }
        } catch { $modelState = 'unknown' }
    }
    if ($modelState -ne 'checking' -and $modelState -ne 'unknown') { break }
    Start-Sleep -Seconds 2
}
if ($modelState -eq 'ready' -or $modelState -eq 'not_checked') {
    $result = 'ready'
    Write-Host ('Bede '+$sourceSha.Substring(0,12)+' is ready at https://localhost')
} elseif ($modelState -eq 'fallback' -and ($modelReason -eq 'model_missing' -or $modelReason -eq 'model_not_chosen')) {
    $result = 'backup_model_missing'
    Write-Warning ('Bede '+$sourceSha.Substring(0,12)+' is ready at https://localhost, but the AI model it was set up with is not on this computer''s model server, so lessons are using the backup provider you set up.')
} elseif ($modelState -eq 'fallback') {
    $result = 'backup_model'
    Write-Warning ('Bede '+$sourceSha.Substring(0,12)+' is ready at https://localhost, but the AI model on this computer is not answering, so lessons are using the backup provider you set up. Make sure Ollama is open.')
} elseif ($modelReason -eq 'model_missing' -or $modelReason -eq 'model_not_chosen') {
    $result = 'model_missing'
    Write-Warning ('Bede '+$sourceSha.Substring(0,12)+' is running at https://localhost, but the AI model it was set up with is not on the model server, so lessons will not start until it is.')
} elseif ($modelState -eq 'not_ready') {
    $result = 'model_quiet'
    Write-Warning ('Bede '+$sourceSha.Substring(0,12)+' is running at https://localhost, but it cannot reach its AI model, so lessons will not start yet. Make sure Ollama is open; Bede will keep trying on its own.')
} else {
    $result = 'model_unknown'
    Write-Warning ('Bede '+$sourceSha.Substring(0,12)+' is running at https://localhost, but it could not yet confirm it can reach its AI model.')
}
Write-BedeResult $result
Start-Process 'https://localhost'
# Offers the first sign-in page when nobody has set sign-in up yet.
$control = Join-Path $packageRoot 'BedeControl.ps1'
if (Test-Path -LiteralPath $control -PathType Leaf) {
    Start-Process powershell.exe -ArgumentList ('-NoLogo -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass ' +
        '-File "' + $control + '" -Action SignInHelp -FirstTime -BedeFolder "' + $runtimeDir + '"')
}
