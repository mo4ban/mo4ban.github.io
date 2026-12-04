; 산림사업 통합 설치 파일 (Inno Setup 6) — 빌드: ISCC /DAppVersion=1.0.0 packaging\installer.iss
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define AppName "산림사업 통합"
#define AppExe "산림사업통합.exe"

[Setup]
AppId={{6C1E4E0B-6F3B-4C8A-9E52-3F5B0D7A1C21}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=회사 내부용
DefaultDirName={autopf}\산림사업통합
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\installer
OutputBaseFilename=ForestSuite-Setup-{#AppVersion}
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force
RestartApplications=no
UsePreviousAppDir=yes
UsePreviousTasks=yes
; 새 버전을 설치할 때 이전 버전은 '앱 제거' 목록에 한 줄만 남는다 (같은 AppId 로 덮어씀)
UninstallDisplayName={#AppName}
VersionInfoVersion={#AppVersion}

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
Name: "desktopicon"; Description: "바탕화면에 바로가기 만들기"; GroupDescription: "바로가기:"

[InstallDelete]
; 이전 버전 프로그램 파일을 먼저 지우고 새로 깐다 (남은 옛 파일이 섞이지 않게). 설정·키·결과물은 사용자 폴더에 있어 지워지지 않음
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\{#AppExe}"

[Files]
Source: "..\dist\산림사업통합\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; WebView2 설치기 (빌드 때 Microsoft 에서 받아 넣음) — 이 PC에 없을 때만 풀어서 실행
Source: "MicrosoftEdgeWebview2Setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: NeedsWebView2

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "화면 구성 요소(Microsoft Edge WebView2)를 설치하는 중입니다. 잠시 기다려 주세요..."; Flags: waituntilterminated; Check: NeedsWebView2
Filename: "{app}\{#AppExe}"; Description: "지금 {#AppName} 실행"; Flags: nowait postinstall skipifsilent
; 앱 안 업데이트(/UPDATE=1)로 조용히 설치했을 때는 끝나면 프로그램을 다시 켠다
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: IsUpdate

[Code]
function IsUpdate(): Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;

const UNINST = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{6C1E4E0B-6F3B-4C8A-9E52-3F5B0D7A1C21}_is1';

// 실행 중인 프로그램을 닫는다
procedure CloseRunning();
var r: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM {#AppExe} /T', '', SW_HIDE, ewWaitUntilTerminated, r);
end;

// 예전 설치 방식(관리자 권한, 모든 사용자)으로 깔린 이전 버전이 있으면 조용히 지운다
procedure RemoveOldAdminInstall();
var u: String; r: Integer;
begin
  if RegQueryStringValue(HKLM, UNINST, 'UninstallString', u) or
     RegQueryStringValue(HKLM64, UNINST, 'UninstallString', u) then
  begin
    u := RemoveQuotes(u);
    if FileExists(u) then
      ShellExec('runas', u, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, r);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  CloseRunning();
  RemoveOldAdminInstall();
  Result := '';
end;

// 화면을 띄우는 Microsoft Edge WebView2 런타임 (Edge 브라우저와 별개). 없으면 위 [Run] 에서 자동 설치.
function HasWebView2(): Boolean;
var v: String;
begin
  Result :=
    RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', v) or
    RegQueryStringValue(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', v) or
    RegQueryStringValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', v);
  Result := Result and (v <> '') and (v <> '0.0.0.0');
end;

function NeedsWebView2(): Boolean;
begin
  Result := not HasWebView2();
end;

// 자동 설치가 실패했을 때만 (예: 인터넷 끊김) 내려받기 페이지 안내
procedure CurStepChanged(CurStep: TSetupStep);
var r: Integer;
begin
  if (CurStep = ssPostInstall) and not HasWebView2() then
    if MsgBox('화면 구성 요소(Microsoft Edge WebView2)를 자동으로 설치하지 못했습니다. 인터넷 연결을 확인해 주세요.' + #13#10 +
              '지금 내려받기 페이지를 열까요? (Evergreen Bootstrapper 를 받아 실행하면 됩니다)', mbConfirmation, MB_YESNO) = IDYES then
      ShellExec('open', 'https://developer.microsoft.com/microsoft-edge/webview2/', '', '', SW_SHOWNORMAL, ewNoWait, r);
end;
