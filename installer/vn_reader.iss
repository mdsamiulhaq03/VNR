; Inno Setup script for VN Reader (https://jrsoftware.org/isinfo.php).
; Built by build_installer.bat:  iscc /DAppVersion=<version> installer\vn_reader.iss
; It wraps the PyInstaller folder build in dist-new\onedir\VN Reader.

#ifndef AppVersion
  #define AppVersion "0.0"
#endif
#define AppName "VN Reader"
#define AppExe "VN Reader.exe"
#define BuildDir "..\dist-new\onedir\VN Reader"

[Setup]
AppId={{6E0B5A3C-5B8E-4D8B-9C41-7A1F0C2D9E11}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=VN Reader
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Installs for the current user by default (no administrator needed); the user may
; choose "all users" in the dialog.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist-new\installer
OutputBaseFilename=VN-Reader-Setup-{#AppVersion}
SetupIconFile=..\assets\vnr.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; VN Reader allows one copy at a time (this mutex, see app/single_instance.py): setup and
; uninstall ask to close it.
AppMutex=Local\VNReader.SingleInstance
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#BuildDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

; Settings, voices, history and the saved takes live in %APPDATA%\VNReader, not in the
; install folder: neither an update nor an uninstall touches them. (Nothing here deletes
; that folder, on purpose: it is the player's history.)
