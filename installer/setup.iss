; Inno Setup script for Downloader Pro
; Developed by Mynul Hasan. Copyright (c) 2026 Mynul Hasan. All rights reserved.
#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#define MyAppName "Downloader Pro"
#define MyAppExe "Downloader Pro.exe"
#define MyDeveloper "Mynul Hasan"

[Setup]
; same AppId as the old "YT Downloader" so this upgrades it in place
AppId={{6B7C2F4E-9A51-4C1B-8E3D-2F0A7D5E9C11}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyDeveloper}
AppCopyright=Copyright (C) 2026 Mynul Hasan
VersionInfoCompany={#MyDeveloper}
VersionInfoCopyright=Copyright (C) 2026 Mynul Hasan
VersionInfoDescription={#MyAppName} Setup
VersionInfoProductName={#MyAppName}
DefaultDirName={localappdata}\Programs\{#MyAppName}
UsePreviousAppDir=no
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\Output
OutputBaseFilename=Downloader-Pro-Setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExe}
UninstallDisplayName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "startup"; Description: "Start with Windows (needed for the Chrome Download button)"; GroupDescription: "Options:"

[InstallDelete]
; clean up the old "YT Downloader" install
Type: filesandordirs; Name: "{localappdata}\Programs\YT Downloader"
Type: files; Name: "{autoprograms}\YT Downloader.lnk"
Type: files; Name: "{autoprograms}\YT Downloader - Chrome extension folder.lnk"
Type: files; Name: "{autodesktop}\YT Downloader.lnk"

[Files]
Source: "..\dist\Downloader Pro\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"
Name: "{autoprograms}\{#MyAppName} - Chrome extension folder"; Filename: "{app}\extension"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "YTDownloader"; ValueType: none; Flags: deletevalue
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "DownloaderPro"; ValueData: """{app}\{#MyAppExe}"" --minimized"; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\{#MyAppExe}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "taskkill"; Parameters: "/F /IM ""{#MyAppExe}"""; Flags: runhidden; RunOnceId: "KillApp"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  R: Integer;
begin
  // stop the old "YT Downloader" so it frees the browser-link port
  Exec('taskkill', '/F /IM "YT Downloader.exe"', '', SW_HIDE, ewWaitUntilTerminated, R);
  Result := '';
end;
