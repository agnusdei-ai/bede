"""A first install on Windows, driven through the real scripts.

The behavior tests run Install-Bede.ps1 and BedeControl.ps1 in Windows
PowerShell 5.1 with stand-in wsl.exe, docker.exe, ssh-keygen.exe and curl.exe, so they run only on
Windows (build-windows-installer.yml). They use no container engine, network
or browser. The rest reads the files and runs anywhere.

BEDE_WINDOWS_SCRIPTS=<folder> runs the same tests against another copy of the
two scripts, for example the ones from before a fix.

The real engine is started by windows_engine_boot.ps1 in the same workflow.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_OTHER = os.environ.get("BEDE_WINDOWS_SCRIPTS")
INSTALL = Path(_OTHER, "Install-Bede.ps1") if _OTHER else ROOT / "packaging/bundle/Install-Bede.ps1"
CONTROL = Path(_OTHER, "BedeControl.ps1") if _OTHER else ROOT / "packaging/windows/BedeControl.ps1"
ENGINE = ROOT / "packaging/windows/BedeEngine.ps1"
SHA = "a" * 40
WIZARD = "bede-setup-wizard-run"

# One program, copied to wsl.exe, docker.exe, ssh-keygen.exe and curl.exe. Files
# in %BEDE_TEST_STATE% say how it should answer; `calls` records what it was asked.
STAND_IN = r"""
using System; using System.IO; using System.Threading;
public static class StandIn {
  static string S;
  static bool Has(string n) { return File.Exists(Path.Combine(S, n)); }
  static string Read(string n) { return Has(n) ? File.ReadAllText(Path.Combine(S, n)).Trim() : ""; }
  static void Put(string n, string t) { File.WriteAllText(Path.Combine(S, n), t); }
  static void Log(string t) {
    for (int i = 0; i < 50; i++) {
      try { File.AppendAllText(Path.Combine(S, "calls"), t + "\n"); return; } catch (IOException) { Thread.Sleep(20); }
    }
  }
  static bool Refuse(string counter) {  // true while the counter lasts
    int left; if (!int.TryParse(Read(counter), out left) || left <= 0) return false;
    Put(counter, (left - 1).ToString()); return true;
  }
  static int Fail(int code, string t) { Console.Error.WriteLine(t); return code; }
  public static int Main(string[] a) {
    S = Environment.GetEnvironmentVariable("BEDE_TEST_STATE");
    string me = Path.GetFileNameWithoutExtension(Environment.GetCommandLineArgs()[0]).ToLowerInvariant();
    string line = string.Join(" ", a);
    // docker.exe is another Docker on the computer, which Bede must never ask.
    Log((me == "docker" ? "other" : me) + " " + line);
    if (me == "docker") return 0;
    if (me == "ssh-keygen") { File.WriteAllText(a[a.Length - 1], "k"); File.WriteAllText(a[a.Length - 1] + ".pub", "ssh-ed25519 AAAA"); return 0; }
    return me == "curl" ? Curl(line) : Wsl(a);
  }
  static int Wsl(string[] a) {
    if (a[0] == "--version") return Has("no-wsl") ? 1 : 0;
    if (a[0] == "-l") { if (!Has("no-engine")) Console.WriteLine("bede-engine"); return 0; }
    if (a[0] == "--import") {
      if (Has("import-fails")) return Fail(1, "WSL_E_VIRTUAL_MACHINE_PLATFORM_REQUIRED");
      File.Delete(Path.Combine(S, "no-engine")); return 0;
    }
    // -d bede-engine --exec <the engine's command> start|docker <folder> ...
    if (a[1] != "bede-engine" || a[3] != "/usr/local/sbin/bede-engine") return Fail(9, "wrong engine");
    if (a[4] == "start") return Has("engine-broken") ? Fail(3, "dockerd did not start") : 0;
    if (a[5] != "/bede" && !a[5].StartsWith("/bede/")) return Fail(9, "the engine cannot see " + a[5]);
    string[] rest = new string[a.Length - 6]; Array.Copy(a, 6, rest, 0, rest.Length);
    string said = string.Join(" ", rest);
    Log("docker " + said);
    return Docker(rest, said);
  }
  static int Curl(string line) {
    if (line.Contains(":8765")) return Has("wizard-answers") ? 0 : 7;
    if (line.Contains("--cacert") && Refuse("health-refusals")) {
      return line.Contains("-fsS") ? Fail(22, "curl: (22) The requested URL returned error: 502") : 22;
    }
    Console.WriteLine(Read("health")); return 0;
  }
  static int Docker(string[] a, string line) {
    if (a[0] == "info") {
      if (Has("engine-stopped")) return Fail(1, "error during connect");
      Console.WriteLine("x86_64"); return 0;
    }
    if (a[0] == "pull") return Has("pull-fails") ? Fail(1, "no such host") : 0;
    if (a[0] == "volume") { Console.WriteLine(Read("volumes")); return 0; }
    if (a[0] == "ps") { if (Has("wizard-up")) Console.WriteLine("0123456789ab"); return 0; }
    if (a[0] == "rm") { if (Has("wizard-up")) Put("wizard-removed", ""); return 0; }
    if (a[0] == "run") return Wizard(a);
    if (line.Contains(" exec ")) {
      if (Refuse("certificate-refusals")) return Fail(1, "cat: can't open root.crt: No such file or directory");
      Console.WriteLine("CERTIFICATE"); return 0;
    }
    if (line.Contains(" up ") && Has("up-fails")) return Fail(1, "container exited");
    return 0;
  }
  static int Wizard(string[] a) {
    string how = Read("wizard");
    if (how == "broken") return Fail(125, "port is already allocated");
    Put("wizard-up", "");
    Thread.Sleep(3000);  // a container takes a moment before it answers
    Log("wizard answers"); Put("wizard-answers", "");
    int code = 0;
    if (how == "wait") {
      for (int i = 0; i < 600 && !Has("wizard-removed"); i++) Thread.Sleep(100);
      code = 137;
    } else {
      Thread.Sleep(3000);
      if (how == "cancel") code = 130;
      else foreach (string part in a) if (part.StartsWith("type=bind,src=")) {
        string folder = part.Substring(14, part.IndexOf(",dst=") - 14).Replace("/bede/", Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA"), "Bede") + "\\");
        File.WriteAllText(Path.Combine(folder, ".env"), how == "empty" ? "" : "A=1\n");
      }
    }
    File.Delete(Path.Combine(S, "wizard-answers")); File.Delete(Path.Combine(S, "wizard-up"));
    return code;
  }
}
"""

# Install-Bede.ps1 and the window open pages with Start-Process: record it.
NO_BROWSER = r"""
function Start-Process {
    param([Parameter(Position = 0)][string]$FilePath, $ArgumentList, $Verb, $WindowStyle, [switch]$PassThru, [switch]$Wait)
    $calls = Join-Path $env:BEDE_TEST_STATE 'calls'
    for ($i = 0; $i -lt 50; $i++) {
        try { [System.IO.File]::AppendAllText($calls, 'opened ' + $FilePath + "`n"); break } catch { Start-Sleep -Milliseconds 20 }
    }
    if ($Verb -and (Test-Path (Join-Path $env:BEDE_TEST_STATE 'refuses'))) { throw 'The operation was canceled by the user.' }
    if ($PassThru) { return @{ ExitCode = 0 } }
}
"""


FILE_SWAP = r"""
$file = Join-Path $env:BEDE_TEST_STATE '.env'
foreach ($text in 'first', 'second') { Set-FileAtomically $file ([System.Text.Encoding]::ASCII.GetBytes($text)) }
$before = Join-Path $env:BEDE_TEST_STATE '.env.before-20260101000000'
Copy-FileAtomically $file $before
Set-FileAtomically (Join-Path $env:BEDE_TEST_STATE 'snapshot-interrupted') ([System.Text.Encoding]::UTF8.GetPreamble() + [System.Text.Encoding]::UTF8.GetBytes("x`r`n"))
$next = Get-CutOffStep (Get-RestoreNotes $env:BEDE_TEST_STATE) @('postgres', 'bede_before_20260101000000') $false
[System.IO.File]::ReadAllText($before) + ' ' + $next.Step + ' ' + $next.Id + ' ' + (Test-Path -LiteralPath ($file + '.new'))
"""


def _images_the_build_writes(sha=SHA, arch="amd64"):
    """IMAGE_DIGESTS as build-bede-operator.yml's own two loops write it."""
    workflow = (ROOT / ".github/workflows/build-bede-operator.yml").read_text(encoding="utf-8")
    step = workflow.split(": > image-digests.txt", 1)[1].split("- name:", 1)[0]
    loops = re.findall(r"for (\w+) in ([^;]+); do(.*?)\n\s+done", step, re.S)
    assert [name for name, _, _ in loops] == ["component", "image"], loops
    assert step.count("printf '%s %s\\n' \"$image\" \"$digest\" >> image-digests.txt") == 2
    pattern = re.search(r'image="([^"]+)"', loops[0][2]).group(1)
    images = [pattern.replace("${component}", c).replace("${SOURCE_SHA}", sha).replace("${{ matrix.arch }}", arch)
              for c in loops[0][1].split()] + loops[1][1].split()
    assert not any("$" in image for image in images), images
    return [f"{image} sha256:{index:064x}" for index, image in enumerate(images, 1)]


def _read(path):
    return path.read_text(encoding="utf-8-sig")


class TheFilesAgree(unittest.TestCase):
    def test_install_expects_exactly_the_images_the_build_writes(self):
        script = _read(INSTALL)
        listed = lambda name: re.findall(r"'([^']+)'", re.search(rf"\${name} = @\(([^)]*)\)", script).group(1))
        expected = [f"ghcr.io/agnusdei-ai/bede-{c}:sha-{SHA}-amd64" for c in listed("components")]
        expected += listed("allowedThirdParty")
        self.assertEqual(sorted(expected), sorted(line.split()[0] for line in _images_the_build_writes()))
        self.assertNotRegex(script, r"\$entries\.Count -ne \d")

    def test_every_result_has_wording_in_both_languages(self):
        script, window = _read(INSTALL), _read(CONTROL)
        names = set(re.findall(r"(?:Stop-Install|Invoke-BedeDocker|\$result =) '(\w+)'", script))
        self.assertGreater(len(names), 15)
        english, spanish = window.split("$BedeText = @{", 1)[1].split("function Get-BedeLanguage", 1)[0].split("    es = @{", 1)
        for text in (english, spanish):
            wording = dict(re.findall(r"^ {8}result_(\w+) = '(.*)'$", text, re.M))
            self.assertEqual(set(wording), names - {"ready", "canceled", "bad_campus"})
            for name in names & {"other_version", "unknown_settings", "lost_settings", "unfinished_restore", "start", "health"}:
                self.assertRegex(wording[name], r"Do not delete|[Nn]o borre")
                self.assertIn("bede@agnusdei.ai", wording[name])

    def test_nothing_on_windows_uses_another_docker(self):
        folder = ROOT / "packaging/windows"
        for path in [INSTALL, *folder.glob("*.ps1"), *folder.glob("*.iss")]:
            self.assertNotRegex(_read(path), r"docker\.exe|docker\.com", path.name)

    def test_every_engine_answer_has_wording_in_both_languages(self):
        said = set(re.findall(r"return '(\w+)'", _read(ENGINE))) - {"ready"}
        self.assertGreater(len(said), 4)
        for text in _read(CONTROL).split("    es = @{", 1):
            self.assertEqual(set(re.findall(r"^ {8}engine_(\w+) ", text, re.M)), said)

    def test_both_installers_carry_the_engine(self):
        for name in ("BedeSetup.iss", "BedeRelease.iss"):
            script = _read(ROOT / "packaging/windows" / name)
            for file in ("BedeEngine.ps1", "bede-engine.tar.gz", "bede-engine.sha256"):
                self.assertRegex(script, rf'Source: "[^"]*{re.escape(file)}"; DestDir: "{{app}}"')

    def test_no_wording_tells_a_family_to_start_over_on_damaged_records(self):
        window = _read(CONTROL)
        self.assertNotRegex(window, r"install Bede fresh|instale Bede de nuevo")
        for key in ("kitUnread", "kitLost"):
            self.assertEqual(len(re.findall(rf"^ {{8}}{key}\s*= .*bede@agnusdei\.ai", window, re.M)), 2)

    def test_install_and_the_window_name_the_same_setup_container(self):
        self.assertIn(f"--name {WIZARD} ", _read(INSTALL))
        self.assertIn(f"$WizardName = '{WIZARD}'", _read(CONTROL))


@unittest.skipUnless(sys.platform == "win32", "needs Windows PowerShell 5.1")
class FirstInstall(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.built = tempfile.TemporaryDirectory()
        folder = Path(cls.built.name)
        (folder / "s.cs").write_text(STAND_IN, encoding="utf-8")
        subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                        f"if ($PSVersionTable.PSVersion.Major -ne 5) {{ throw 'not Windows PowerShell 5' }}; "
                        f"Add-Type -Path '{folder}\\s.cs' -OutputType ConsoleApplication -OutputAssembly '{folder}\\s.exe'"],
                       check=True, timeout=120)
        cls.program = folder / "s.exe"

    @classmethod
    def tearDownClass(cls):
        cls.built.cleanup()

    def setUp(self):
        made = tempfile.TemporaryDirectory(prefix="bede first ")  # a space, as in many profiles
        self.addCleanup(made.cleanup)
        base = Path(made.name).resolve()
        self.state, self.payload, self.local = base / "state", base / "payload", base / "Local"
        self.bin, self.programs, self.window = base / "bin", base / "Program Files", base / "window"
        for folder in (self.state, self.payload, self.local, self.bin, self.programs, self.window):
            folder.mkdir()
        for name in ("wsl.exe", "docker.exe", "ssh-keygen.exe", "curl.exe"):
            shutil.copy(self.program, self.bin / name)
        self.runtime = self.local / "Bede/Homeschool/local/bede-operator"
        images = _images_the_build_writes()
        files = {
            "RELEASE": SHA, "ARCH": "amd64", "IMAGE_DIGESTS": "\n".join(images) + "\n",
            "WIZARD_IMAGE": f"ghcr.io/agnusdei-ai/bede-wizard:sha-{SHA}-amd64",
            "RELEASE_PROVENANCE.json": json.dumps({"source_sha": SHA, "architecture": "amd64", "pilot_go": "HOLD"}),
            "compose.yaml": "services: {}\n", "compose.lan.yaml": "services: {}\n", "Caddyfile": "\n", ".env.example": "\n",
        }
        for name, text in files.items():
            (self.payload / name).write_text(text, encoding="ascii", newline="\n")
        shutil.copy(INSTALL, self.payload / "Install-Bede.ps1")
        for folder in (self.payload, self.window):
            shutil.copy(ENGINE, folder)
        (self.window / "bede-engine.tar.gz").write_bytes(b"engine")
        (self.window / "bede-engine.sha256").write_text(hashlib.sha256(b"engine").hexdigest() + "\n")
        self.say(health=json.dumps({"model": {"state": "ready", "reason": ""}}), wizard="save")
        system = Path(os.environ["SystemRoot"], "System32")
        self.env = {**os.environ, "BEDE_TEST_STATE": str(self.state), "LOCALAPPDATA": str(self.local),
                    "BEDE_TEST_PROGRAMS": str(self.programs),
                    "PATH": os.pathsep.join(map(str, (self.bin, system, system / "WindowsPowerShell/v1.0")))}

    def say(self, **answers):
        for name, text in answers.items():
            (self.state / name.replace("_", "-")).write_text(text, encoding="ascii")

    def calls(self):
        path = self.state / "calls"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def _run(self, script, *arguments, timeout=150):
        return subprocess.run(["powershell.exe", "-NoLogo", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass",
                               "-File", str(script), *arguments],
                              env=self.env, capture_output=True, text=True, errors="replace", timeout=timeout)

    def _shim(self, folder):
        """The real Install-Bede.ps1, with no browser."""
        shim = folder / "Install-Bede.ps1"
        shim.write_text("param([string]$Context = 'homeschool', [string]$CampusId = '')\n" + NO_BROWSER +
                        f"& '{self.payload}\\Install-Bede.ps1' -Context $Context -CampusId $CampusId\n", encoding="ascii")
        return shim

    def install(self):
        run = self._run(self._shim(self.window))
        names = re.findall(r"^BEDE_RESULT\|(\w+)\s*$", run.stdout, re.M)
        return run, (names[-1] if names else None)

    def through_the_window(self, language="en", before="", timeout=150):
        """Presses "Set up Bede" in the real window's code, and returns what it shows."""
        real = _read(CONTROL)
        code, end = real.split("\nif ($SelfTest) {", 1)
        self.assertIn("ShowDialog", end)
        # Windows looks in System32 before PATH, and a runner has its own wsl.exe there.
        found = "$info.FileName = $Program"
        self.assertEqual(code.count(found), 1)
        code = code.replace(found, "$info.FileName = @(Get-Command $Program -CommandType Application)[0].Source")
        self._shim(self.window)
        harness = self.window / "BedeControl.ps1"
        harness.write_text(code + NO_BROWSER + """
# Windows can give a new process the real Program Files, so set it from inside.
$env:ProgramFiles = $env:BEDE_TEST_PROGRAMS
function Ask-YesNo([string]$Question) { return $true }
$script:shown = @()
function Show-BedeMessage([string]$Message) { $script:shown += $Message }
$script:closed = $false
# Closing destroys the window and its text, so keep the last words shown.
$script:last = $null
$form.Add_FormClosed({ $script:closed = $true; $script:last = $status.Text })
$form.ShowInTaskbar = $false
$form.Show()
""" + before + """
Invoke-BedeAction 'Install'
$said = if ($script:closed) { $script:last } else { $status.Text }
$answer = @{ status = $said; shown = @($script:shown); closed = $script:closed; failed = $script:Failed } | ConvertTo-Json -Compress
[System.IO.File]::WriteAllText((Join-Path $env:BEDE_TEST_STATE 'answer'), $answer)
""", encoding="utf-8-sig")
        try:
            run = self._run(harness, "-Language", language, timeout=timeout)
        except subprocess.TimeoutExpired:
            self.fail("the window never finished: " + repr(self.calls()[-20:]))
        answer = self.state / "answer"
        self.assertTrue(answer.exists(), run.stdout + run.stderr)
        log = self.local / "Bede/logs/bede-window.log"
        if log.exists() and "Something went wrong" in answer.read_text(encoding="utf-8"):
            print(log.read_text(encoding="utf-8", errors="replace")[-1500:], file=sys.stderr)
        return json.loads(answer.read_text(encoding="utf-8"))

    def wording(self, name, language="en"):
        texts = re.findall(rf"^ {{8}}{name}\s*= '(.*)'$", _read(CONTROL), re.M)
        return texts[0 if language == "en" else 1].replace("''", "'")

    # The image list
    def test_the_image_list_the_build_writes_is_accepted(self):
        run, result = self.install()
        self.assertEqual((run.returncode, result), (0, "ready"), run.stdout + run.stderr)
        pulled = [line.split(" ", 2)[2].replace("@", " ") for line in self.calls() if line.startswith("docker pull ")]
        self.assertEqual(pulled, _images_the_build_writes())

    def test_an_extra_missing_duplicate_or_foreign_image_is_refused(self):
        good = _images_the_build_writes()
        for name, lines in {
            "extra": good + ["redis:7 sha256:" + "0" * 64],
            "missing": good[1:],
            "duplicate": good[:-1] + good[:1],
            "added duplicate": good + good[:1],
            "foreign": good[:-1] + ["redis:7 sha256:" + "0" * 64],
            "unpinned": good[:-1] + ["caddy:2-alpine latest"],
        }.items():
            with self.subTest(name):
                (self.payload / "IMAGE_DIGESTS").write_text("\n".join(lines) + "\n", encoding="ascii")
                run, result = self.install()
                self.assertNotEqual(run.returncode, 0)
                self.assertEqual(result, "package")
                self.assertEqual(self.calls(), [])

    # A1
    def test_a_slow_start_is_waited_for(self):
        self.say(certificate_refusals="1", health_refusals="1")
        run, result = self.install()
        self.assertEqual((run.returncode, result), (0, "ready"), run.stdout + run.stderr)
        verified = [c for c in self.calls() if "--cacert" in c]
        self.assertGreaterEqual(len(verified), 2)
        self.assertFalse([c for c in verified if re.search(r" (-k|--insecure)\b", c)])

    # A2
    def test_the_engine_is_put_in_place_the_first_time(self):
        self.say(no_engine="")
        self.assertEqual(self.through_the_window()["status"], self.wording("ready"))
        steps = [c for c in self.calls() if c.startswith("wsl ")]
        put = next(i for i, c in enumerate(steps) if c.startswith("wsl --import bede-engine "))
        started = next(i for i, c in enumerate(steps) if "bede-engine start " in c)
        self.assertLess(put, started)
        self.assertTrue((self.runtime / ".bede-engine").exists())
        # The engine's disk is outside the one folder it can see.
        self.assertIn(str(self.local / "BedeEngine" / "disk"), steps[put])

    def test_what_stopped_the_engine_is_said_plainly(self):
        def older():
            self.runtime.mkdir(parents=True)
            (self.runtime / ".env").write_text("A=1\n", encoding="ascii")
            (self.runtime / ".bede-engine").unlink(missing_ok=True)

        cases = {
            "older_bede": older,
            "damaged": lambda: (self.window / "bede-engine.tar.gz").write_bytes(b"changed"),
            "declined": lambda: self.say(no_wsl="", refuses=""),
            "restart": lambda: self.say(import_fails="", no_wsl=""),
            "failed": lambda: self.say(engine_broken=""),
        }
        for language in ("en", "es"):
            for name, arrange in cases.items():
                with self.subTest(name, language=language):
                    shutil.rmtree(self.local / "Bede", ignore_errors=True)
                    for left in self.state.iterdir():
                        left.unlink()
                    (self.window / "bede-engine.tar.gz").write_bytes(b"engine")
                    self.say(health="{}", wizard="save")
                    if name in ("damaged", "declined", "restart"):
                        self.say(no_engine="")
                    arrange()
                    answer = self.through_the_window(language)
                    self.assertEqual(answer["status"], self.wording("engine_" + name, language))
                    # Nothing ran in front of a family's records.
                    self.assertFalse([c for c in self.calls() if c.startswith("docker ")])
                    if name == "older_bede":
                        self.assertFalse((self.runtime / ".bede-engine").exists())

    def test_another_docker_on_the_computer_is_never_asked(self):
        self.assertEqual(self.through_the_window()["status"], self.wording("ready"))
        self.assertFalse([c for c in self.calls() if c.startswith("other ")])

    # A3
    def test_the_parent_reads_what_stopped_the_install(self):
        def settings(text):
            self.runtime.mkdir(parents=True, exist_ok=True)
            (self.runtime / ".env").write_text(text, encoding="ascii")
            (self.runtime / ".bede-engine").touch()

        def other_version():
            self.runtime.mkdir(parents=True, exist_ok=True)
            (self.runtime / "RELEASE").write_text("b" * 40, encoding="ascii")
            settings("A=1\n")

        def cut_off_restore():
            settings("A=1\n")
            (self.runtime / "RELEASE").write_text(SHA, encoding="ascii")
            (self.runtime / "snapshot-interrupted").write_text("C:\\before.bedesnapshot\n", encoding="ascii")
            for number, text in (("20260101000000", "B=1\n"), ("20260202000000", "")):  # the last was cut short
                (self.runtime / f".env.before-{number}").write_text(text, encoding="ascii")

        cases = {
            "unfinished_restore": cut_off_restore,
            "download": lambda: self.say(pull_fails=""),
            "lost_settings": lambda: self.say(volumes="bede_homeschool_local_pgdata"),
            "wizard": lambda: self.say(wizard="broken"),
            "start": lambda: self.say(up_fails=""),
            "unknown_settings": lambda: settings("A=1\n"),
            "other_version": other_version,
        }
        for language in ("en", "es"):
            for name, arrange in cases.items():
                with self.subTest(name, language=language):
                    shutil.rmtree(self.local / "Bede", ignore_errors=True)
                    for left in self.state.iterdir():
                        left.unlink()
                    self.say(health="{}", wizard="save")
                    arrange()
                    answer = self.through_the_window(language)
                    said = self.wording("result_" + name, language)
                    self.assertTrue(answer["failed"])
                    self.assertTrue(answer["status"].startswith(said), answer)
                    self.assertEqual(len(answer["shown"]), 1)
                    self.assertTrue(answer["shown"][0].startswith(said), answer)

    def test_a_first_setup_another_version_never_finished_does_not_stop_this_one(self):
        self.runtime.mkdir(parents=True)
        (self.runtime / "RELEASE").write_text("b" * 40, encoding="ascii")
        self.assertEqual(self.through_the_window()["status"], self.wording("ready"))
        self.assertEqual((self.runtime / "RELEASE").read_text().strip(), SHA)

    def test_the_notes_of_a_restore_and_the_file_swap_work_in_windows_powershell(self):
        """The rest of a cut-off restore runs under PowerShell 7: homeschool-api/tests/test_windows_restore_cut_off.py."""
        logic = _read(CONTROL).split("#region bede-logic", 1)[1].split("#endregion bede-logic", 1)[0]
        script = self.window / "logic.ps1"
        script.write_text("$ErrorActionPreference = 'Stop'\n" + logic + FILE_SWAP, encoding="utf-8-sig")
        run = self._run(script)
        self.assertEqual(run.stdout.split(), ["second", "swap", "20260101000000", "False"], run.stdout + run.stderr)

    def test_a_restore_that_bede_was_opened_on_does_not_stop_the_install(self):
        self.runtime.mkdir(parents=True)
        for name, text in {".env": "A=1\n", "RELEASE": SHA, "snapshot-interrupted": "x\n", "snapshot-opened": "20260101000000",
                           ".bede-engine": "", ".env.before-20260101000000": "B=1\n"}.items():
            (self.runtime / name).write_text(text, encoding="ascii")
        run, result = self.install()
        self.assertEqual((run.returncode, result), (0, "ready"), run.stdout + run.stderr)

    def test_a_model_that_does_not_answer_is_not_called_ready(self):
        self.say(health=json.dumps({"model": {"state": "not_ready", "reason": "unreachable"}}))
        answer = self.through_the_window()
        self.assertEqual(answer["status"], self.wording("result_model_quiet"))
        self.assertEqual(answer["shown"], [self.wording("result_model_quiet")])
        self.assertFalse(answer["failed"])

    def test_an_empty_settings_file_opens_the_setup_pages_again(self):
        self.say(wizard="empty")
        self.assertEqual(self.install()[1], "wizard")
        self.say(wizard="save")
        run, result = self.install()
        self.assertEqual((run.returncode, result), (0, "ready"), run.stdout + run.stderr)

    # A4
    def test_the_setup_page_opens_once_and_only_after_it_answers(self):
        self.assertEqual(self.through_the_window()["status"], self.wording("ready"))
        calls = self.calls()
        opened = [i for i, c in enumerate(calls) if c.startswith("opened ") and ":8765" in c]
        self.assertEqual(len(opened), 1, calls)
        self.assertGreater(opened[0], calls.index("wizard answers"))

    # A5
    CLOSE_WHEN_ASKING = """
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 500
$timer.Add_Tick({ if (Test-Path (Join-Path $env:BEDE_TEST_STATE 'wizard-answers')) { $timer.Stop(); $form.Close() } })
$timer.Start()
"""

    def test_closing_the_window_abandons_the_setup_pages_and_closes(self):
        self.say(wizard="wait")
        answer = self.through_the_window(before=self.CLOSE_WHEN_ASKING)
        self.assertTrue(answer["closed"], answer)
        self.assertEqual((answer["status"], answer["shown"]), (self.wording("declined"), []))
        self.assertTrue((self.state / "wizard-removed").exists())
        self.assertFalse([c for c in self.calls() if " up -d" in c])

    def test_canceling_in_the_browser_says_so_and_leaves_the_window_usable(self):
        self.say(wizard="cancel")
        answer = self.through_the_window()
        self.assertEqual((answer["status"], answer["shown"]), (self.wording("declined"), [self.wording("declined")]))
        self.assertFalse(answer["closed"] or answer["failed"])


if __name__ == "__main__":
    unittest.main()
