; ============================================================
; LessonCut Inno Setup 安装脚本
; 产物：LessonCut-Setup-x64.exe
; 前置：先运行 scripts\build_app.bat 生成 build\dist\LessonCut\
; ============================================================

#define MyAppName "LessonCut 录课快剪"
#define MyAppShortName "LessonCut"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "LessonCut Team"
#define MyAppExeName "LessonCut.exe"

[Setup]
AppId={{6E3B8F4A-1D2C-4E5B-9F7A-8C1D2E3F4B5A}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppShortName}
DefaultGroupName={#MyAppShortName}
DisableProgramGroupPage=yes
OutputDir=..\build\installer
OutputBaseFilename=LessonCut-Setup-x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64
ArchitecturesAllowed=x64
PrivilegesRequired=admin
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
SetupIconFile=..\resources\app.ico

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加图标:"; Flags: unchecked

[Files]
; 整个 onedir 产物复制到 {app}
Source: "..\build\dist\LessonCut\*"; DestDir: "{app}"; \
    Flags: ignoreversion recursesubdirs createallsubdirs
; WebView2 Runtime Bootstrapper（缺失时静默安装）
Source: "MicrosoftEdgeWebview2Setup.exe"; DestDir: "{tmp}"; \
    Flags: dontcopy noencryption; Check: WebView2Missing

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; \
    Tasks: desktopicon

[Run]
; WebView2 兜底静默安装
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; Parameters: "/silent /install"; \
    StatusMsg: "正在安装 Edge WebView2 Runtime..."; Check: WebView2Missing; \
    Flags: waituntilterminated skipifsilent
; 安装完毕可选启动
Filename: "{app}\{#MyAppExeName}"; Description: "启动 {#MyAppName}"; \
    Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 卸载时删除应用目录（不动 %APPDATA%\LessonCut 用户配置）
Type: filesandordirs; Name: "{app}"

[Code]
{ ---------- WebView2 检测 ---------- }
function WebView2Missing(): Boolean;
var
  Version: string;
begin
  { 官方注册表位置：HKLM 或 HKCU }
  Result := True;
  if RegQueryStringValue(HKLM,
      'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}',
      'pv', Version) and (Version <> '') and (Version <> '0.0.0.0') then
    Result := False;
  if RegQueryStringValue(HKCU,
      'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}',
      'pv', Version) and (Version <> '') and (Version <> '0.0.0.0') then
    Result := False;
end;

function InitializeSetup(): Boolean;
begin
  if WebView2Missing() then
    ExtractTemporaryFile('MicrosoftEdgeWebview2Setup.exe');
  Result := True;
end;
