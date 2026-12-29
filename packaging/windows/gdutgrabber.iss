; GDUTgrabber - Inno Setup 6 installer script
;
; Compiled by CI (and by scripts/build.py) through ISCC.exe. Required defines:
;   /DAppVersion=0.1.0            version string shown in the installer and file name
;   /DRepoRoot=C:\path\to\repo    absolute path of the repository root
; Optional defines:
;   /DWebView2Bootstrapper=C:\path\MicrosoftEdgeWebview2Setup.exe
;                                 embeds Microsoft's official Evergreen bootstrapper;
;                                 without it the installer only guides the user to the
;                                 download page when WebView2 is missing.
;
; The installer does NOT bundle the WebView2 Runtime itself: the Evergreen bootstrapper
; downloads and installs the runtime when the machine does not have it yet.
;
; NOTE: this file is saved as UTF-8 *with BOM* because it contains Chinese text.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef RepoRoot
  #define RepoRoot "..\.."
#endif
#ifndef WebView2Bootstrapper
  #define WebView2Bootstrapper ""
#endif

; Resolve the optional bootstrapper at compile time.
#define WebView2BootstrapperAvailable 0
#if Len(WebView2Bootstrapper) > 0
  #if FileExists(WebView2Bootstrapper)
    #define WebView2BootstrapperAvailable 1
  #endif
#endif

#define AppName "GDUTgrabber"
#define AppExeName "GDUTgrabber.exe"
#define AppPublisher "GDUTgrabber contributors"
#define AppURL "https://github.com/Oblivionis7999/GDUTgrabber"

[Setup]
; A fixed AppId keeps upgrades/uninstall entries consistent between versions.
AppId={{6C3F2D1E-9B4A-4E70-8D2C-5A1F7E9B3C64}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Per-user install (no administrator rights needed): {autopf} resolves to the
; user's program folder, shortcuts go to the user's Start Menu / Desktop.
PrivilegesRequired=lowest
OutputBaseFilename={#AppName}-{#AppVersion}-windows-x64-setup
OutputDir={#RepoRoot}\dist
SetupIconFile={#RepoRoot}\packaging\icons\gdutgrabber.ico
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Windows 10 22H2 (build 19045) or newer, 64-bit only.
MinVersion=10.0.19045
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no
SetupLogging=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#RepoRoot}\dist\{#AppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#RepoRoot}\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion
#if WebView2BootstrapperAvailable
Source: "{#WebView2Bootstrapper}"; DestDir: "{tmp}"; Flags: dontcopy deleteafterinstall
#endif

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
const
  { F3017226-FE2A-4295-8BDF-00C3A9A7E4C5 is Microsoft's fixed client GUID for the
    Evergreen WebView2 Runtime (documented under "Detect if WebView2 Runtime is installed"). }
  WebView2ClientGuid = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  WebView2DownloadURL = 'https://developer.microsoft.com/microsoft-edge/webview2/';
  WebView2BootstrapperName = 'MicrosoftEdgeWebview2Setup.exe';

function WebView2Version(const RootKey: Integer; const SubKey: String): String;
var
  Version: String;
begin
  Version := '';
  if RegQueryStringValue(RootKey, SubKey + '\Microsoft\EdgeUpdate\Clients\' + WebView2ClientGuid, 'pv', Version) then
    Result := Version
  else
    Result := '';
end;

function IsWebView2RuntimeInstalled(): Boolean;
var
  Version: String;
begin
  Result := False;

  { Machine-wide installs add the key under WOW6432Node (64-bit Windows) ... }
  Version := WebView2Version(HKLM64, 'SOFTWARE\WOW6432Node');
  if (Version <> '') and (Version <> '0.0.0.0') then
  begin
    Result := True;
    Exit;
  end;

  { ... or directly under SOFTWARE (newer / ARM-style layouts, some x64 builds) ... }
  Version := WebView2Version(HKLM64, 'SOFTWARE');
  if (Version <> '') and (Version <> '0.0.0.0') then
  begin
    Result := True;
    Exit;
  end;

  { ... and per-user installs register under HKCU. }
  Version := WebView2Version(HKCU, 'SOFTWARE');
  if (Version <> '') and (Version <> '0.0.0.0') then
  begin
    Result := True;
    Exit;
  end;
end;

function InstallWebView2Bootstrapper(): Boolean;
var
  ResultCode: Integer;
  BootstrapperPath: String;
begin
  Result := False;
#if WebView2BootstrapperAvailable
  { ExtractTemporaryFile is a procedure in Inno Setup 6: it raises an exception on
    failure; verify the extracted file exists before trying to run it. }
  ExtractTemporaryFile(WebView2BootstrapperName);
  BootstrapperPath := ExpandConstant('{tmp}\') + WebView2BootstrapperName;
  if not FileExists(BootstrapperPath) then
  begin
    Log('WebView2 bootstrapper could not be extracted.');
    Exit;
  end;
  Log('Running WebView2 Evergreen bootstrapper: ' + BootstrapperPath);
  if Exec(BootstrapperPath, '/silent /install', '', SW_SHOW, ewWaitUntilTerminated, ResultCode) then
  begin
    Log(Format('WebView2 bootstrapper finished with exit code %d.', [ResultCode]));
    Result := IsWebView2RuntimeInstalled();
  end
  else
    Log('Could not start the WebView2 bootstrapper.');
#else
  Log('This installer was built without an embedded WebView2 bootstrapper.');
#endif
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ErrorCode: Integer;
begin
  Result := '';

  if IsWebView2RuntimeInstalled() then
    Exit;

  if MsgBox(
    'GDUTgrabber 需要 Microsoft Edge WebView2 运行时才能显示应用窗口。' + #13#10 +
    '当前系统尚未检测到该运行时（Windows 11 通常已自带）。' + #13#10#13#10 +
    '是否现在自动下载并安装？安装过程需要连接互联网。',
    mbConfirmation, MB_YESNO) <> IDYES then
  begin
    MsgBox(
      '安装已取消。' + #13#10 +
      '你可以稍后手动安装 WebView2 运行时，再重新运行本安装程序：' + #13#10 +
      WebView2DownloadURL, mbInformation, MB_OK);
    Result := '未安装 Microsoft Edge WebView2 运行时，无法继续安装 GDUTgrabber。';
    Exit;
  end;

  if InstallWebView2Bootstrapper() then
  begin
    MsgBox('WebView2 运行时已安装完成。', mbInformation, MB_OK);
    Exit;
  end;

#if WebView2BootstrapperAvailable
  MsgBox(
    'WebView2 运行时的自动安装未完成（可能已取消，或当前账户无权安装）。' + #13#10 +
    '请手动安装后重新运行本安装程序：' + #13#10 + WebView2DownloadURL,
    mbError, MB_OK);
  Result := '未能安装 Microsoft Edge WebView2 运行时。请手动安装后重试。';
#else
  { No bootstrapper embedded: open the download page in the default browser and stop. }
  ShellExec('open', WebView2DownloadURL, '', '', SW_SHOWNORMAL, ewNoWait, ErrorCode);
  MsgBox(
    '本安装包未内置 WebView2 安装器，已在浏览器中打开下载页面。' + #13#10 +
    '请下载并安装 "Evergreen Bootstrapper"（或 "Evergreen Standalone Installer"），' + #13#10 +
    '安装完成后重新运行本安装程序。',
    mbInformation, MB_OK);
  Result := '请先安装 Microsoft Edge WebView2 运行时，然后重新运行本安装程序。';
#endif
end;
