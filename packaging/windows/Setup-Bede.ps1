#Requires -Version 5.1
<#
.SYNOPSIS
  Bede Setup launcher — installed by the Bede Setup .msi (packaging/windows/).

  This script only prepares the computer (the app, optionally
  a local AI) and asks in dialogs, never at a console. BedeControl.ps1 runs it
  behind its window and then opens the same browser wizard macOS and Linux use
  (see docs/PRODUCTION_SETUP.md).

.NOTES
  Bede runs on its own engine, which came with the installer
  (BedeEngine.ps1, packaging/windows/engine/). BedeControl.ps1 starts it.

  Local AI (Ollama) follows the same "one question, then automatic" shape
  as everything else here: the ONLY thing a family decides is step 2 below
  (run AI on this computer, or use a cloud account they already have) —
  which model to pull, installing Ollama, and cleaning up afterward are
  all handled without further prompts. See docs/WINDOWS_INSTALLER.md's
  "Local AI (Ollama)" section for the hardware-tiering rationale.
#>

[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

# This script runs with no console, behind BedeControl.ps1's window, so every
# question and every thing the person must do is a dialog.
Add-Type -AssemblyName System.Windows.Forms
$Spanish = (Get-UICulture).Name -like 'es*'
function Show-BedeDialog([string]$English, [string]$SpanishText, [string]$Buttons = 'OK') {
    $text = $English
    if ($Spanish) { $text = $SpanishText }
    return [System.Windows.Forms.MessageBox]::Show($text, 'Bede', $Buttons)
}

$RepoUrl     = 'https://github.com/agnusdei-ai/bede.git'
$InstallRoot = Join-Path $env:LOCALAPPDATA 'Bede'
$AppDir      = Join-Path $InstallRoot 'app'
$OllamaInstallerUrl = 'https://ollama.com/download/OllamaSetup.exe'
$LocalAiMarkerName  = 'local-ai.json'  # read by scripts/setup_wizard/wizard.py — keep this name in sync

function Write-Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Write-Warn2($msg) { Write-Host "    $msg" -ForegroundColor Yellow }

function Assert-SignedBy([string]$Path, [string]$Publisher) {
    # A download that was tampered with is how ransomware arrives.
    $signature = Get-AuthenticodeSignature -LiteralPath $Path
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch [regex]::Escape($Publisher)) {
        Remove-Item -LiteralPath $Path -ErrorAction SilentlyContinue
        throw "The downloaded installer is not signed by $Publisher, so it was not run."
    }
}

function Sync-BedeApp {
    if (Test-Path (Join-Path $AppDir '.git')) {
        Write-Step "Updating Bede ($AppDir)"
        Push-Location $AppDir
        try { git pull --ff-only } finally { Pop-Location }
        return
    }

    if (-not (Get-Command git.exe -ErrorAction SilentlyContinue)) {
        Show-BedeDialog 'Bede needs the free program Git to download itself. Install it from the page that opens, then open "Bede Setup" again.' 'Bede necesita el programa gratuito Git para descargarse. Instálelo desde la página que se abre y vuelva a abrir "Bede Setup".' | Out-Null
        Start-Process 'https://git-scm.com/download/win'
        exit 1
    }

    Write-Step "Downloading Bede to $AppDir"
    New-Item -ItemType Directory -Path $InstallRoot -Force | Out-Null
    git clone --depth 1 $RepoUrl $AppDir
}

# Everything between the two "region" lines below is pure (no I/O beyond
# reading a file it is handed) so homeschool-api/tests/test_local_model_default.py
# can run it on its own. Keep it that way, and keep the table identical to
# packaging/unix/install.sh's ollama_model_for_tier.
#region local-model-tiers
$OllamaModelTiers = @{
    gpu20     = 'gpt-oss:20b'
    gpu10     = 'ministral-3:14b'
    gpu5      = 'granite3.3:8b'
    gpu_small = 'ministral-3:3b'
    ram16     = 'ministral-3:3b'
    ram_small = 'granite3.3:2b'
}

function Get-HardwareTier {
    # VramMB 0 (or absent) means no usable NVIDIA GPU was found.
    param([int]$VramMB, [int]$RamGB)
    if ($VramMB -ge 20000) { return 'gpu20' }
    if ($VramMB -ge 10000) { return 'gpu10' }
    if ($VramMB -ge 5000)  { return 'gpu5' }
    if ($VramMB -gt 0)     { return 'gpu_small' }  # a GPU was found but it's small
    if ($RamGB -ge 16)     { return 'ram16' }
    return 'ram_small'
}

function Get-OllamaModelForTier {
    param([string]$Tier)
    return $OllamaModelTiers[$Tier]
}

function Get-ConfiguredLocalModel {
    # The LOCAL_LLM_MODEL an earlier setup wrote into .env, if any.
    param([string]$EnvPath)
    if (-not (Test-Path -LiteralPath $EnvPath)) { return $null }
    $line = Get-Content -LiteralPath $EnvPath | Where-Object { $_ -like 'LOCAL_LLM_MODEL=*' } | Select-Object -Last 1
    if (-not $line) { return $null }
    $value = $line.Substring('LOCAL_LLM_MODEL='.Length)
    if ($value -cmatch '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$') { return $value }
    return $null
}

function Select-ModelToKeep {
    # An existing installation keeps the model it already uses, so long as
    # Ollama still has it: an update never re-pulls, switches or deletes it.
    param([string]$Configured, [string[]]$Installed)
    if ($Configured -and ($Installed -ccontains $Configured)) { return $Configured }
    return $null
}
#endregion local-model-tiers

function Get-RecommendedOllamaModel {
    # GPU VRAM first (via nvidia-smi, if there's an NVIDIA card at all) —
    # the same tiering a developer would reason through by hand: a small
    # laptop GPU gets a small model, a serious card gets a serious one.
    # Falls back to system RAM as a rough proxy for CPU-only inference
    # headroom when no usable NVIDIA GPU is found.
    $vramMB = 0
    if (Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue) {
        try {
            $raw = & nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>$null
            if ($raw) { $vramMB = [int]($raw | Select-Object -First 1) }
        } catch {
            $vramMB = 0
        }
    }
    $ramGB = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
    return Get-OllamaModelForTier -Tier (Get-HardwareTier -VramMB $vramMB -RamGB $ramGB)
}

function Get-InstalledOllamaModels {
    try {
        $tags = Invoke-RestMethod -Uri 'http://localhost:11434/api/tags' -TimeoutSec 5
        return @($tags.models | ForEach-Object { $_.name })
    } catch {
        return @()
    }
}

function Test-OllamaInstalled {
    if (Get-Command ollama.exe -ErrorAction SilentlyContinue) { return $true }
    return Test-Path (Join-Path ${env:LOCALAPPDATA} 'Programs\Ollama\ollama.exe')
}

function Wait-ForOllamaToBeReady {
    $deadline = (Get-Date).AddMinutes(2)
    while ((Get-Date) -lt $deadline) {
        try {
            Invoke-RestMethod -Uri 'http://localhost:11434/api/tags' -TimeoutSec 3 | Out-Null
            return
        } catch {
            Start-Sleep -Seconds 3
        }
    }
    throw 'Ollama did not become ready within 2 minutes. Open it manually and try again.'
}

function Install-Ollama {
    Write-Step 'Downloading Ollama'
    $installerPath = Join-Path $env:TEMP 'OllamaSetup.exe'
    Invoke-WebRequest -Uri $OllamaInstallerUrl -OutFile $installerPath -UseBasicParsing
    Assert-SignedBy $installerPath 'Ollama'

    Write-Step 'Installing Ollama'
    # Ollama's Windows installer is Inno Setup-based and per-user (no admin
    # prompt), so no -Verb RunAs is needed.
    $proc = Start-Process -FilePath $installerPath -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -PassThru -Wait
    Remove-Item $installerPath -ErrorAction SilentlyContinue
    if ($proc.ExitCode -ne 0) {
        throw "Ollama's installer exited with code $($proc.ExitCode)."
    }
    Wait-ForOllamaToBeReady
}

function Set-LocalAI {
    param([Parameter(Mandatory)][string]$AppDir)

    if (Test-OllamaInstalled) {
        Wait-ForOllamaToBeReady
    } else {
        Install-Ollama
    }

    # Re-running this on an existing installation keeps the model that
    # installation already uses. Nothing here re-pulls, switches or deletes a family's model.
    $model = Select-ModelToKeep -Configured (Get-ConfiguredLocalModel (Join-Path $AppDir '.env')) -Installed (Get-InstalledOllamaModels)
    if ($model) {
        Write-Step "Keeping the local AI model this computer already uses ($model)"
    } else {
        $model = Get-RecommendedOllamaModel
        Write-Step "Downloading the $model AI model (first time only — can take a while, several GB)"
        & ollama pull $model
        if ($LASTEXITCODE -ne 0) {
            throw "Downloading the $model model failed. Check your internet connection; if Ollama says it needs a newer version, update Ollama (https://ollama.com/download), then try again."
        }
    }

    # host.docker.internal is this computer, as Bede's parts see it. Ollama
    # keeps listening on this computer's own address only; BedeEngine.ps1
    # carries Bede's requests to it.
    $marker = [ordered]@{
        base_url = 'http://host.docker.internal:11434/v1'
        model    = $model
    } | ConvertTo-Json -Compress
    Set-Content -Path (Join-Path $AppDir $LocalAiMarkerName) -Value $marker -NoNewline -Encoding utf8
    Write-Step "Local AI ready ($model)"
}

# ── 1. The app itself ───────────────────────────────────────────────────────────
Sync-BedeApp

# ── 2. The one decision this installer asks: where should Bede's AI run? ───────
# Everything past this point (which model, installing Ollama, cleaning up
# afterward) is automatic — see this file's own header comment.
$localAiMarker = Join-Path $AppDir $LocalAiMarkerName
$aiChoice = Show-BedeDialog `
    ("Run Bede's AI on this computer? It is free and private, with no account needed (recommended).`r`n`r`nChoose No to use a cloud AI account you already have.") `
    ("¿Usar la IA de Bede en esta computadora? Es gratis y privada, sin cuenta (recomendado).`r`n`r`nElija No para usar una cuenta de IA en la nube que ya tenga.") `
    'YesNo'
if ($aiChoice -eq [System.Windows.Forms.DialogResult]::Yes) {
    Set-LocalAI -AppDir $AppDir
} else {
    # A family that changes their mind on a re-run shouldn't have a stale
    # local-AI marker steer the wizard back to it.
    Remove-Item $localAiMarker -ErrorAction SilentlyContinue
}

# BedeControl.ps1 continues from here: the browser questions, then Bede starts.
Remove-Item (Join-Path $env:TEMP 'OllamaSetup.exe') -ErrorAction SilentlyContinue
