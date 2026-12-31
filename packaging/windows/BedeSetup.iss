; Bede Setup — Inno Setup script. Same scope as the WiX MSI it replaced: a
; small installer whose only job is landing Setup-Bede.ps1 on disk and
; giving the family a shortcut to run it. All engine / Ollama /
; repo-download / wizard-launching logic lives in that script (see its own
; header comment and docs/WINDOWS_INSTALLER.md) — deliberately NOT
; reimplemented here, the same "don't reimplement the wizard" principle
; setup-gui.command/.sh already follow for macOS/Linux.
;
; Inno Setup chosen over WiX/MSI specifically for its default wizard UI
; (License -> Destination -> Start Menu Folder -> Additional Tasks ->
; Install progress) — a better match for this project's actual audience
; (a family, not an IT department) than MSI's enterprise-oriented features
; (GPO deployment, SCCM/Intune) that Bede has no use for. See
; docs/WINDOWS_INSTALLER.md.

#define MyAppName "Bede Setup"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "Agnus Dei Technologies, LLC"
#define MyAppURL "https://github.com/agnusdei-ai/bede"

[Setup]
AppId={{7B1F2B3E-9C4A-4D5E-8F6A-1A2B3C4D5E6F}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={localappdata}\Bede
DefaultGroupName=Bede
DisableProgramGroupPage=no
; Bede's engine (BedeEngine.ps1) needs WSL 2: 64-bit Windows 10 version 2004
; or later, or Windows 11 — genuine 32-bit Windows can't run Bede at all regardless of what
; this installer itself would allow. Refusing up front here is more honest
; than letting the wizard open and fail confusingly partway through.
ArchitecturesAllowed=x64compatible
MinVersion=10.0.19041
; Per-user install (no admin prompt for the shell itself) — BedeEngine.ps1
; requests elevation on its own, only to turn on WSL when it is off and to
; let home devices through Windows Firewall. Same rationale the WiX version's Scope="perUser" had.
PrivilegesRequired=lowest
LicenseFile=..\..\LICENSE
OutputDir=Output
OutputBaseFilename=BedeSetup
SetupIconFile=assets\bede.ico
WizardStyle=modern
; Resizable and at Inno Setup's own size: the modern wizard is DPI aware, and
; at every display-scaling level Windows offers for a 1280 x 720 or larger
; screen it fits (1366 x 768 at 125% leaves about 1093 x 574 usable; the
; wizard needs about 596 x 463). See packaging/tests/test_installer_window_fits_the_screen.py.
WizardResizable=yes
WizardSmallImageFile=assets\bede-wizard-small.bmp
UninstallDisplayIcon={app}\bede.ico
Compression=lzma2
SolidCompression=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "Setup-Bede.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "BedeControl.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "BedeEngine.ps1"; DestDir: "{app}"; Flags: ignoreversion
; Bede's engine, built by engine\build.sh in the same workflow run.
Source: "engine-build\bede-engine.tar.gz"; DestDir: "{app}"; Flags: ignoreversion nocompression
Source: "engine-build\bede-engine.sha256"; DestDir: "{app}"; Flags: ignoreversion
Source: "engine-build\engine-licenses.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "assets\bede.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Bede"; Filename: "powershell.exe"; Parameters: "-NoLogo -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\BedeControl.ps1"""; WorkingDir: "{app}"; IconFilename: "{app}\bede.ico"
Name: "{group}\Bede Setup"; Filename: "powershell.exe"; Parameters: "-NoLogo -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\BedeControl.ps1"" -Action Setup"; WorkingDir: "{app}"; IconFilename: "{app}\bede.ico"
Name: "{group}\Help me sign in to Bede"; Filename: "powershell.exe"; Parameters: "-NoLogo -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\BedeControl.ps1"" -Action SignInHelp"; WorkingDir: "{app}"; IconFilename: "{app}\bede.ico"
Name: "{group}\Back up Bede"; Filename: "powershell.exe"; Parameters: "-NoLogo -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\BedeControl.ps1"" -Action Backup"; WorkingDir: "{app}"; IconFilename: "{app}\bede.ico"
Name: "{group}\Restore Bede"; Filename: "powershell.exe"; Parameters: "-NoLogo -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\BedeControl.ps1"" -Action Restore"; WorkingDir: "{app}"; IconFilename: "{app}\bede.ico"
Name: "{group}\Uninstall Bede Setup"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Bede"; Filename: "powershell.exe"; Parameters: "-NoLogo -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\BedeControl.ps1"""; WorkingDir: "{app}"; IconFilename: "{app}\bede.ico"; Tasks: desktopicon

[Run]
; The classic Inno "launch after Finish" checkbox — unchecked by default so
; a family who just wants the shortcut for later isn't forced through the
; whole engine/Ollama flow immediately.
Filename: "powershell.exe"; Parameters: "-NoLogo -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\BedeControl.ps1"" -Action Setup"; WorkingDir: "{app}"; Description: "Launch Bede Setup now"; Flags: postinstall nowait skipifsilent unchecked
