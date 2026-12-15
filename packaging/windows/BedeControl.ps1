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
    [ValidateSet('Menu', 'Setup', 'Install', 'SignInHelp', 'Backup', 'Restore')]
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
        backUp       = 'Back up Bede'
        restore      = 'Restore Bede'
        remoteData   = 'This Bede keeps its data with an online provider. Use that provider''s backups.'
        codeNew      = 'Write this RESTORE CODE on paper and keep it away from this computer. Without it nobody can use your backups. It is not shown again.'
        codeCheck    = 'To check that you wrote it down, type the last group of 4 characters.'
        codeBad      = 'That does not match. The code was not saved; try again.'
        chooseFolder = 'Choose where to keep backups (a USB drive is best).'
        saving       = 'Saving the backup. Do not turn off the computer...'
        saved        = 'Backup saved. Unplug the drive and keep it somewhere else.'
        pickFile     = 'Choose the backup to restore.'
        codeAsk      = 'Type your restore code.'
        wrongCode    = 'That code does not open this backup, or the file is damaged. Nothing was changed.'
        replaceAsk   = 'Restoring REPLACES everything Bede has on this computer now with what is in the backup. A backup of what is here now is made first. Continue?'
        otherRelease = 'This backup is from another version of Bede. Continue anyway?'
        noSafety     = 'What is here now could not be saved first. Restore anyway?'
        restoring    = 'Restoring. Do not turn off the computer...'
        restored     = 'Bede has been restored.'
        brokenRestore = 'The restore did not finish. What was there before is saved here; restore it with the same code:'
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
        backUp       = 'Guardar una copia'
        restore      = 'Restaurar Bede'
        remoteData   = 'Este Bede guarda sus datos con un proveedor en línea. Use las copias de seguridad de ese proveedor.'
        codeNew      = 'Escriba este CÓDIGO DE RESTAURACIÓN en papel y guárdelo lejos de esta computadora. Sin él nadie puede usar sus copias. No se vuelve a mostrar.'
        codeCheck    = 'Para comprobar que lo anotó, escriba el último grupo de 4 caracteres del código.'
        codeBad      = 'No coincide. No se guardó el código; inténtelo de nuevo.'
        chooseFolder = 'Elija dónde guardar las copias (una memoria USB es lo mejor).'
        saving       = 'Guardando la copia. No apague la computadora...'
        saved        = 'Copia guardada. Desconecte la memoria y guárdela aparte.'
        pickFile     = 'Elija la copia que desea restaurar.'
        codeAsk      = 'Escriba su código de restauración.'
        wrongCode    = 'Ese código no abre esta copia, o el archivo está dañado. No se cambió nada.'
        replaceAsk   = 'Restaurar REEMPLAZA todo lo que Bede tiene ahora en esta computadora por lo que hay en la copia. Antes se guarda una copia de lo actual. ¿Continuar?'
        otherRelease = 'Esta copia es de otra versión de Bede. ¿Continuar de todos modos?'
        noSafety     = 'No se pudo guardar primero lo actual. ¿Restaurar de todos modos?'
        restoring    = 'Restaurando. No apague la computadora...'
        restored     = 'Bede quedó restaurado.'
        brokenRestore = 'La restauración no terminó. Lo que había antes está guardado aquí; restáurelo con el mismo código:'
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
$form.ClientSize = New-Object System.Drawing.Size(420, 382)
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
$backupButton = New-BedeButton $T.backUp 218
$restoreButton = New-BedeButton $T.restore 264
$closeButton = New-BedeButton $T.close 326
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

# ── Full snapshot and restore (the Mac/Linux twin is scripts/snapshot/snapshot.sh) ──
function Invoke-Step($Install, [string[]]$Arguments) {
    if ((Invoke-BedeCompose $Install $Arguments).Code -ne 0) { throw ('A step did not work: ' + ($Arguments[0..1] -join ' ')) }
}

function Start-Database($Install) {
    $up = @('up', '-d')
    if ($Install.Kind -eq 'release') { $up += @('--no-build', '--pull', 'never') }
    Invoke-Step $Install ($up + 'db')
    $deadline = (Get-Date).AddMinutes(2)
    while ((Invoke-BedeCompose $Install @('exec', '-T', 'db', 'pg_isready', '-U', 'sage', '-d', 'postgres')).Code -ne 0) {
        if ((Get-Date) -gt $deadline) { throw 'The database did not start.' }
        Start-Sleep -Seconds 2
    }
}

function Invoke-SnapshotTool($Install, [string]$Work, [string[]]$Arguments) {
    # Encryption runs inside the Bede API image, seeing only the work folder.
    $tool = Join-Path $PSScriptRoot 'bede_snapshot.py'
    if (-not (Test-Path -LiteralPath $tool)) { $tool = Join-Path $Install.Folder 'scripts\snapshot\bede_snapshot.py' }
    Copy-Item -LiteralPath $tool -Destination (Join-Path $Work 'bede_snapshot.py') -Force
    return Invoke-BedeCompose $Install (@('run', '--rm', '--no-deps', '-T', '-e', 'BEDE_SNAPSHOT_CODE',
        '-v', ($Work + ':/work'), '--entrypoint', 'python', 'api', '/work/bede_snapshot.py') + $Arguments)
}

function Save-Snapshot($Install, [string]$Work, [string]$Destination, [string]$PublicKey) {
    $in = Join-Path $Work 'in'
    if (Test-Path -LiteralPath $in) { Remove-Item -LiteralPath $in -Recurse -Force }
    New-Item -ItemType Directory -Force -Path (Join-Path $in 'caddy') | Out-Null
    Start-Database $Install
    Invoke-Step $Install @('exec', '-T', 'db', 'pg_dump', '-U', 'sage', '-d', 'bede', '-f', '/tmp/bede-snapshot.sql')
    Invoke-Step $Install @('cp', 'db:/tmp/bede-snapshot.sql', (Join-Path $in 'db.sql'))
    Invoke-Step $Install @('exec', '-T', 'db', 'rm', '-f', '/tmp/bede-snapshot.sql')
    Copy-Item -LiteralPath (Join-Path $Install.Folder '.env') -Destination (Join-Path $in 'env')
    $release = Join-Path $Install.Folder 'RELEASE'
    if (Test-Path -LiteralPath $release) { Copy-Item -LiteralPath $release -Destination (Join-Path $in 'release') }
    # The local certificate authority, so tablets keep trusting this Bede.
    Invoke-BedeCompose $Install @('cp', 'caddy:/data/.', (Join-Path $in 'caddy')) | Out-Null
    $sealed = Invoke-SnapshotTool $Install $Work @('seal', '/work/in', '/work/out.bedesnapshot', $PublicKey)
    if ($sealed.Code -ne 0) { throw 'The backup could not be sealed.' }
    $made = Join-Path $Work 'out.bedesnapshot'
    Copy-Item -LiteralPath $made -Destination $Destination
    if ((Get-FileHash -LiteralPath $made).Hash -ne (Get-FileHash -LiteralPath $Destination).Hash) {
        Remove-Item -LiteralPath $Destination -ErrorAction SilentlyContinue
        throw 'The backup drive did not keep the file correctly.'
    }
    Remove-Item -LiteralPath $in -Recurse -Force
    Remove-Item -LiteralPath $made -Force
}

function New-SnapshotName([string]$Prefix) { return $Prefix + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.bedesnapshot' }

function Test-LocalData($Install) {
    $profiles = @(Get-Content -LiteralPath (Join-Path $Install.Folder '.env') | Where-Object { $_ -match '^COMPOSE_PROFILES=.*local-db' })
    return $profiles.Count -gt 0
}

function Read-Answer([string]$Question) {
    Add-Type -AssemblyName Microsoft.VisualBasic
    return [Microsoft.VisualBasic.Interaction]::InputBox($Question, $T.title)
}

function Invoke-Snapshot {
    param($Install, [switch]$Restore)
    if (-not (Test-Path -LiteralPath (Join-Path $Install.Folder '.env'))) { Set-Status $T.notInstalled; return }
    if (-not (Test-LocalData $Install)) { Set-Status $T.remoteData; return }
    if (-not (Start-Engine)) { return }
    $work = Join-Path $Install.Folder 'snapshot-work'
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $work | Out-Null
    try {
        if ($Restore) { Restore-Snapshot $Install $work } else { Backup-Snapshot $Install $work }
    } finally {
        $env:BEDE_SNAPSHOT_CODE = $null
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Backup-Snapshot($Install, [string]$Work) {
    $keyFile = Join-Path $Install.Folder 'snapshot-key.pub'
    if (-not (Test-Path -LiteralPath $keyFile)) {
        $made = Invoke-SnapshotTool $Install $Work @('newkey')
        $lines = @($made.Output | Where-Object { $_.Trim() })
        if ($made.Code -ne 0 -or $lines.Count -lt 2 -or $lines[-1] -cnotmatch '^[0-9a-f]{64}$') { throw 'No restore code could be made.' }
        $code = $lines[-2].Trim()
        [System.Windows.Forms.MessageBox]::Show($T.codeNew + "`r`n`r`n" + $code, $T.title) | Out-Null
        if ((Read-Answer $T.codeCheck).Trim().ToUpperInvariant() -cne $code.Split('-')[-1]) { Set-Status $T.codeBad; return }
        Set-Content -LiteralPath $keyFile -Value $lines[-1] -Encoding Ascii
    }
    $folderFile = Join-Path $Install.Folder 'snapshot-folder'
    $target = ''
    if (Test-Path -LiteralPath $folderFile) { $target = (Get-Content -LiteralPath $folderFile -Raw).Trim() }
    if (-not $target -or -not (Test-Path -LiteralPath $target)) {
        $dialog = New-Object System.Windows.Forms.FolderBrowserDialog
        $dialog.Description = $T.chooseFolder
        if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { Set-Status $T.nothingDone; return }
        $target = $dialog.SelectedPath
        Set-Content -LiteralPath $folderFile -Value $target -Encoding UTF8
    }
    $file = Join-Path $target (New-SnapshotName 'bede-')
    Set-Status $T.saving
    Save-Snapshot $Install $Work $file (Get-Content -LiteralPath $keyFile -Raw).Trim()
    Set-Status ($T.saved + "`r`n" + $file)
}

function Restore-Snapshot($Install, [string]$Work) {
    $dialog = New-Object System.Windows.Forms.OpenFileDialog
    $dialog.Title = $T.pickFile
    $dialog.Filter = 'Bede (*.bedesnapshot)|*.bedesnapshot'
    if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { Set-Status $T.nothingDone; return }
    $code = Read-Answer $T.codeAsk
    if (-not $code) { Set-Status $T.nothingDone; return }
    Copy-Item -LiteralPath $dialog.FileName -Destination (Join-Path $Work 'chosen.bedesnapshot')
    # Nothing on this computer changes until the whole file has opened.
    $env:BEDE_SNAPSHOT_CODE = $code
    $opened = Invoke-SnapshotTool $Install $Work @('open', '/work/chosen.bedesnapshot', '/work/restore')
    if ($opened.Code -ne 0) { Set-Status $T.wrongCode; return }
    $public = @((Invoke-SnapshotTool $Install $Work @('public')).Output | Where-Object { $_ -cmatch '^[0-9a-f]{64}$' })[-1]
    $env:BEDE_SNAPSHOT_CODE = $null
    $new = Join-Path $Work 'restore'
    $newEnv = Join-Path $new 'env'
    $database = Join-Path $new 'db.sql'
    if (-not $public -or -not (Test-Path -LiteralPath $newEnv) -or -not (Test-Path -LiteralPath $database)) { Set-Status $T.wrongCode; return }
    $password = @(Get-Content -LiteralPath $newEnv | Where-Object { $_ -cmatch '^POSTGRES_PASSWORD=[A-Za-z0-9._~-]+$' })[-1]
    if (-not $password) { throw 'The backup has no usable database password.' }
    $password = $password.Substring('POSTGRES_PASSWORD='.Length)
    $release = Join-Path $Install.Folder 'RELEASE'
    $newRelease = Join-Path $new 'release'
    if ((Test-Path -LiteralPath $release) -and (Test-Path -LiteralPath $newRelease) -and
        (Get-FileHash -LiteralPath $release).Hash -ne (Get-FileHash -LiteralPath $newRelease).Hash -and
        -not (Ask-YesNo $T.otherRelease)) { Set-Status $T.nothingDone; return }
    if (-not (Ask-YesNo $T.replaceAsk)) { Set-Status $T.nothingDone; return }
    Set-Status $T.restoring

    $safety = Join-Path $Install.Folder (New-SnapshotName 'before-restore-')
    try { Save-Snapshot $Install $Work $safety $public }
    catch {
        Write-BedeLog ($_ | Out-String)
        $safety = ''
        if (-not (Ask-YesNo $T.noSafety)) { Set-Status $T.nothingDone; return }
    }
    try {
        $role = Join-Path $Work 'role.sql'
        Set-Content -LiteralPath $role -Value ("ALTER ROLE sage PASSWORD '" + $password + "';") -Encoding Ascii
        Copy-Item -LiteralPath $newEnv -Destination (Join-Path $Install.Folder '.env') -Force
        # The restored settings decide the private-network files to use.
        $Install = Get-BedeInstall -Folder $Install.Folder
        Invoke-Step $Install @('down', '--remove-orphans')
        Start-Database $Install
        Invoke-Step $Install @('cp', $role, 'db:/tmp/role.sql')
        $psql = @('exec', '-T', 'db', 'psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-U', 'sage')
        Invoke-Step $Install ($psql + @('-d', 'postgres', '-f', '/tmp/role.sql'))
        Invoke-Step $Install @('exec', '-T', 'db', 'rm', '-f', '/tmp/role.sql')
        # The migrator creates the database users the backup's permissions name.
        Invoke-Step $Install @('run', '--rm', '-T', 'migrate')
        Invoke-Step $Install ($psql + @('-d', 'postgres', '-c', 'DROP DATABASE bede WITH (FORCE)'))
        Invoke-Step $Install ($psql + @('-d', 'postgres', '-c', 'CREATE DATABASE bede OWNER sage'))
        Invoke-Step $Install @('cp', $database, 'db:/tmp/bede-snapshot.sql')
        Invoke-Step $Install ($psql + @('--single-transaction', '-d', 'bede', '-f', '/tmp/bede-snapshot.sql'))
        Invoke-Step $Install @('exec', '-T', 'db', 'rm', '-f', '/tmp/bede-snapshot.sql')
        Invoke-Step $Install @('run', '--rm', '-T', 'migrate')
        $up = @('up', '-d')
        if ($Install.Kind -eq 'release') { $up += @('--no-build', '--pull', 'never') }
        $caddy = Join-Path $new 'caddy'
        if ((Test-Path -LiteralPath $caddy) -and @(Get-ChildItem -LiteralPath $caddy).Count -gt 0) {
            Invoke-Step $Install ($up + @('--no-deps', 'caddy'))
            Invoke-Step $Install @('cp', ($caddy + '\.'), 'caddy:/data')
            Invoke-Step $Install @('restart', 'caddy')
        }
        Invoke-Step $Install $up
        Set-Content -LiteralPath (Join-Path $Install.Folder 'snapshot-key.pub') -Value $public -Encoding Ascii
        Set-Status $T.restored
    } catch {
        Write-BedeLog ($_ | Out-String)
        $kept = $safety
        if (-not $kept) { $kept = $LogPath }
        Set-Status ($T.brokenRestore + "`r`n" + $kept)
        $script:Failed = $true
    }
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
    $backupButton.Enabled = $false
    $restoreButton.Enabled = $false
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
            'Backup' { if (-not $install) { Set-Status $T.notInstalled } else { Invoke-Snapshot -Install $install } }
            'Restore' { if (-not $install) { Set-Status $T.notInstalled } else { Invoke-Snapshot -Install $install -Restore } }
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
        $backupButton.Enabled = $true
        $restoreButton.Enabled = $true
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
$backupButton.Add_Click({ Invoke-BedeAction 'Backup' })
$restoreButton.Add_Click({ Invoke-BedeAction 'Restore' })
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
