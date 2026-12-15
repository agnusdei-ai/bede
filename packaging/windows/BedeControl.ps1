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
        restore      = 'Restore from a backup...'
        remoteData   = 'This Bede keeps its data with an online provider. Use that provider''s backups.'
        codeNew       = 'Write this RESTORE CODE on paper and keep it away from this computer. Without it nobody can use your backups. It is not shown again. It is not the Recovery Kit you use to sign in.'
        codeType      = 'Type the whole restore code from your paper.'
        codeBad       = 'That does not match what was shown. Check your paper.'
        codeNothing   = 'Nothing was saved. Choose Back up again when you have pen and paper.'
        codeCheck     = 'Type your restore code so we know you still have it. Leave it empty if you cannot find it.'
        codeRenew     = 'That is not the code for your backups. Make a new code now? Backups you already have will still open only with the old code.'
        chooseFolder  = 'Choose where to keep backups (a USB drive is best).'
        saving        = 'Saving the backup. Do not turn off the computer...'
        saved         = 'Backup saved to {0}. The copy matches what was made. This is not a restore test. Unplug the drive and keep it somewhere else.'
        backupFailed  = 'The backup did not work. Nothing on this computer was changed, and earlier backups are as they were. Details:'
        otherRun      = 'Another backup or restore is running. Wait for it to finish.'
        pickFile      = 'Choose the backup to restore.'
        codeAsk       = 'Type your Recovery Kit. For an older backup, type the restore code it was made with.'
        wrongCode     = 'That Kit or code does not open this backup, or the file is damaged. Nothing was changed.'
        sumMade       = 'Backup made'
        sumOther      = 'from another version of Bede'
        sumFile       = 'In the backup'
        sumNow        = 'On this computer now'
        sumChildren   = 'children'
        sumRecords    = 'records'
        unknown       = 'not known'
        replaceAsk    = 'Restoring REPLACES what is on this computer with the backup: records, settings, keys, sign-in PIN and certificate. A computer that already has a Recovery Kit keeps it. What is here now is saved first. Continue?'
        noSafety      = 'What is here now could not be read, so it cannot be saved as a backup first. Restore anyway?'
        restoring     = 'Restoring. Do not turn off the computer...'
        restored      = 'Bede has been restored and is answering.'
        counted       = 'Counted again after restoring'
        differ        = 'The numbers differ from the backup. Open Bede and check your records.'
        unchanged     = 'The restore did not work. Nothing was changed. Details:'
        rolledBack    = 'The restore did not work. Bede was put back the way it was before. Details:'
        brokenRestore = 'The restore did not finish and Bede may not start. What was there before is saved here. Choose Restore and pick it:'
        keptAt        = 'What was here before is saved here (it opens with what you just typed)'
        keyKept       = 'Future backups on this computer still use its own code, not the one you just typed.'
        keyNew        = 'Future backups on this computer will use the code you just typed.'
        kitCheck      = 'Type your Recovery Kit so we know you still have it. It is what opens your backups.'
        kitMissing    = 'That does not match. The backup will be made, but only your Recovery Kit opens it. If you lost it, use Help me sign in to Bede to get a new one.'
        kitFirst      = 'You need your Recovery Kit first: it is what opens backups. Use Help me sign in to Bede, and keep the Kit it shows.'
        kitLater      = 'Your Recovery Kit is an older one that cannot open backups, so this one uses your restore code. To have one thing to keep, use Help me sign in to Bede for a new Kit.'
        kitOpens      = 'This backup opens with the Kit marked'
        kitSame       = 'Future backups open with the Recovery Kit you just typed.'
        kitOwn        = 'This computer keeps its own Recovery Kit, and future backups open with it. Kit:'
        stKit         = 'Recovery Kit confirmed'
        stNoKit       = 'Recovery Kit not confirmed yet.'
        interrupted   = 'An earlier restore did not finish. Choose Restore first. What was there before it is saved here:'
        stNever       = 'Never backed up.'
        stLast        = 'Last successful backup'
        stWhere       = 'Saved to'
        connect       = 'Connect {0}, then try again.'
        elsewhere     = 'Choose a different place instead?'
        stNote        = '(copy checked, restore not tested)'
        stAway        = 'The drive with it is not connected now.'
        stFailed      = 'The last try did not work'
        stCode        = 'Restore code confirmed'
        stNoCode      = 'Restore code not confirmed yet.'
        stRestored    = 'Last restore on this computer'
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
        restore      = 'Restaurar desde una copia...'
        remoteData   = 'Este Bede guarda sus datos con un proveedor en línea. Use las copias de seguridad de ese proveedor.'
        codeNew       = 'Escriba este CÓDIGO DE RESTAURACIÓN en papel y guárdelo lejos de esta computadora. Sin él nadie puede usar sus copias. No se vuelve a mostrar. No es el Kit de recuperación que usa para entrar.'
        codeType      = 'Escriba el código de restauración completo desde su papel.'
        codeBad       = 'No coincide con el que se mostró. Revise su papel.'
        codeNothing   = 'No se guardó nada. Elija Guardar una copia cuando tenga papel y lápiz.'
        codeCheck     = 'Escriba su código de restauración para saber que aún lo tiene. Déjelo vacío si no lo encuentra.'
        codeRenew     = 'Ese no es el código de sus copias. ¿Crear un código nuevo ahora? Las copias que ya tiene solo se abrirán con el código anterior.'
        chooseFolder  = 'Elija dónde guardar las copias (una memoria USB es lo mejor).'
        saving        = 'Guardando la copia. No apague la computadora...'
        saved         = 'Copia de seguridad guardada en {0}. La copia coincide con lo creado. Esto no es una prueba de restauración. Desconecte el disco y guárdelo aparte.'
        backupFailed  = 'La copia no se pudo hacer. No se cambió nada en esta computadora y las copias anteriores siguen igual. Detalles:'
        otherRun      = 'Hay otra copia o restauración en curso. Espere a que termine.'
        pickFile      = 'Elija la copia que desea restaurar.'
        codeAsk       = 'Escriba su Kit de recuperación. Para una copia anterior, escriba el código de restauración con el que se hizo.'
        wrongCode     = 'Ese Kit o código no abre esta copia, o el archivo está dañado. No se cambió nada.'
        sumMade       = 'Copia hecha'
        sumOther      = 'de otra versión de Bede'
        sumFile       = 'En la copia'
        sumNow        = 'En esta computadora ahora'
        sumChildren   = 'niños'
        sumRecords    = 'registros'
        unknown       = 'no se sabe'
        replaceAsk    = 'Restaurar REEMPLAZA lo que hay en esta computadora con la copia: registros, ajustes, claves, PIN de entrada y certificado. Si esta computadora ya tiene un Kit de recuperación, lo conserva. Antes se guarda lo actual. ¿Continuar?'
        noSafety      = 'No se pudo leer lo actual, así que no se puede guardar antes. ¿Restaurar de todos modos?'
        restoring     = 'Restaurando. No apague la computadora...'
        restored      = 'Bede quedó restaurado y está respondiendo.'
        counted       = 'Contado otra vez después de restaurar'
        differ        = 'Los números no coinciden con la copia. Abra Bede y revise sus registros.'
        unchanged     = 'La restauración no funcionó. No se cambió nada. Detalles:'
        rolledBack    = 'La restauración no funcionó. Bede volvió a quedar como antes. Detalles:'
        brokenRestore = 'La restauración no terminó y puede que Bede no arranque. Lo que había antes está guardado aquí. Elija Restaurar y selecciónelo:'
        keptAt        = 'Lo que había antes está guardado aquí (se abre con lo que acaba de escribir)'
        keyKept       = 'Las próximas copias de esta computadora siguen usando su propio código, no el que acaba de escribir.'
        keyNew        = 'Las próximas copias de esta computadora usarán el código que acaba de escribir.'
        kitCheck      = 'Escriba su Kit de recuperación para saber que aún lo tiene. Las copias se abren con él.'
        kitMissing    = 'No coincide. La copia se hará, pero solo se abre con su Kit de recuperación. Si lo perdió, elija Ayúdame a entrar en Bede para obtener uno nuevo.'
        kitFirst      = 'Primero necesita su Kit de recuperación, que es lo que abre las copias. Elija Ayúdame a entrar en Bede y guarde el Kit que se muestra.'
        kitLater      = 'Su Kit de recuperación es anterior y no puede abrir copias, así que esta usa su código de restauración. Para tener una sola cosa que guardar, elija Ayúdame a entrar en Bede y obtenga un Kit nuevo.'
        kitOpens      = 'Esta copia se abre con el Kit marcado'
        kitSame       = 'Las próximas copias se abren con el Kit de recuperación que acaba de escribir.'
        kitOwn        = 'Esta computadora conserva su propio Kit de recuperación, y las próximas copias se abren con él. Kit:'
        stKit         = 'Kit de recuperación confirmado'
        stNoKit       = 'Kit de recuperación aún sin confirmar.'
        interrupted   = 'Una restauración anterior no terminó. Elija Restaurar primero. Lo que había antes está guardado aquí:'
        stNever       = 'Nunca se ha guardado una copia.'
        stLast        = 'Última copia correcta'
        stWhere       = 'Guardada en'
        connect       = 'Conecte {0} y vuelva a intentarlo.'
        elsewhere     = '¿Prefiere elegir otro lugar?'
        stNote        = '(archivo comprobado, restauración no probada)'
        stAway        = 'Su memoria no está conectada ahora.'
        stFailed      = 'El último intento no funcionó'
        stCode        = 'Código de restauración confirmado'
        stNoCode      = 'Código de restauración aún sin confirmar.'
        stRestored    = 'Última restauración en esta computadora'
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
$form.ClientSize = New-Object System.Drawing.Size(420, 480)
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
$backupLabel = New-Object System.Windows.Forms.Label
$backupLabel.SetBounds(20, 370, 380, 100)
$form.Controls.Add($backupLabel)
$form.AcceptButton = $primaryButton
$form.CancelButton = $closeButton

function Set-Status([string]$Text) {
    $status.Text = $Text
    [System.Windows.Forms.Application]::DoEvents()
}

function Invoke-Hidden {
    # Runs a program with no console, keeping the window responsive. Only the
    # error stream is logged: the output can carry a one-time sign-in link.
    param([string]$Program, [string[]]$Arguments, [string]$Folder, [string]$Project, [scriptblock]$WhileRunning, [string]$InputText)
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $Program
    $info.Arguments = (@($Arguments | ForEach-Object { ConvertTo-BedeArgument $_ }) -join ' ')
    if ($Folder) { $info.WorkingDirectory = $Folder }
    if ($Project) { $info.EnvironmentVariables['COMPOSE_PROJECT_NAME'] = $Project }
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    if ($InputText) { $info.RedirectStandardInput = $true }
    $process = [System.Diagnostics.Process]::Start($info)
    if ($InputText) { $process.StandardInput.WriteLine($InputText); $process.StandardInput.Close() }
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

function Get-SnapshotState($Install, [string]$Key) {
    $file = Join-Path $Install.Folder 'snapshot-status'
    if (-not (Test-Path -LiteralPath $file)) { return '' }
    $line = @(Get-Content -LiteralPath $file -Encoding UTF8 | Where-Object { $_.StartsWith($Key + '=') })
    if ($line.Count -eq 0) { return '' }
    return $line[-1].Substring($Key.Length + 1)
}

function Set-SnapshotState($Install, [string]$Key, [string]$Value) {
    # An empty value forgets the key.
    $file = Join-Path $Install.Folder 'snapshot-status'
    $lines = @()
    if (Test-Path -LiteralPath $file) { $lines = @(Get-Content -LiteralPath $file -Encoding UTF8 | Where-Object { -not $_.StartsWith($Key + '=') }) }
    if ($Value) { $lines += ($Key + '=' + $Value) }
    Set-Content -LiteralPath $file -Value $lines -Encoding UTF8
}

function Get-BackupStatus($Install) {
    # Reads files only, and never calls a file check a tested restore.
    if (-not $Install -or -not (Test-Path -LiteralPath (Join-Path $Install.Folder '.env'))) { return '' }
    $lines = @()
    $marker = Join-Path $Install.Folder 'snapshot-interrupted'
    if (Test-Path -LiteralPath $marker) { $lines += $T.interrupted; $lines += (Get-Content -LiteralPath $marker -TotalCount 1) }
    $last = Get-SnapshotState $Install 'last_ok'
    if (-not $last) { $lines += $T.stNever }
    else {
        $lines += ($T.stLast + ': ' + $last + ' ' + $T.stNote)
        $file = Get-SnapshotState $Install 'last_file'
        if ($file) { $lines += ($T.stWhere + ': ' + (Get-PlaceName (Split-Path -Parent $file))) }
        if (-not $file -or -not (Test-Path -LiteralPath $file)) { $lines += $T.stAway }
    }
    $failed = Get-SnapshotState $Install 'last_failed'
    if ($failed) { $lines += ($T.stFailed + ': ' + $failed) }
    $confirmed = Get-SnapshotState $Install 'code_confirmed'
    $label = $T.stCode; $missing = $T.stNoCode
    $kitId = Get-SnapshotState $Install 'kit_id'
    if ($kitId) { $label = $T.stKit + ' (' + $kitId + ')'; $missing = $T.stNoKit }
    if ($confirmed) { $lines += ($label + ': ' + $confirmed.Split(' ')[-1]) } else { $lines += $missing }
    $restored = Get-SnapshotState $Install 'restored'
    if ($restored) { $lines += ($T.stRestored + ': ' + $restored) }
    return $lines -join "`r`n"
}

function Get-PlaceName([string]$Folder) {
    $leaf = Split-Path -Leaf $Folder
    if ($leaf) { return $leaf }
    return $Folder
}
function Get-Now { return (Get-Date -Format 'yyyy-MM-dd HH:mm') }
function Set-CodeConfirmed($Install) {
    Set-SnapshotState $Install 'code_confirmed' ('{0} {1}' -f [DateTimeOffset]::UtcNow.ToUnixTimeSeconds(), (Get-Date -Format 'yyyy-MM-dd'))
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

function Wait-BedeAnswer($Install) {
    # Ready means Bede answers with its database and its key.
    $probe = "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=5)"
    $deadline = (Get-Date).AddMinutes(3)
    while ((Invoke-BedeCompose $Install @('exec', '-T', 'api', 'python', '-c', $probe)).Code -ne 0) {
        if ((Get-Date) -gt $deadline) { throw 'Bede did not answer.' }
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

function Get-CodePublicKey($Install, [string]$Work, [string]$Code) {
    $env:BEDE_SNAPSHOT_CODE = $Code
    try { $result = Invoke-SnapshotTool $Install $Work @('public') }
    finally { $env:BEDE_SNAPSHOT_CODE = $null }
    $keys = @($result.Output | Where-Object { $_ -cmatch '^[0-9a-f]{64}$' })
    if ($result.Code -ne 0 -or $keys.Count -eq 0) { return '' }
    return $keys[-1]
}

function Invoke-KitState($Install, [string]$Command, [string]$InputText) {
    # The Recovery Kit's record lives in Bede's database.
    $arguments = $Install.Compose + @('run', '--rm', '--no-deps', '-T', '--entrypoint', 'python', 'api', '-m', 'scripts.kit_state', $Command)
    $result = Invoke-Hidden -Program 'docker' -Arguments $arguments -Folder $Install.Folder -Project $Install.Project -InputText $InputText
    if ($result.Code -ne 0) { throw 'The Recovery Kit record could not be read or kept.' }
    return "$(@($result.Output | Where-Object { $_.Trim() }) | Select-Object -Last 1)".Trim()
}

function Get-KitPublic([string]$Said) {
    # "<public key> <Kit ID>" for a Kit that can seal backups.
    if ($Said -cmatch '^([0-9a-f]{64}) ([0-9A-F]{6})$') { return @{ Public = $Matches[1]; Id = $Matches[2] } }
    return $null
}

function Test-Passwordless($Install) {
    return @(Get-Content -LiteralPath (Join-Path $Install.Folder '.env') | Where-Object { $_ -ceq 'BEDE_PASSWORDLESS_SETUP=true' }).Count -gt 0
}

function Confirm-RecoveryKit($Install, [string]$Work, [string]$KeyFile) {
    # Every 90 days, or when the Kit is new to this computer.
    $confirmed = (Get-SnapshotState $Install 'code_confirmed').Split(' ')[0]
    if ($confirmed -and ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - [long]$confirmed) -le 90 * 86400) { return }
    $typed = Read-Answer $T.kitCheck
    if ($typed -and (Get-CodePublicKey $Install $Work $typed) -ceq (Get-Content -LiteralPath $KeyFile -Raw).Trim()) {
        Set-CodeConfirmed $Install
    } else {
        Set-SnapshotState $Install 'code_confirmed' ''
        [System.Windows.Forms.MessageBox]::Show($T.kitMissing, $T.title) | Out-Null
    }
}

function Get-Summary($Install, [string]$Work, [string]$Folder) {
    $result = Invoke-SnapshotTool $Install $Work @('summary', ('/work/' + $Folder))
    if ($result.Code -ne 0) { throw 'The records could not be counted.' }
    $values = @{ made = ''; release = ''; children = ''; records = '' }
    foreach ($line in $result.Output) { if ($line -match '^([a-z]+)=(.*)$') { $values[$Matches[1]] = $Matches[2] } }
    return $values
}

function Format-Counts($Summary) { return ('{0} {1}, {2} {3}' -f $Summary.children, $T.sumChildren, $Summary.records, $T.sumRecords) }

function Save-Gathered($Install, [string]$Folder) {
    # A readable copy of what is here now. Reads only.
    if (Test-Path -LiteralPath $Folder) { Remove-Item -LiteralPath $Folder -Recurse -Force }
    New-Item -ItemType Directory -Force -Path (Join-Path $Folder 'caddy') | Out-Null
    Start-Database $Install
    try {
        Invoke-Step $Install @('exec', '-T', 'db', 'pg_dump', '-U', 'sage', '-d', 'bede', '-f', '/tmp/bede-snapshot.sql')
        Invoke-Step $Install @('cp', 'db:/tmp/bede-snapshot.sql', (Join-Path $Folder 'db.sql'))
    } finally {
        Invoke-BedeCompose $Install @('exec', '-T', 'db', 'rm', '-f', '/tmp/bede-snapshot.sql') | Out-Null
    }
    Copy-Item -LiteralPath (Join-Path $Install.Folder '.env') -Destination (Join-Path $Folder 'env')
    $release = Join-Path $Install.Folder 'RELEASE'
    if (Test-Path -LiteralPath $release) { Copy-Item -LiteralPath $release -Destination (Join-Path $Folder 'release') }
    Set-Content -LiteralPath (Join-Path $Folder 'made') -Value (Get-Now) -Encoding Ascii
    # The local certificate authority, so tablets keep trusting this Bede.
    Invoke-BedeCompose $Install @('cp', 'caddy:/data/.', (Join-Path $Folder 'caddy')) | Out-Null
}

function Protect-Snapshot($Install, [string]$Work, [string]$Folder, [string]$Destination, [string]$PublicKey) {
    $sealed = Invoke-SnapshotTool $Install $Work @('seal', ('/work/' + $Folder), '/work/out.bedesnapshot', $PublicKey)
    if ($sealed.Code -ne 0) { throw 'The backup could not be sealed.' }
    $made = Join-Path $Work 'out.bedesnapshot'
    Copy-Item -LiteralPath $made -Destination $Destination
    if ((Get-FileHash -LiteralPath $made).Hash -ne (Get-FileHash -LiteralPath $Destination).Hash) {
        Remove-Item -LiteralPath $Destination -ErrorAction SilentlyContinue
        throw 'The backup drive did not keep the file correctly.'
    }
    Remove-Item -LiteralPath $made -Force
}

function New-SnapshotName([string]$Prefix, [string]$KitId) {
    $name = $Prefix + (Get-Date -Format 'yyyyMMdd-HHmmss')
    if ($KitId) { $name += '-kit-' + $KitId }
    return $name + '.bedesnapshot'
}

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
    # One at a time: two runs would delete each other's work.
    try { $lock = [System.IO.File]::Open((Join-Path $Install.Folder 'snapshot.lock'), 'OpenOrCreate', 'ReadWrite', 'None') }
    catch { Set-Status $T.otherRun; return }
    $work = Join-Path $Install.Folder 'snapshot-work'
    try {
        if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
        New-Item -ItemType Directory -Force -Path $work | Out-Null
        if ($Restore) { Restore-Snapshot $Install $work } else { Backup-Snapshot $Install $work }
    } finally {
        $env:BEDE_SNAPSHOT_CODE = $null
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
        $lock.Dispose()
    }
}

function New-RestoreCode($Install, [string]$Work) {
    # The public half is kept only once the whole code is typed back from paper.
    $made = Invoke-SnapshotTool $Install $Work @('newkey')
    $lines = @($made.Output | Where-Object { $_.Trim() })
    if ($made.Code -ne 0 -or $lines.Count -lt 2 -or $lines[-1] -cnotmatch '^[0-9a-f]{64}$') { throw 'No restore code could be made.' }
    $code = $lines[-2].Trim()
    foreach ($attempt in 1..3) {
        [System.Windows.Forms.MessageBox]::Show($T.codeNew + "`r`n`r`n" + $code, $T.title) | Out-Null
        $typed = Read-Answer $T.codeType
        if (-not $typed) { break }
        if ((Get-CodePublicKey $Install $Work $typed) -ceq $lines[-1]) {
            Set-Content -LiteralPath (Join-Path $Install.Folder 'snapshot-key.pub') -Value $lines[-1] -Encoding Ascii
            Set-CodeConfirmed $Install
            return $true
        }
        [System.Windows.Forms.MessageBox]::Show($T.codeBad, $T.title) | Out-Null
    }
    Set-Status $T.codeNothing
    return $false
}

function Backup-Snapshot($Install, [string]$Work) {
    $marker = Join-Path $Install.Folder 'snapshot-interrupted'
    if (Test-Path -LiteralPath $marker) { Set-Status ($T.interrupted + "`r`n" + (Get-Content -LiteralPath $marker -TotalCount 1)); return }
    try {
        $keyFile = Join-Path $Install.Folder 'snapshot-key.pub'
        Start-Database $Install
        $said = Invoke-KitState $Install 'public'
        $kit = Get-KitPublic $said
        $kitId = ''
        $note = ''
        if ($kit) {
            $kitId = $kit.Id
            if (-not (Test-Path -LiteralPath $keyFile) -or (Get-Content -LiteralPath $keyFile -Raw).Trim() -cne $kit.Public) {
                Set-Content -LiteralPath $keyFile -Value $kit.Public -Encoding Ascii
                Set-SnapshotState $Install 'code_confirmed' ''
            }
            Set-SnapshotState $Install 'kit_id' $kitId
            Confirm-RecoveryKit $Install $Work $keyFile
        } else {
            $passwordless = ($said -ceq 'old') -or (Test-Passwordless $Install)
            Set-SnapshotState $Install 'kit_id' ''
            if (-not (Test-Path -LiteralPath $keyFile)) {
                if ($passwordless) { Set-Status $T.kitFirst; return }
                if (-not (New-RestoreCode $Install $Work)) { return }
            } else {
                $confirmed = (Get-SnapshotState $Install 'code_confirmed').Split(' ')[0]
                if (-not $confirmed -or ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - [long]$confirmed) -gt 90 * 86400) {
                    $typed = Read-Answer $T.codeCheck
                    if ($typed -and (Get-CodePublicKey $Install $Work $typed) -ceq (Get-Content -LiteralPath $keyFile -Raw).Trim()) {
                        Set-CodeConfirmed $Install
                    } elseif (Ask-YesNo $T.codeRenew) {
                        if (-not (New-RestoreCode $Install $Work)) { return }
                    } else {
                        Set-SnapshotState $Install 'code_confirmed' ''
                    }
                }
            }
            if ($passwordless) { $note = "`r`n" + $T.kitLater }
        }
        $folderFile = Join-Path $Install.Folder 'snapshot-folder'
        $target = ''
        if (Test-Path -LiteralPath $folderFile) { $target = (Get-Content -LiteralPath $folderFile -Raw -Encoding UTF8).Trim() }
        if ($target -and -not (Test-Path -LiteralPath $target)) {
            if (-not (Ask-YesNo (($T.connect -f (Get-PlaceName $target)) + "`r`n`r`n" + $T.elsewhere))) { Set-Status ($T.connect -f (Get-PlaceName $target)); return }
            $target = ''
        }
        if (-not $target) {
            $dialog = New-Object System.Windows.Forms.FolderBrowserDialog
            $dialog.Description = $T.chooseFolder
            if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { Set-Status $T.nothingDone; return }
            $target = $dialog.SelectedPath
            Set-Content -LiteralPath $folderFile -Value $target -Encoding UTF8
        }
        $file = Join-Path $target (New-SnapshotName 'bede-' $kitId)
        Set-Status $T.saving
        Save-Gathered $Install (Join-Path $Work 'in')
        Protect-Snapshot $Install $Work 'in' $file (Get-Content -LiteralPath $keyFile -Raw).Trim()
        Set-SnapshotState $Install 'last_ok' (Get-Now)
        Set-SnapshotState $Install 'last_file' $file
        Set-SnapshotState $Install 'last_failed' ''
        Set-Status (($T.saved -f (Get-PlaceName $target)) + "`r`n" + $file + $note)
    } catch {
        Write-BedeLog ($_ | Out-String)
        Set-SnapshotState $Install 'last_failed' (Get-Now)
        Set-Status ($T.backupFailed + "`r`n" + $LogPath)
        $script:Failed = $true
    }
}

function Test-Database($Install, [string]$Name) {
    $result = Invoke-BedeCompose $Install @('exec', '-T', 'db', 'psql', '-X', '-q', '-U', 'sage', '-d', 'postgres', '-tAc',
        "SELECT 1 FROM pg_database WHERE datname='$Name'")
    return @($result.Output | Where-Object { $_.Trim() -eq '1' }).Count -gt 0
}

function Invoke-Sql($Install, [string]$Sql) {
    Invoke-Step $Install @('exec', '-T', 'db', 'psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-U', 'sage', '-d', 'postgres', '-c', $Sql)
}

function Set-DatabasePassword($Install, [string]$Work) {
    # The database owner's password must match the settings file in use.
    $line = @(Get-Content -LiteralPath (Join-Path $Install.Folder '.env') | Where-Object { $_ -cmatch '^POSTGRES_PASSWORD=[A-Za-z0-9._~-]+$' })
    if ($line.Count -eq 0) { return }
    $role = Join-Path $Work 'role.sql'
    Set-Content -LiteralPath $role -Value ("ALTER ROLE sage PASSWORD '" + $line[-1].Substring('POSTGRES_PASSWORD='.Length) + "';") -Encoding Ascii
    Invoke-Step $Install @('cp', $role, 'db:/tmp/role.sql')
    Invoke-Step $Install @('exec', '-T', 'db', 'psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-U', 'sage', '-d', 'postgres', '-f', '/tmp/role.sql')
    Invoke-Step $Install @('exec', '-T', 'db', 'rm', '-f', '/tmp/role.sql')
}

function Start-Restored($Install, [string]$Caddy) {
    $up = @('up', '-d')
    if ($Install.Kind -eq 'release') { $up += @('--no-build', '--pull', 'never') }
    Invoke-Step $Install @('run', '--rm', '-T', 'migrate')
    if ((Test-Path -LiteralPath $Caddy) -and @(Get-ChildItem -LiteralPath $Caddy).Count -gt 0) {
        Invoke-Step $Install ($up + @('--no-deps', 'caddy'))
        Invoke-Step $Install @('cp', ($Caddy + '\.'), 'caddy:/data')
        Invoke-Step $Install @('restart', 'caddy')
    }
    Invoke-Step $Install $up
    Wait-BedeAnswer $Install
}

function Restore-Snapshot($Install, [string]$Work) {
    $dialog = New-Object System.Windows.Forms.OpenFileDialog
    $dialog.Title = $T.pickFile
    $dialog.Filter = 'Bede (*.bedesnapshot)|*.bedesnapshot'
    if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { Set-Status $T.nothingDone; return }
    $ask = $T.codeAsk
    if ((Split-Path -Leaf $dialog.FileName) -cmatch '-kit-([0-9A-F]{6})') { $ask += "`r`n" + $T.kitOpens + ' ' + $Matches[1] + '.' }
    $code = Read-Answer $ask
    if (-not $code) { Set-Status $T.nothingDone; return }
    Copy-Item -LiteralPath $dialog.FileName -Destination (Join-Path $Work 'chosen.bedesnapshot')
    # Nothing on this computer changes until the whole file has opened.
    $env:BEDE_SNAPSHOT_CODE = $code
    $opened = Invoke-SnapshotTool $Install $Work @('open', '/work/chosen.bedesnapshot', '/work/restore')
    $env:BEDE_SNAPSHOT_CODE = $null
    if ($opened.Code -ne 0) { Set-Status $T.wrongCode; return }
    $public = Get-CodePublicKey $Install $Work $code
    $new = Join-Path $Work 'restore'
    # A computer that already has a restore code keeps it: restoring an older
    # backup must never change which code opens the backups made from now on.
    $keyFile = Join-Path $Install.Folder 'snapshot-key.pub'
    $ownKey = ''
    if (Test-Path -LiteralPath $keyFile) { $ownKey = "$(Get-Content -LiteralPath $keyFile -TotalCount 1)".Trim() }
    $newEnv = Join-Path $new 'env'
    $database = Join-Path $new 'db.sql'
    if (-not $public -or -not (Test-Path -LiteralPath $newEnv) -or -not (Test-Path -LiteralPath $database)) { Set-Status $T.wrongCode; return }

    # The summary: what is in the file, and what would be replaced.
    $before = Join-Path $Work 'before'
    $haveBefore = $true
    try { Save-Gathered $Install $before } catch { Write-BedeLog ($_ | Out-String); $haveBefore = $false }
    # This computer's Kit, to be carried into the restored data.
    $ownKit = ''
    if ($haveBefore) { try { $ownKit = Invoke-KitState $Install 'export' } catch { Write-BedeLog ($_ | Out-String) } }
    $inFile = Get-Summary $Install $Work 'restore'
    $nowLine = $T.unknown
    if ($haveBefore) { $nowLine = Format-Counts (Get-Summary $Install $Work 'before') }
    $made = $inFile.made
    $release = Join-Path $Install.Folder 'RELEASE'
    $newRelease = Join-Path $new 'release'
    if ((Test-Path -LiteralPath $release) -and (Test-Path -LiteralPath $newRelease) -and
        (Get-FileHash -LiteralPath $release).Hash -ne (Get-FileHash -LiteralPath $newRelease).Hash) { $made += ' (' + $T.sumOther + ')' }
    $question = @(($T.sumMade + ': ' + $made), ($T.sumFile + ': ' + (Format-Counts $inFile)), ($T.sumNow + ': ' + $nowLine), '', $T.replaceAsk) -join "`r`n"
    if (-not (Ask-YesNo $question)) { Set-Status $T.nothingDone; return }
    Set-Status $T.restoring

    $safety = ''
    if ($haveBefore) {
        $kept = Join-Path $Install.Folder (New-SnapshotName 'before-restore-')
        try { Protect-Snapshot $Install $Work 'before' $kept $public; $safety = $kept } catch { Write-BedeLog ($_ | Out-String) }
    }
    if (-not $safety -and -not (Ask-YesNo $T.noSafety)) { Set-Status $T.nothingDone; return }

    $id = Get-Date -Format 'yyyyMMddHHmmss'
    $incoming = "bede_incoming_$id"
    $previous = "bede_before_$id"
    $envFile = Join-Path $Install.Folder '.env'
    # 1. Load the backup beside the current data. Any failure leaves Bede as it was.
    try {
        Start-Database $Install
        Invoke-BedeCompose $Install @('run', '--rm', '-T', 'migrate') | Out-Null
        Invoke-Sql $Install "CREATE DATABASE $incoming OWNER sage"
        Invoke-Step $Install @('cp', $database, 'db:/tmp/bede-snapshot.sql')
        Invoke-Step $Install @('exec', '-T', 'db', 'psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-U', 'sage', '--single-transaction', '-d', $incoming, '-f', '/tmp/bede-snapshot.sql')
    } catch {
        Write-BedeLog ($_ | Out-String)
        Invoke-BedeCompose $Install @('exec', '-T', 'db', 'psql', '-X', '-q', '-U', 'sage', '-d', 'postgres', '-c', "DROP DATABASE IF EXISTS $incoming") | Out-Null
        Set-Status ($T.unchanged + "`r`n" + $LogPath)
        $script:Failed = $true
        return
    } finally {
        Invoke-BedeCompose $Install @('exec', '-T', 'db', 'rm', '-f', '/tmp/bede-snapshot.sql') | Out-Null
    }

    # 2. Swap it in. The current database is renamed, not deleted, until Bede answers.
    $envBefore = Join-Path $Work 'env.before'
    Copy-Item -LiteralPath $envFile -Destination $envBefore
    $marker = Join-Path $Install.Folder 'snapshot-interrupted'
    $wasBroken = Test-Path -LiteralPath $marker
    if (-not $wasBroken) {
        $note = $safety
        if (-not $note) { $note = $LogPath }
        Set-Content -LiteralPath $marker -Value $note -Encoding UTF8
    }
    try {
        Invoke-Step $Install @('down', '--remove-orphans')
        Copy-Item -LiteralPath $newEnv -Destination $envFile -Force
        # The restored settings decide the private-network files to use.
        $Install = Get-BedeInstall -Folder $Install.Folder
        Start-Database $Install
        if (Test-Database $Install 'bede') { Invoke-Sql $Install "ALTER DATABASE bede RENAME TO $previous" }
        Invoke-Sql $Install "ALTER DATABASE $incoming RENAME TO bede"
        Set-DatabasePassword $Install $Work
        if ($ownKit) {
            Invoke-Step $Install @('run', '--rm', '-T', 'migrate')
            Invoke-KitState $Install 'import' $ownKit | Out-Null
        }
        Start-Restored $Install (Join-Path $new 'caddy')
    } catch {
        Write-BedeLog ($_ | Out-String)
        $script:Failed = $true
        try {
            Invoke-BedeCompose $Install @('down', '--remove-orphans') | Out-Null
            Copy-Item -LiteralPath $envBefore -Destination $envFile -Force
            $Install = Get-BedeInstall -Folder $Install.Folder
            Start-Database $Install
            if (Test-Database $Install $previous) {
                if (Test-Database $Install 'bede') { Invoke-Sql $Install "ALTER DATABASE bede RENAME TO $incoming" }
                Invoke-Sql $Install "ALTER DATABASE $previous RENAME TO bede"
            }
            Invoke-Sql $Install "DROP DATABASE IF EXISTS $incoming"
            Set-DatabasePassword $Install $Work
            Start-Restored $Install (Join-Path $before 'caddy')
            if (-not $wasBroken) { Remove-Item -LiteralPath $marker -ErrorAction SilentlyContinue }
            Set-Status ($T.rolledBack + "`r`n" + $LogPath)
        } catch {
            Write-BedeLog ($_ | Out-String)
            $kept = $safety
            if (-not $kept) { $kept = $LogPath }
            Set-Status ($T.brokenRestore + "`r`n" + $kept)
        }
        return
    }
    Remove-Item -LiteralPath $marker -ErrorAction SilentlyContinue
    if ($safety) { Invoke-BedeCompose $Install @('exec', '-T', 'db', 'psql', '-X', '-q', '-U', 'sage', '-d', 'postgres', '-c', "DROP DATABASE IF EXISTS $previous") | Out-Null }
    $keyLine = ''
    $kit = $null
    try { $kit = Get-KitPublic (Invoke-KitState $Install 'public') } catch { Write-BedeLog ($_ | Out-String) }
    if ($kit) {
        # The computer's Kit, or on a computer without one, the backup's.
        Set-Content -LiteralPath $keyFile -Value $kit.Public -Encoding Ascii
        Set-SnapshotState $Install 'kit_id' $kit.Id
        if ($kit.Public -ceq $public) { $keyLine = $T.kitSame } else { $keyLine = $T.kitOwn + ' ' + $kit.Id }
        if ($kit.Public -cne $ownKey -and $kit.Public -cne $public) { Set-SnapshotState $Install 'code_confirmed' '' }
    } elseif (-not $ownKey) {
        Set-Content -LiteralPath $keyFile -Value $public -Encoding Ascii
        $keyLine = $T.keyNew
    } elseif ($ownKey -cne $public) { $keyLine = $T.keyKept }
    # Only what was just typed has been proven to be on paper.
    if ((Get-Content -LiteralPath $keyFile -Raw).Trim() -ceq $public) { Set-CodeConfirmed $Install }
    Set-SnapshotState $Install 'restored' (Get-Now)
    $message = $T.restored
    try {
        Save-Gathered $Install (Join-Path $Work 'after')
        $after = Get-Summary $Install $Work 'after'
        $message += "`r`n" + $T.counted + ': ' + (Format-Counts $after)
        if ($after.children -ne $inFile.children -or $after.records -ne $inFile.records) { $message += "`r`n" + $T.differ }
    } catch { Write-BedeLog ($_ | Out-String) }
    if ($keyLine) { $message += "`r`n" + $keyLine }
    if ($safety) { $message += "`r`n" + $T.keptAt + ":`r`n" + $safety }
    [System.Windows.Forms.MessageBox]::Show($message, $T.title) | Out-Null
    Set-Status $message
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
    $backupLabel.Text = Get-BackupStatus $install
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
