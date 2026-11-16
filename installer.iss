#define AppName "SM Chowking Team Desk"
#define AppVersion "1.0.0"
#define AppPublisher "SM Chowking Butuan"

[Setup]
AppId={{6B00A0C2-1BD4-43E0-97AC-956A4A36B128}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\SM Chowking Team Desk
DefaultGroupName={#AppName}
OutputDir=installer-output
OutputBaseFilename=SMChowkingTeamDesk-Setup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
Uninstallable=yes

[Files]
Source: "dist\SMChowkingTeamDesk.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\SMChowkingTeamDesk.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\SMChowkingTeamDesk.exe"

[Run]
Filename: "{app}\SMChowkingTeamDesk.exe"; Description: "Launch {#AppName}"; Flags: postinstall nowait skipifsilent
