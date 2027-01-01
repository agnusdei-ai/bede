#Requires -Version 5.1
# Does Bede open from the real Windows installer, and do Back up and Restore
# work? The real installer, engine, images, database and web server, with a
# sample family. Run by build-bede-operator.yml on a throwaway computer only.
# It runs the real window's code; only Windows' own message, text and file boxes
# are answered here, since nobody is there to press them.
param([Parameter(Mandatory)][string]$Installer)
$ErrorActionPreference = 'Stop'
$runtime = Join-Path $env:LOCALAPPDATA 'Bede\Homeschool\local\bede-operator'
$source = Join-Path $env:LOCALAPPDATA 'Bede\app'
foreach ($path in $runtime, $source, (Join-Path $env:LOCALAPPDATA 'BedeEngine')) {
    if (Test-Path -LiteralPath $path) { throw ('Needs a computer with no Bede on it: ' + $path) }
}
$app = Join-Path $env:LOCALAPPDATA 'Bede\ReleaseCandidate'
$setup = Start-Process -FilePath $Installer -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -PassThru -Wait
if ($setup.ExitCode -ne 0) { throw ('The installer failed: ' + $setup.ExitCode) }

# The window's own code, up to where it shows itself.
$code = Get-Content -LiteralPath (Join-Path $app 'BedeControl.ps1') -Raw -Encoding UTF8
foreach ($change in @(
        @('[System.Windows.Forms.MessageBox]::Show(', '[BedeSample.Person]::Press('),
        @('[Microsoft.VisualBasic.Interaction]::InputBox(', '[BedeSample.Person]::Write('),
        @('New-Object System.Windows.Forms.FolderBrowserDialog', 'New-Object BedeSample.Picker'),
        @('New-Object System.Windows.Forms.OpenFileDialog', 'New-Object BedeSample.Picker'))) {
    if (-not $code.Contains($change[0])) { throw ('The window no longer uses ' + $change[0]) }
    $code = $code.Replace($change[0], $change[1])
}
$end = [regex]::Matches($code, '(?m)^if \(\$SelfTest\) \{')
if ($end.Count -ne 1) { throw 'The window''s code ends differently now.' }
$code = $code.Substring(0, $end[0].Index)
Add-Type -ReferencedAssemblies System.Windows.Forms -TypeDefinition @'
using System.Collections.Generic; using System.Windows.Forms;
namespace BedeSample {
  public static class Person {
    public static List<string> Saw = new List<string>();
    public static string Types = "", Picks = "";
    public static DialogResult Press(params object[] box) { Saw.Add("" + box[0]); return box.Length > 2 ? DialogResult.Yes : DialogResult.OK; }
    public static string Write(params object[] box) { Saw.Add("" + box[0]); return Types; }
  }
  public class Picker {
    public string Title, Description, Filter;
    public string FileName { get { return Person.Picks; } }
    public string SelectedPath { get { return Person.Picks; } }
    public DialogResult ShowDialog() { return DialogResult.OK; }
  }
}
'@
$window = Join-Path $app 'BedeControl.check.ps1'
[IO.File]::WriteAllText($window, $code, (New-Object Text.UTF8Encoding $true))
. $window -Language en

$script:bad = 0
function Check([string]$What, [bool]$Passed) {
    if ($Passed) { Write-Host ('PASS  ' + $What); return }
    $script:bad++
    Write-Host ('FAIL  ' + $What)
    Write-Host ('      the window says: ' + $status.Text)
    [BedeSample.Person]::Saw | ForEach-Object { Write-Host ('      a box said: ' + $_) }
    Get-Content -LiteralPath $LogPath -Tail 60 -ErrorAction SilentlyContinue | ForEach-Object { Write-Host ('      ' + $_) }
}
function Press([string]$Button) { $script:Failed = $false; [BedeSample.Person]::Saw.Clear(); Invoke-BedeAction $Button }
function Get-Prints([string]$Folder) {
    return (Get-ChildItem -LiteralPath $Folder -Recurse -File -Force | Get-FileHash | ForEach-Object { $_.Path + ' ' + $_.Hash } | Sort-Object) -join "`n"
}
function Get-Family { return Find-BedeInstall -Folder '' -ScriptRoot $app -LocalAppData $env:LOCALAPPDATA }
function Ask-Records([string]$Sql) {
    return "$((Invoke-BedeCompose (Get-Family) @('exec', '-T', 'db', 'psql', '-U', 'sage', '-d', 'bede', '-qtAc', $Sql)).Output)".Trim()
}
function Test-Opens {
    # Checked against the certificate this Bede made, as its own setup does.
    # On a failure curl says why; 'Continue' keeps its words from ending the run.
    $ErrorActionPreference = 'Continue'
    & curl.exe -fsS --max-time 8 -o NUL --ssl-revoke-best-effort --cacert (Join-Path $runtime 'bede-root-ca.crt') 'https://localhost/api/health'
    if ($LASTEXITCODE -eq 0) { return $true }
    & curl.exe -v --max-time 8 -o NUL --ssl-revoke-best-effort --cacert (Join-Path $runtime 'bede-root-ca.crt') 'https://localhost/api/health' 2>&1 | Out-Host
    return $false
}

# An older Bede: setup stops and changes nothing, wherever that Bede is.
foreach ($older in $runtime, $source) {
    New-Item -ItemType Directory -Force -Path $older | Out-Null
    Set-Content -LiteralPath (Join-Path $older '.env') 'POSTGRES_PASSWORD=sample-older'
    Set-Content -LiteralPath (Join-Path $older 'records') 'sample record'
    $before = Get-Prints $older
    Press 'Install'
    Check ('an older Bede in ' + (Split-Path -Leaf $older) + ' is left exactly as it was') (
        $status.Text -ceq $T.engine_older_bede -and (Get-Prints $older) -ceq $before -and
        -not (Test-Path -LiteralPath (Join-Path $runtime '.bede-engine')) -and -not (Test-Path -LiteralPath $BedeEngineHome))
    Remove-Item -LiteralPath $older -Recurse -Force
}

# What a parent types on the setup page. The license is a sample no key signed:
# Bede starts locked with it, which is enough for everything here.
# The page appears when setup's downloads are done, however long that takes: the
# wait ends with the page, or with Press 'Install' returning, which stops it.
# Anything the page refuses is said and setup is cancelled, so nothing waits on.
$parent = Start-Job {
    $page = 'http://127.0.0.1:8765'
    while ($true) { & curl.exe -fs --max-time 2 -o NUL "$page/"; if ($LASTEXITCODE -eq 0) { break }; Start-Sleep 1 }
    function Stop-Setup { & curl.exe -s --max-time 5 -X POST "$page/cancel" -o NUL }
    & curl.exe -fsS -X POST "$page/consent" --data-urlencode agree=yes -o NUL
    if ($LASTEXITCODE -ne 0) { Stop-Setup; 'The setup page refused the consent.'; return }
    $field = [regex]::Match("$(& curl.exe -fsS "$page/")", 'name="child_pin"[^>]*').Value
    $pin = @([regex]::Matches($field, '[0-9]{6,}'))[-1].Value
    $license = '{"id":"sample","licensee":"Sample family","tier":"trial","seats":6,"issued":"2026-01-01","expires":"2099-01-01"}'
    $license = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes($license)).Replace('+', '-').Replace('/', '_').TrimEnd('=') + '.c2FtcGxl'
    $form = 'provider=anthropic', 'anthropic_key=sk-ant-sample', 'db_choice=local', 'parent_password=Sample-Orchard-4471', 'passwordless=yes',
        "child_pin=$pin", "license_key=$license", 'private=no'
    $said = "$(& curl.exe -sS -X POST "$page/submit" -o NUL -w '%{http_code}' @($form | ForEach-Object { '--data-urlencode'; $_ }))"
    if ($said -ne '200') { Stop-Setup; 'The setup page refused the form: HTTP ' + $said }
}
Press 'Install'
Receive-Job $parent -ErrorAction SilentlyContinue | Out-Host
Stop-Job $parent; Remove-Job $parent
$opens = Test-Opens
Check 'Set up Bede finishes and says it is ready, and Bede opens over a checked secure connection' (
    -not $script:Failed -and $status.Text -ceq $T.ready -and $opens)
if ($script:bad) { exit 1 }
Press 'Open'
Check 'Open Bede opens it again' ($status.Text -ceq $T.ready -and (Test-Opens))

$made = Invoke-BedeCompose (Get-Family) @('exec', '-T', 'api', 'python', '-c',
    'import json; from core import recovery_kit as r; from routers.adult_signin import _hashed; k = r.new_kit(); print(k); print(json.dumps({**_hashed(k), "public": r.public_hex(k)}))')
$kit = @($made.Output | Where-Object { $_.Trim() })[-2..-1]
Invoke-KitState (Get-Family) 'import' $kit[1] | Out-Null
[BedeSample.Person]::Types = $kit[0]
Ask-Records 'create table sample_row (v text)' | Out-Null
Ask-Records "insert into sample_row values ('kept')" | Out-Null
$drive = Join-Path $env:RUNNER_TEMP 'sample drive'
New-Item -ItemType Directory -Path $drive | Out-Null
[BedeSample.Person]::Picks = $drive
Press 'Backup'
$backup = @(Get-ChildItem -LiteralPath $drive -Filter '*.bedesnapshot')
Check 'Back up Bede writes a sealed backup' (-not $script:Failed -and $backup.Count -eq 1 -and $backup[0].Length -gt 0)
if ($script:bad) { exit 1 }
Ask-Records "update sample_row set v = 'changed later'" | Out-Null
[BedeSample.Person]::Picks = $backup[0].FullName
Press 'Restore'
Check 'Restore Bede brings the records back' (-not $script:Failed -and $status.Text.StartsWith($T.restored) -and (Ask-Records 'select v from sample_row') -ceq 'kept')
Check 'and Bede opens on them' (Test-Opens)
Write-Host ([string]$script:bad + ' failed')
exit [int]($script:bad -gt 0)
