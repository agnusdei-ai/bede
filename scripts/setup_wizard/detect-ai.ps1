# Windows counterpart of detect-ai.sh: this computer's kind and the AI
# software running on it, KEY=VALUE per line, for `docker run --env-file`.
# Reads only, and only from this computer (127.0.0.1). Nothing is sent,
# downloaded or run.
$ErrorActionPreference = 'SilentlyContinue'
$ollama = if ($env:BEDE_OLLAMA_URL) { $env:BEDE_OLLAMA_URL } else { 'http://127.0.0.1:11434' }
$arch = switch ($env:PROCESSOR_ARCHITECTURE) { 'ARM64' { 'arm64' } 'AMD64' { 'x86_64' } default { '' } }
$mem = ''
$cs = Get-CimInstance Win32_ComputerSystem
if ($cs -and $cs.TotalPhysicalMemory) { $mem = [string][math]::Round($cs.TotalPhysicalMemory / 1GB) }
$runtime = ''; $version = ''; $models = ''
$v = Invoke-RestMethod -Uri "$ollama/api/version" -TimeoutSec 3
if ($v -and $v.version) {
  $runtime = 'ollama'; $version = [string]$v.version
  $t = Invoke-RestMethod -Uri "$ollama/api/tags" -TimeoutSec 5
  if ($t -and $t.models) {
    $models = (($t.models | Where-Object { $_.digest -match '^[0-9a-f]{64}$' } | ForEach-Object { "$($_.name)@$($_.digest)" }) -join ',')
  }
}
"HOST_PLATFORM=windows"
"HOST_ARCH=$arch"
"HOST_MEMORY_GB=$mem"
"HOST_AI_RUNTIME=$runtime"
"HOST_AI_VERSION=$version"
"HOST_AI_MODELS=$models"
