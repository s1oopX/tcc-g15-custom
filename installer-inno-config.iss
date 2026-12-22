; TCC-G15 Custom installer (Inno Setup)
; Based on the upstream tcc-g15 installer script by AlexIII (GPLv3)

#define MyAppName "Thermal Control Center Custom"
#define MyAppVersion "2.0.1"
#define MyAppPublisher "s1oopX"
#define MyAppURL "https://github.com/s1oopX/tcc-g15-custom"
#define MyAppExeName "tcc-g15.exe"
; New AppId so this build can coexist with / replace the upstream install
#define MyAppId "{{7D3B2E0A-6C4F-4B1E-9E2D-5A8C1F0B3E64}"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DisableProgramGroupPage=yes
LicenseFile=.\LICENSE
; The app needs admin to talk to the AWCC WMI interface
PrivilegesRequired=admin
OutputDir=.\dist-installer
OutputBaseFilename="tcc-g15-custom-setup-{#MyAppVersion}"
SetupIconFile=.\icons\gaugeIcon.ico
Compression=lzma
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "开机自动启动（登录时最小化到托盘）"; GroupDescription: "其他:"

[Files]
Source: ".\dist\tcc-g15\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: ".\dist\tcc-g15\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: ".\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: ".\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: ".\register-autostart.ps1"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; AfterInstall: SetElevationBit('{autodesktop}\{#MyAppName}.lnk')

[Registry]
; Pin the installer exe to the same elevation requirement the app needs
Root: HKLM; Subkey: "SOFTWARE\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers"; ValueType: string; ValueName: "{app}\{#MyAppExeName}"; ValueData: "RUNASADMIN"; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait skipifsilent

[UninstallRun]
; Remove the autostart task if it points at this install
Filename: "schtasks"; Parameters: "/Delete /TN TCC_Custom /F"; Flags: runhidden; RunOnceId: "DelAutostart"

[Code]
procedure SetElevationBit(Filename: string);
var
  Buffer: string;
  Stream: TStream;
begin
  Filename := ExpandConstant(Filename);
  Log('Setting elevation bit for ' + Filename);

  Stream := TFileStream.Create(FileName, fmOpenReadWrite);
  try
    Stream.Seek(21, soFromBeginning);
    SetLength(Buffer, 1);
    Stream.ReadBuffer(Buffer, 1);
    Buffer[1] := Chr(Ord(Buffer[1]) or $20);
    Stream.Seek(-1, soFromCurrent);
    Stream.WriteBuffer(Buffer, 1);
  finally
    Stream.Free;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  ScriptPath: String;
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('autostart') then
  begin
    // Register a logon task running at highest privilege, minimised to tray.
    // Done through the ScheduledTasks cmdlets because schtasks.exe /TR splits
    // unquoted paths containing spaces (e.g. "C:\Program Files\...").
    ScriptPath := ExpandConstant('{app}\register-autostart.ps1');
    if (not Exec('powershell.exe',
          '-NoProfile -ExecutionPolicy Bypass -File "' + ScriptPath + '"',
          '', SW_HIDE, ewWaitUntilTerminated, ResultCode)) or (ResultCode <> 0) then
      MsgBox('Could not register the autostart task (exit code ' + IntToStr(ResultCode) + ').' + #13#10 +
             'You can still run the app manually, or re-run this installer as administrator.',
             mbError, MB_OK);
  end;
end;
