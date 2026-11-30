; Marquee installer (Inno Setup 6.5 or newer). build.ps1 compiles it with
;   ISCC /DAppVersion=<version> desktop\marquee.iss
; from the folder build in dist\Marquee (PyInstaller, see marquee.spec).
;
; * Installs for the current user by default (no admin prompt), into
;   %LOCALAPPDATA%\Programs\Marquee; the "install for all users" choice is offered.
; * Upgrades in place: a running Marquee is asked to quit first (it lives in the
;   tray, so a plain "close the window" isn't enough), then the old files go.
; * Uninstalls from Settings -> Apps. Marquee's data (%LOCALAPPDATA%\Marquee) is
;   only deleted if you say so.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
; The numeric x.x.x.x form for the file's version info (a beta like 1.1.0b1 is 1.1.0.1):
; Inno Setup only takes digits there. build.ps1 passes it; it defaults to AppVersion.
#ifndef FileVersion
  #define FileVersion AppVersion
#endif
#define AppName "Marquee"
#define AppExe "Marquee.exe"

[Setup]
AppId={{8E2C5B7A-4F1D-4C3B-9A61-2D7F0E5B9C13}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Desync Studios
AppCopyright=© 2026 Desync Studios
AppComments=A live admin console and Discord bot for your Jellyfin server
VersionInfoVersion={#FileVersion}
VersionInfoDescription=Marquee Setup
VersionInfoProductName={#AppName}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\dist
OutputBaseFilename=MarqueeSetup-{#AppVersion}
SetupIconFile=marquee.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern dynamic
WizardImageFile=build\installer\wizard-100.bmp,build\installer\wizard-150.bmp,build\installer\wizard-200.bmp
WizardSmallImageFile=build\installer\small-100.bmp,build\installer\small-150.bmp,build\installer\small-200.bmp
WizardImageAlphaFormat=defined
Compression=lzma2/ultra64
SolidCompression=yes
; Marquee is closed by the [Code] below (Restart Manager can't reach a tray app).
CloseApplications=no
RestartApplications=no
SetupLogging=yes
ShowLanguageDialog=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"

[Messages]
WelcomeLabel2=This installs [name/ver] on this PC.%n%nMarquee runs wherever Jellyfin runs: right here on this PC, or on the server next to it. You choose when it first opens.
FinishedLabel=Marquee is installed. Open it from the Start menu any time.

[Tasks]
Name: "desktopicon"; Description: "Add a desktop shortcut"; Flags: unchecked
Name: "autostart"; Description: "Start Marquee with Windows (needed only when Marquee runs on this PC, to keep the bot online)"; Flags: unchecked

[InstallDelete]
; An upgrade replaces the whole app folder, so no file from an older version lingers.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Marquee\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "Marquee.Desktop"; Comment: "A live admin console and Discord bot for your Jellyfin server"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "Marquee.Desktop"; Tasks: desktopicon

[Registry]
; The same value Marquee's own "Start with Windows" switch writes.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#AppName}"; ValueData: """{app}\{#AppExe}"" --background"; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#AppExe}"; Description: "Open Marquee"; Flags: nowait postinstall skipifsilent
; An update started from Marquee's own Updates screen runs Setup with /SILENT /relaunch=1:
; open Marquee again when it's done.
Filename: "{app}\{#AppExe}"; Parameters: "--updated"; Flags: nowait runasoriginaluser; Check: RelaunchAfterUpdate

[Code]
const
  APP_MUTEX = 'Local\MarqueeDesktop';      { held by a running Marquee }
  QUIT_EVENT = 'Local\MarqueeDesktopQuit';  { Marquee quits cleanly when this is set }
  WEBVIEW2 = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  SYNCHRONIZE = $00100000;
  EVENT_MODIFY_STATE = $0002;

function OpenMutex(dwDesiredAccess: DWORD; bInheritHandle: BOOL; lpName: string): THandle;
  external 'OpenMutexW@kernel32.dll stdcall';
function OpenEvent(dwDesiredAccess: DWORD; bInheritHandle: BOOL; lpName: string): THandle;
  external 'OpenEventW@kernel32.dll stdcall';
function SetEvent(hEvent: THandle): BOOL;
  external 'SetEvent@kernel32.dll stdcall';
function CloseHandle(hObject: THandle): BOOL;
  external 'CloseHandle@kernel32.dll stdcall';

function MarqueeRunning(): Boolean;
var
  h: THandle;
begin
  h := OpenMutex(SYNCHRONIZE, False, APP_MUTEX);
  Result := h <> 0;
  if Result then
    CloseHandle(h);
end;

function RelaunchAfterUpdate(): Boolean;
begin
  Result := WizardSilent() and (ExpandConstant('{param:relaunch|0}') = '1');
end;

{ Ask a running Marquee to quit, and wait up to 30 s for it to finish (the bot and web server stop cleanly first). }
function CloseMarquee(): Boolean;
var
  h: THandle;
  i: Integer;
begin
  Result := True;
  if not MarqueeRunning() then
    Exit;
  Log('Marquee is running: asking it to quit');
  h := OpenEvent(EVENT_MODIFY_STATE, False, QUIT_EVENT);
  if h <> 0 then
  begin
    SetEvent(h);
    CloseHandle(h);
  end;
  for i := 1 to 150 do
  begin
    if not MarqueeRunning() then
      Exit;
    Sleep(200);
  end;
  Result := not MarqueeRunning();
end;

function HasPv(Root: Integer; Key: String): Boolean;
var
  v: String;
begin
  Result := RegQueryStringValue(Root, Key, 'pv', v) and (v <> '') and (v <> '0.0.0.0');
end;

{ Marquee's window is Microsoft Edge WebView2, part of Windows 11 and most Windows 10 PCs. }
function WebView2Installed(): Boolean;
begin
  Result := HasPv(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\' + WEBVIEW2)
         or HasPv(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\' + WEBVIEW2)
         or HasPv(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\' + WEBVIEW2);
end;

function InitializeSetup(): Boolean;
begin
  Result := True;
  if not WebView2Installed() then
    Result := SuppressibleMsgBox(
      'Marquee shows its window with the Microsoft Edge WebView2 Runtime, which this PC doesn''t seem to have.' + #13#10#13#10 +
      'You can get it free from Microsoft (search for "WebView2 Runtime"), before or after installing.' + #13#10#13#10 +
      'Install Marquee anyway?', mbConfirmation, MB_YESNO, IDYES) = IDYES;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not CloseMarquee() then
    Result := 'Marquee is still running and didn''t close. Quit it from its tray icon, then press Back and Next.';
end;

function InitializeUninstall(): Boolean;
begin
  Result := True;
  if not CloseMarquee() then
  begin
    SuppressibleMsgBox('Marquee is still running and didn''t close. Quit it from its tray icon, then uninstall again.',
      mbError, MB_OK, IDOK);
    Result := False;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  data: String;
begin
  if CurUninstallStep = usUninstall then
    { Marquee's own "Start with Windows" switch may have set this. }
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', '{#AppName}');
  if CurUninstallStep = usPostUninstall then
  begin
    data := ExpandConstant('{localappdata}\Marquee');
    if DirExists(data) then
      if SuppressibleMsgBox('Also delete Marquee''s data from this PC?' + #13#10#13#10 +
          'That is its database (watch history, templates, panels), backups and settings, in ' + data + '.' + #13#10#13#10 +
          'Keep it if you might install Marquee again: everything will be where you left it.',
          mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
        DelTree(data, True, True, True);
  end;
end;
