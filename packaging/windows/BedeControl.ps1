#Requires -Version 5.1
<#
.SYNOPSIS
  Bede's window on Windows: set up, open, and "Help me sign in".

  A family never types or reads a command. Every container step runs hidden
  behind one window with plain English or Spanish wording; what went wrong is
  written to %LOCALAPPDATA%\Bede\logs\bede-window.log for a helper.

  Used by both installers: BedeSetup (a source checkout in
  %LOCALAPPDATA%\Bede\app) and BedeRelease (the sealed operator payload).

  This file has non-English text and MUST stay saved as UTF-8 with a byte
  order mark, or Windows PowerShell 5.1 garbles the accents.
#>

[CmdletBinding()]
param(
    [ValidateSet('Menu', 'Setup', 'Install', 'SignInHelp')]
    [string]$Action = 'Menu',
    [string]$BedeFolder,
    [switch]$FirstTime,
    [switch]$SelfTest,
    [ValidateSet('', 'en', 'es')]
    [string]$Language = ''
)

$ErrorActionPreference = 'Stop'

# Everything in this region is pure (no window, no container engine) so the
# tests can run it on its own.
#region bede-logic
$BedeText = @{
    en = @{
        title        = 'Bede'
        welcome      = 'What would you like to do?'
        setUp        = 'Set up Bede'
        openBede     = 'Open Bede'
        signInHelp   = 'Help me sign in'
        close        = 'Close'
        areYouAdult  = 'This lets the grown-up in charge of Bede choose a new PIN and sign-in.' + "`r`n`r`n" + 'Is that you?'
        nothingDone  = 'Nothing was changed.'
        noEngine     = 'Bede needs the free program Docker Desktop, which is not installed.' + "`r`n`r`n" + 'Open its download page now?'
        startEngine  = 'Starting the program Bede runs on. This can take a few minutes...'
        engineStuck  = 'Docker Desktop did not finish starting. Open it from the Start menu, wait until it says it is running, then try again.'
        preparing    = 'Getting this computer ready. The first time can take a while...'
        restart      = 'Restart your computer to finish, then open "Bede Setup" again.'
        browser      = 'Answer the questions in your web browser. This window continues when you finish.'
        declined     = 'Setup was not completed. Consent was not given or setup was cancelled. Nothing was started.'
        starting     = 'Starting Bede. The first time can take several minutes...'
        notStarted   = 'Bede did not start. Restart your computer and try again.'
        ready        = 'Bede is ready.'
        opening      = 'Opening the sign-in page in your browser. It works once, for 30 minutes.'
        alreadySet   = 'Sign-in is already set up.'
        notInstalled = 'Bede is not set up on this computer yet.'
        failed       = 'Something went wrong. A helper can read the details here:'
        installWhere = 'Is this Bede for your family at home?' + "`r`n`r`n" + 'Choose No only for an approved school campus.'
        campusAsk    = 'Type your approved campus ID.'
        badCampus    = 'That campus ID is not valid.'
        busy         = 'Please wait until Bede finishes.'
    }
    es = @{
        title        = 'Bede'
        welcome      = '¿Qué desea hacer?'
        setUp        = 'Configurar Bede'
        openBede     = 'Abrir Bede'
        signInHelp   = 'Ayúdeme a entrar'
        close        = 'Cerrar'
        areYouAdult  = 'Esto permite a la persona adulta a cargo de Bede elegir un PIN y un acceso nuevos.' + "`r`n`r`n" + '¿Es usted?'
        nothingDone  = 'No se cambió nada.'
        noEngine     = 'Bede necesita el programa gratuito Docker Desktop, que no está instalado.' + "`r`n`r`n" + '¿Abrir ahora su página de descarga?'
        startEngine  = 'Iniciando el programa en el que funciona Bede. Puede tardar unos minutos...'
        engineStuck  = 'Docker Desktop no terminó de iniciar. Ábralo desde el menú Inicio, espere a que diga que está funcionando e inténtelo de nuevo.'
        preparing    = 'Preparando esta computadora. La primera vez puede tardar...'
        restart      = 'Reinicie la computadora para terminar y vuelva a abrir "Bede Setup".'
        browser      = 'Conteste las preguntas en su navegador. Esta ventana continúa cuando termine.'
        declined     = 'La configuración no se completó. No se dio el consentimiento o se canceló. No se inició nada.'
        starting     = 'Iniciando Bede. La primera vez puede tardar varios minutos...'
        notStarted   = 'Bede no inició. Reinicie la computadora e inténtelo de nuevo.'
        ready        = 'Bede está listo.'
        opening      = 'Abriendo la página de acceso en su navegador. Funciona una sola vez, durante 30 minutos.'
        alreadySet   = 'El acceso ya está configurado.'
        notInstalled = 'Bede todavía no está configurado en esta computadora.'
        failed       = 'Algo salió mal. Quien le ayude puede ver los detalles aquí:'
        installWhere = '¿Este Bede es para su familia en casa?' + "`r`n`r`n" + 'Elija No solo para un plantel escolar aprobado.'
        campusAsk    = 'Escriba el ID de su plantel aprobado.'
        badCampus    = 'Ese ID de plantel no es válido.'
        busy         = 'Espere a que Bede termine.'
    }
}

function Get-BedeLanguage {
    param([string]$Culture)
    if ($Culture -like 'es*') { return 'es' }
    return 'en'
}

function Get-BedeInstall {
    # Which Bede this is: a source checkout or a sealed release, and how to
    # address its containers. $null when the folder holds neither.
    param([Parameter(Mandatory)][string]$Folder)
    if (Test-Path -LiteralPath (Join-Path $Folder 'docker-compose.yml') -PathType Leaf) {
        return @{ Folder = $Folder; Kind = 'source'; Compose = @('compose'); Project = '' }
    }
    if (-not (Test-Path -LiteralPath (Join-Path $Folder 'compose.yaml') -PathType Leaf)) { return $null }
    $compose = @('compose', '--env-file', '.env', '-f', 'compose.yaml')
    $envPath = Join-Path $Folder '.env'
    if ((Test-Path -LiteralPath $envPath) -and
        (@(Get-Content -LiteralPath $envPath) -ccontains 'BEDE_LAN_ENABLED=true')) {
        $compose += @('-f', 'compose.lan.yaml')
    }
    $project = 'bede_homeschool_local'
    if ($Folder -match '[\\/]Campus[\\/]([^\\/]+)[\\/]bede-operator$') {
        $project = 'bede_campus_' + $Matches[1].Replace('-', '_')
    }
    return @{ Folder = $Folder; Kind = 'release'; Compose = $compose; Project = $project }
}

function Find-BedeInstall {
    # A set-up installation wins over one that only has its files.
    param([string]$Folder, [string]$ScriptRoot, [string]$LocalAppData)
    $candidates = @()
    if ($Folder) {
        $candidates += $Folder
    } else {
        if ($ScriptRoot) {
            $candidates += (Join-Path $ScriptRoot 'app')
            $candidates += [System.IO.Path]::GetFullPath((Join-Path $ScriptRoot '../..'))
        }
        if ($LocalAppData) {
            $bede = Join-Path $LocalAppData 'Bede'
            $candidates += (Join-Path $bede 'app')
            $candidates += (Join-Path $bede 'Homeschool/local/bede-operator')
            $campus = Join-Path $bede 'Campus'
            if (Test-Path -LiteralPath $campus) {
                $candidates += @(Get-ChildItem -LiteralPath $campus -Directory |
                    ForEach-Object { Join-Path $_.FullName 'bede-operator' })
            }
        }
    }
    $found = @($candidates | ForEach-Object { Get-BedeInstall -Folder $_ } | Where-Object { $_ })
    foreach ($install in $found) {
        if (Test-Path -LiteralPath (Join-Path $install.Folder '.env')) { return $install }
    }
    if ($found.Count -gt 0) { return $found[0] }
    return $null
}

function Get-EnrolLink {
    param([string[]]$Output)
    $links = @($Output | ForEach-Object {
        if ($_ -match '(https?://\S+/adult-enroll#\S+)') { $Matches[1] }
    })
    if ($links.Count -eq 0) { return $null }
    return $links[-1]
}

function ConvertTo-BedeArgument {
    # Windows command-line quoting: a profile folder often has a space in it.
    param([string]$Value)
    if ($Value -ne '' -and $Value -notmatch '[\s"]') { return $Value }
    $escaped = $Value -replace '(\\*)"', '$1$1\"'
    $escaped = $escaped -replace '(\\+)$', '$1$1'
    return '"' + $escaped + '"'
}
#endregion bede-logic

if (-not $Language) { $Language = Get-BedeLanguage -Culture (Get-UICulture).Name }
$T = $BedeText[$Language]

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$LogDir = Join-Path $env:LOCALAPPDATA 'Bede\logs'
$LogPath = Join-Path $LogDir 'bede-window.log'
$WizardName = 'bede-setup-wizard-run'
$script:Busy = $false
$script:Failed = $false

function Write-BedeLog([string]$Message) {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    Add-Content -LiteralPath $LogPath -Value ((Get-Date -Format s) + ' ' + $Message)
}

function Ask-YesNo([string]$Question) {
    $answer = [System.Windows.Forms.MessageBox]::Show($Question, $T.title, 'YesNo', 'Question', 'Button2')
    return $answer -eq [System.Windows.Forms.DialogResult]::Yes
}

# ── The window ───────────────────────────────────────────────────────────────
$form = New-Object System.Windows.Forms.Form
$form.Text = $T.title
$form.AutoScaleMode = 'Dpi'
$form.ClientSize = New-Object System.Drawing.Size(420, 300)
$form.StartPosition = 'CenterScreen'
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false
$form.Font = New-Object System.Drawing.Font('Segoe UI', 11)
$icon = Join-Path $PSScriptRoot 'bede.ico'
if (Test-Path -LiteralPath $icon) { $form.Icon = New-Object System.Drawing.Icon($icon) }

$status = New-Object System.Windows.Forms.Label
$status.SetBounds(20, 16, 380, 80)
$status.Text = $T.welcome

$progress = New-Object System.Windows.Forms.ProgressBar
$progress.SetBounds(20, 100, 380, 12)
$progress.Style = 'Marquee'
$progress.Visible = $false

function New-BedeButton([string]$Text, [int]$Top) {
    $button = New-Object System.Windows.Forms.Button
    $button.Text = $Text
    $button.SetBounds(20, $Top, 380, 38)
    $form.Controls.Add($button)
    return $button
}

$form.Controls.Add($status)
$form.Controls.Add($progress)
$primaryButton = New-BedeButton $T.openBede 126
$helpButton = New-BedeButton $T.signInHelp 172
$closeButton = New-BedeButton $T.close 244
$form.AcceptButton = $primaryButton
$form.CancelButton = $closeButton

function Set-Status([string]$Text) {
    $status.Text = $Text
    [System.Windows.Forms.Application]::DoEvents()
}

function Invoke-Hidden {
    # Runs a program with no console, keeping the window responsive. Only the
    # error stream is logged: the output can carry a one-time sign-in link.
    param([string]$Program, [string[]]$Arguments, [string]$Folder, [string]$Project, [scriptblock]$WhileRunning)
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $Program
    $info.Arguments = (@($Arguments | ForEach-Object { ConvertTo-BedeArgument $_ }) -join ' ')
    if ($Folder) { $info.WorkingDirectory = $Folder }
    if ($Project) { $info.EnvironmentVariables['COMPOSE_PROJECT_NAME'] = $Project }
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $process = [System.Diagnostics.Process]::Start($info)
    $out = $process.StandardOutput.ReadToEndAsync()
    $err = $process.StandardError.ReadToEndAsync()
    while (-not $process.HasExited) {
        [System.Windows.Forms.Application]::DoEvents()
        if ($WhileRunning) { & $WhileRunning }
        Start-Sleep -Milliseconds 150
    }
    $process.WaitForExit()
    if ($process.ExitCode -ne 0) {
        Write-BedeLog ($Program + ' ' + $Arguments[0] + ' exited ' + $process.ExitCode + "`r`n" + $err.Result)
    }
    return @{ Code = $process.ExitCode; Output = @($out.Result -split "`r?`n") }
}

function Invoke-BedeCompose($Install, [string[]]$Arguments) {
    return Invoke-Hidden -Program 'docker' -Arguments ($Install.Compose + $Arguments) -Folder $Install.Folder -Project $Install.Project
}

function Test-Engine {
    return (Invoke-Hidden -Program 'docker' -Arguments @('info')).Code -eq 0
}

function Start-Engine {
    if (-not (Get-Command docker.exe -ErrorAction SilentlyContinue)) {
        if (Ask-YesNo $T.noEngine) { Start-Process 'https://www.docker.com/products/docker-desktop/' }
        return $false
    }
    if (Test-Engine) { return $true }
    Set-Status $T.startEngine
    $desktop = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    if (Test-Path -LiteralPath $desktop) { Start-Process -FilePath $desktop }
    $deadline = (Get-Date).AddMinutes(5)
    while ((Get-Date) -lt $deadline) {
        if (Test-Engine) { return $true }
        Start-Sleep -Seconds 2
        [System.Windows.Forms.Application]::DoEvents()
    }
    Set-Status $T.engineStuck
    return $false
}

function Wait-BedeHealthy {
    $deadline = (Get-Date).AddMinutes(3)
    while ((Get-Date) -lt $deadline) {
        $probe = Invoke-Hidden -Program 'curl.exe' -Arguments @('-skf', '--max-time', '5', 'https://localhost/api/health')
        if ($probe.Code -eq 0) { return $true }
        Start-Sleep -Seconds 2
        [System.Windows.Forms.Application]::DoEvents()
    }
    return $false
}

function Start-Bede($Install) {
    if (-not (Start-Engine)) { return $false }
    Set-Status $T.starting
    $up = @('up', '-d')
    if ($Install.Kind -eq 'release') { $up += @('--no-build', '--pull', 'never') }
    if ((Invoke-BedeCompose $Install $up).Code -ne 0 -or -not (Wait-BedeHealthy)) {
        Set-Status $T.notStarted
        return $false
    }
    Set-Status $T.ready
    return $true
}

function Open-SignInHelp {
    param($Install, [switch]$FirstTime)
    if (-not $FirstTime -and -not (Ask-YesNo $T.areYouAdult)) { Set-Status $T.nothingDone; return }
    if (-not (Start-Engine)) { return }
    $command = @('exec', '-T', 'api', 'python', '-m', 'scripts.adult_enrol_link')
    if ($FirstTime) { $command += '--if-needed' }
    $result = Invoke-BedeCompose $Install $command
    if ($result.Code -ne 0) {
        # Bede was not running: start it rather than asking the person to.
        if (-not (Start-Bede $Install)) { return }
        $result = Invoke-BedeCompose $Install $command
        if ($result.Code -ne 0) { Set-Status $T.notStarted; return }
    }
    $link = Get-EnrolLink -Output $result.Output
    if (-not $link) { Set-Status $T.alreadySet; return }
    Set-Status $T.opening
    Start-Process $link
}

function Invoke-ChildScript([string]$Script, [string[]]$Arguments) {
    $all = @('-NoLogo', '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', $Script) + $Arguments
    return Invoke-Hidden -Program 'powershell.exe' -Arguments $all -Folder $PSScriptRoot
}

function Invoke-SourceSetup {
    # Source checkout: prepare the computer, ask the questions in the browser,
    # start Bede, then open the first sign-in page.
    $prepare = Join-Path $PSScriptRoot 'Setup-Bede.ps1'
    if (-not $BedeFolder -and (Test-Path -LiteralPath $prepare)) {
        Set-Status $T.preparing
        $prepared = Invoke-ChildScript $prepare @()
        if ($prepared.Code -eq 3010) { Set-Status $T.restart; return }
        if ($prepared.Code -ne 0) { throw 'Preparing this computer failed.' }
        # Anything installed a moment ago is not yet on this process's PATH.
        $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
    }
    $install = Find-BedeInstall -Folder $BedeFolder -ScriptRoot $PSScriptRoot -LocalAppData $env:LOCALAPPDATA
    if (-not $install -or $install.Kind -ne 'source') { Set-Status $T.notInstalled; return }
    if (-not (Start-Engine)) { return }
    Set-Status $T.preparing
    $build = Invoke-Hidden -Program 'docker' -Folder $install.Folder -Arguments @(
        'build', '-q', '-t', 'bede-setup-wizard', '-f', 'scripts/setup_wizard/Dockerfile', '.')
    if ($build.Code -ne 0) { throw 'The setup pages could not be prepared.' }

    $address = ''
    $network = Get-NetIPConfiguration -ErrorAction SilentlyContinue |
        Where-Object { $_.IPv4DefaultGateway } | Select-Object -First 1
    if ($network) { $address = @($network.IPv4Address)[0].IPAddress }

    Set-Status $T.browser
    Invoke-Hidden -Program 'docker' -Arguments @('rm', '-f', $WizardName) | Out-Null
    $script:opened = $false
    $openWhenReady = {
        if (-not $script:opened) {
            & curl.exe -sf --max-time 1 -o NUL 'http://127.0.0.1:8765/' 2>$null
            if ($LASTEXITCODE -eq 0) {
                $script:opened = $true
                Start-Process 'http://localhost:8765'
            }
        }
    }
    try {
        $wizard = Invoke-Hidden -Program 'docker' -Folder $install.Folder -WhileRunning $openWhenReady -Arguments @(
            'run', '--rm', '--name', $WizardName, '-p', '127.0.0.1:8765:8765',
            '-e', ('HOST_LAN_IP=' + $address), '-v', ($install.Folder + ':/repo'), 'bede-setup-wizard')
    } finally {
        Remove-Item -LiteralPath (Join-Path $install.Folder 'local-ai.json') -ErrorAction SilentlyContinue
    }
    # A declined notice must never fall through to an earlier configuration.
    if ($wizard.Code -ne 0) { Set-Status $T.declined; return }
    if (-not (Test-Path -LiteralPath (Join-Path $install.Folder '.env'))) { Set-Status $T.declined; return }

    Set-Status $T.starting
    # Sign-in secrets are kept as one-way hashes, using the API image.
    Invoke-BedeCompose $install @('run', '--rm', '--no-deps', '--build', '-T', '-v', ($install.Folder + ':/host'),
        'api', 'python', 'core/env_secret.py', '/host/.env') | Out-Null
    if ((Invoke-BedeCompose $install @('up', '-d', '--build')).Code -ne 0 -or -not (Wait-BedeHealthy)) {
        Set-Status $T.notStarted
        return
    }
    Set-Status $T.ready
    Open-SignInHelp -Install $install -FirstTime
}

function Invoke-ReleaseInstall {
    $context = @('-Context', 'homeschool')
    if (-not (Ask-YesNo $T.installWhere)) {
        Add-Type -AssemblyName Microsoft.VisualBasic
        $campus = [Microsoft.VisualBasic.Interaction]::InputBox($T.campusAsk, $T.title)
        if ($campus -cnotmatch '^[a-z0-9][a-z0-9_-]{2,63}$') { Set-Status $T.badCampus; return }
        $context = @('-Context', 'campus', '-CampusId', $campus)
    }
    if (-not (Start-Engine)) { return }
    Set-Status ($T.preparing + ' ' + $T.browser)
    $result = Invoke-ChildScript (Join-Path $PSScriptRoot 'Install-Bede.ps1') $context
    if ($result.Code -ne 0) { throw 'The installation did not finish.' }
    Set-Status $T.ready
}

function Invoke-BedeAction([string]$Name) {
    $script:Busy = $true
    $primaryButton.Enabled = $false
    $helpButton.Enabled = $false
    $progress.Visible = $true
    try {
        $install = Find-BedeInstall -Folder $BedeFolder -ScriptRoot $PSScriptRoot -LocalAppData $env:LOCALAPPDATA
        switch ($Name) {
            'Setup'   { Invoke-SourceSetup }
            'Install' { Invoke-ReleaseInstall }
            'Open' {
                if (-not $install) { Set-Status $T.notInstalled }
                elseif (Start-Bede $install) { Start-Process 'https://localhost' }
            }
            'SignInHelp' {
                if (-not $install) { Set-Status $T.notInstalled }
                else { Open-SignInHelp -Install $install -FirstTime:$FirstTime }
            }
        }
    } catch {
        $script:Failed = $true
        Write-BedeLog ($_ | Out-String)
        Set-Status ($T.failed + "`r`n" + $LogPath)
    } finally {
        $script:Busy = $false
        $primaryButton.Enabled = $true
        $helpButton.Enabled = $true
        $progress.Visible = $false
        Update-Buttons
    }
}

function Update-Buttons {
    $install = Find-BedeInstall -Folder $BedeFolder -ScriptRoot $PSScriptRoot -LocalAppData $env:LOCALAPPDATA
    $setUp = $install -and (Test-Path -LiteralPath (Join-Path $install.Folder '.env'))
    if ($setUp) {
        $script:primary = 'Open'
        $primaryButton.Text = $T.openBede
    } else {
        $script:primary = 'Setup'
        if (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'Install-Bede.ps1')) { $script:primary = 'Install' }
        $primaryButton.Text = $T.setUp
    }
}

$primaryButton.Add_Click({ Invoke-BedeAction $script:primary })
$helpButton.Add_Click({ Invoke-BedeAction 'SignInHelp' })
$closeButton.Add_Click({ $form.Close() })
$form.Add_FormClosing({
    if ($script:Busy) {
        $_.Cancel = $true
        # The browser questions can be abandoned; nothing else is interrupted.
        if ($status.Text -eq $T.browser) { Invoke-Hidden -Program 'docker' -Arguments @('rm', '-f', $WizardName) | Out-Null }
        else { [System.Windows.Forms.MessageBox]::Show($T.busy, $T.title) | Out-Null }
    }
})

if ($SelfTest) {
    foreach ($key in $BedeText.en.Keys) {
        if (-not $BedeText.es[$key]) { throw ('Missing Spanish wording: ' + $key) }
    }
    $form.Dispose()
    Write-Output 'BedeControl self-test passed'
    exit 0
}

Update-Buttons
if ($Action -ne 'Menu') {
    $form.Add_Shown({ Invoke-BedeAction $Action })
}
[void]$form.ShowDialog()
if ($script:Failed) { exit 1 }
