; Bede source-free Windows release-candidate installer.
; Bundles only the verified operator manifest and bootstrap, never source code.
; Installer signing is performed separately, after explicit owner approval.
; Build via build-bede-operator.yml using the same exact SHA as the Mac DMG.
#define MyAppName "Bede Installer"
#define MyAppVersion "0.1.0"
#define MyAppPublisher "Agnus Dei Technologies, LLC"
#define MyAppURL "https://agnusdei.ai"

[Setup]
AppId={{9A5E5DB4-7802-41D1-B6D0-44D2F8AD4A90}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={localappdata}\Bede\ReleaseCandidate
DefaultGroupName=Bede
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Bede's engine needs WSL 2.
MinVersion=10.0.19041
OutputDir=Output
OutputBaseFilename=BedeRelease
SetupIconFile=assets\bede.ico
UninstallDisplayIcon={app}\bede.ico
WizardStyle=modern
; Resizable and at Inno Setup's own size: the modern wizard is DPI aware, and
; at every display-scaling level Windows offers for a 1280 x 720 or larger
; screen it fits (1366 x 768 at 125% leaves about 1093 x 574 usable; the
; wizard needs about 596 x 463). See packaging/tests/test_installer_window_fits_the_screen.py.
WizardResizable=yes
WizardSmallImageFile=assets\bede-wizard-small.bmp
Compression=lzma2
SolidCompression=yes
LicenseFile=..\..\LICENSE
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
; Populated by the packaging CI job from the SHA-pinned Linux/amd64
; Standard operator artifact. No source checkout or mutable image tag.
Source: "release-payload\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "BedeControl.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "BedeEngine.ps1"; DestDir: "{app}"; Flags: ignoreversion
; Bede's engine, built by engine\build.sh in the same workflow run.
Source: "engine-build\bede-engine.tar.gz"; DestDir: "{app}"; Flags: ignoreversion nocompression
Source: "engine-build\bede-engine.sha256"; DestDir: "{app}"; Flags: ignoreversion
Source: "engine-build\engine-licenses.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "assets\bede.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; BedeControl.ps1 is the one window a family sees; it runs Install-Bede.ps1
; hidden and offers "Help me sign in".
Name: "{group}\Bede"; Filename: "powershell.exe"; Parameters: "-NoLogo -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\BedeControl.ps1"""; WorkingDir: "{app}"; IconFilename: "{app}\bede.ico"
Name: "{group}\Help me sign in to Bede"; Filename: "powershell.exe"; Parameters: "-NoLogo -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\BedeControl.ps1"" -Action SignInHelp"; WorkingDir: "{app}"; IconFilename: "{app}\bede.ico"
Name: "{group}\Back up Bede"; Filename: "powershell.exe"; Parameters: "-NoLogo -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\BedeControl.ps1"" -Action Backup"; WorkingDir: "{app}"; IconFilename: "{app}\bede.ico"
Name: "{group}\Restore Bede"; Filename: "powershell.exe"; Parameters: "-NoLogo -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\BedeControl.ps1"" -Action Restore"; WorkingDir: "{app}"; IconFilename: "{app}\bede.ico"
Name: "{autodesktop}\Bede"; Filename: "powershell.exe"; Parameters: "-NoLogo -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\BedeControl.ps1"""; WorkingDir: "{app}"; IconFilename: "{app}\bede.ico"; Tasks: desktopicon

[Run]
; Explicit opt-in; merely installing the shell cannot start the engine or store data.
Filename: "powershell.exe"; Parameters: "-NoLogo -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{app}\BedeControl.ps1"" -Action Install"; WorkingDir: "{app}"; Description: "Start guided Bede setup"; Flags: postinstall nowait skipifsilent unchecked
