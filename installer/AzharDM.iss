; AzharDM.iss — Professional One-Click Windows Installer for Azhar Download Manager
; Bundles AzharDM.exe + Qt6 runtime + yt-dlp + FFmpeg + QuickJS + Chrome/Edge Extension

#define MyAppName "Azhar Download Manager"
#define MyAppShortName "Azhar DM"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "Azhar"
#define MyAppExeName "AzharDM.exe"
#define BuildSource "..\release\AzharDM-Portable"

; Optional: After publishing extension-packages\AzharDM-Microsoft-Edge-Extension.zip
; to Microsoft Edge Add-ons Store (Free) or Chrome Web Store, paste the 32-char Store
; Extension IDs below (and in adm\browser_integration.py) and re-run scripts\build.ps1.
; Both Online Store auto-prompt AND Offline Load Unpacked modes will work simultaneously!
#define EdgeStoreExtId "plkfkbdjadacdeaknfcbocopkimcfhci"
#define ChromeStoreExtId ""

[Setup]
AppId={{8F3D9C1E-2B4A-4D7E-9A11-AZHARDM10001}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\AzharDM
DefaultGroupName={#MyAppName}
OutputDir=..\release
OutputBaseFilename=AzharDM-Setup-{#MyAppVersion}
SetupIconFile=..\assets\azhar.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}

; Default or custom install location, zero admin password required
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DisableDirPage=no
DisableProgramGroupPage=yes
DisableReadyPage=yes
DisableWelcomePage=no
WizardStyle=modern
WizardResizable=no

; High compression & clean upgrades
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Shortcuts && Pinning:"
Name: "startmenuicon"; Description: "Add to &Start Menu"; GroupDescription: "Shortcuts && Pinning:"
Name: "taskbarpin"; Description: "Pin to &Taskbar (if supported by Windows)"; GroupDescription: "Shortcuts && Pinning:"
Name: "nativehost"; Description: "Register &Browser Integration Native Host (Chrome, Edge, Firefox)"; GroupDescription: "Browser Integration:"
Name: "autostart"; Description: "Start {#MyAppName} minimized in System Tray with Windows (recommended for instant browser capture)"; GroupDescription: "Startup:"

[Files]
Source: "{#BuildSource}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\assets\azhar.ico"; Tasks: startmenuicon
Name: "{autoprograms}\Azhar DM Browser Integration Guide (PDF)"; Filename: "{app}\Extension Integration Guide\AzharDM-Browser-Integration-Guide.pdf"; Tasks: startmenuicon
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\assets\azhar.ico"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "AzharDownloadManager"; ValueData: """{app}\{#MyAppExeName}"" --minimized"; Flags: uninsdeletevalue; Tasks: autostart
Root: HKCU; Subkey: "Software\Google\Chrome\NativeMessagingHosts\com.azhar.dm"; ValueType: string; ValueName: ""; ValueData: "{userappdata}\AzharDM\native_host\com.azhar.dm.chromium.json"; Flags: uninsdeletekey; Tasks: nativehost
Root: HKCU; Subkey: "Software\Microsoft\Edge\NativeMessagingHosts\com.azhar.dm"; ValueType: string; ValueName: ""; ValueData: "{userappdata}\AzharDM\native_host\com.azhar.dm.chromium.json"; Flags: uninsdeletekey; Tasks: nativehost
Root: HKCU; Subkey: "Software\BraveSoftware\Brave-Browser\NativeMessagingHosts\com.azhar.dm"; ValueType: string; ValueName: ""; ValueData: "{userappdata}\AzharDM\native_host\com.azhar.dm.chromium.json"; Flags: uninsdeletekey; Tasks: nativehost
Root: HKCU; Subkey: "Software\Mozilla\NativeMessagingHosts\com.azhar.dm"; ValueType: string; ValueName: ""; ValueData: "{userappdata}\AzharDM\native_host\com.azhar.dm.firefox.json"; Flags: uninsdeletekey; Tasks: nativehost
#if EdgeStoreExtId != ""
Root: HKCU; Subkey: "Software\Microsoft\Edge\Extensions\{#EdgeStoreExtId}"; ValueType: string; ValueName: "update_url"; ValueData: "https://edge.microsoft.com/extensionwebstorebase/v1/crx"; Flags: uninsdeletekey; Tasks: nativehost
#endif
#if ChromeStoreExtId != ""
Root: HKCU; Subkey: "Software\Google\Chrome\Extensions\{#ChromeStoreExtId}"; ValueType: string; ValueName: "update_url"; ValueData: "https://clients2.google.com/service/update2/crx"; Flags: uninsdeletekey; Tasks: nativehost
#endif

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Extension Integration Guide\AzharDM-Browser-Integration-Guide.pdf"; Description: "Open Extension Integration Guide (PDF)"; Flags: shellexec nowait postinstall skipifsilent

[Code]
procedure TryShellPinVerb(const TargetDir, TargetFile, VerbKeyword: String);
var
  Shell, Folder, FolderItem, Verbs, Verb: Variant;
  I: Integer;
  VerbName: String;
begin
  try
    Shell := CreateOleObject('Shell.Application');
    Folder := Shell.NameSpace(TargetDir);
    if VarIsNull(Folder) or VarIsEmpty(Folder) then Exit;
    FolderItem := Folder.ParseName(TargetFile);
    if VarIsNull(FolderItem) or VarIsEmpty(FolderItem) then Exit;
    Verbs := FolderItem.Verbs;
    for I := 0 to Verbs.Count - 1 do
    begin
      Verb := Verbs.Item(I);
      VerbName := Lowercase(String(Verb.Name));
      StringChangeEx(VerbName, '&', '', True);
      if Pos(Lowercase(VerbKeyword), VerbName) > 0 then
      begin
        Verb.DoIt;
        Exit;
      end;
    end;
  except
  end;
end;

procedure WriteNativeHostFiles();
var
  HostDir, BatPath, ChromiumJson, FirefoxJson, EscBat, AllowedOrigins: String;
begin
  HostDir := ExpandConstant('{userappdata}\AzharDM\native_host');
  ForceDirectories(HostDir);
  BatPath := HostDir + '\azhar_dm_native_host.bat';
  SaveStringToFile(BatPath, '@echo off' + #13#10 + '"' + ExpandConstant('{app}\{#MyAppExeName}') + '" --native-host %*' + #13#10, False);

  EscBat := BatPath;
  StringChangeEx(EscBat, '\', '\\', True);

  // Whitelist Offline Load Unpacked ID (C:\Program Files\AzharDM\extension) AND any Official Store IDs
  AllowedOrigins := '"chrome-extension://fplaogomcjnplfaophmbdpjjifbcpcoc/"';
#if EdgeStoreExtId != ""
  AllowedOrigins := AllowedOrigins + ', "chrome-extension://{#EdgeStoreExtId}/"';
#endif
#if ChromeStoreExtId != ""
  AllowedOrigins := AllowedOrigins + ', "chrome-extension://{#ChromeStoreExtId}/"';
#endif

  ChromiumJson := '{' + #13#10 +
    '  "name": "com.azhar.dm",' + #13#10 +
    '  "description": "Azhar Download Manager Native Messaging Host",' + #13#10 +
    '  "path": "' + EscBat + '",' + #13#10 +
    '  "type": "stdio",' + #13#10 +
    '  "allowed_origins": [' + AllowedOrigins + ']' + #13#10 +
    '}';
  FirefoxJson := '{' + #13#10 +
    '  "name": "com.azhar.dm",' + #13#10 +
    '  "description": "Azhar Download Manager Native Messaging Host",' + #13#10 +
    '  "path": "' + EscBat + '",' + #13#10 +
    '  "type": "stdio",' + #13#10 +
    '  "allowed_extensions": ["azhar-dm@azhar.tools"]' + #13#10 +
    '}';

  SaveStringToFile(HostDir + '\com.azhar.dm.chromium.json', ChromiumJson, False);
  SaveStringToFile(HostDir + '\com.azhar.dm.firefox.json', FirefoxJson, False);
end;

procedure CopyGuideToDownloads();
var
  DownloadsDir, GuideDir, SrcPdf, DestPdf: String;
begin
  if not RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders', '{374DE290-123F-4565-9164-39C4925E467B}', DownloadsDir) then
    DownloadsDir := ExpandConstant('{%USERPROFILE}\Downloads');
  if DownloadsDir = '' then
    DownloadsDir := ExpandConstant('{%USERPROFILE}\Downloads');
  GuideDir := DownloadsDir + '\Azhar Download Manager\Extension Integration Guide';
  ForceDirectories(GuideDir);
  SrcPdf := ExpandConstant('{app}\Extension Integration Guide\AzharDM-Browser-Integration-Guide.pdf');
  DestPdf := GuideDir + '\AzharDM-Browser-Integration-Guide.pdf';
  if FileExists(SrcPdf) then
    CopyFile(SrcPdf, DestPdf, False);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    CopyGuideToDownloads();
    if WizardIsTaskSelected('nativehost') then
      WriteNativeHostFiles();
    if WizardIsTaskSelected('taskbarpin') then
      TryShellPinVerb(ExpandConstant('{app}'), '{#MyAppExeName}', 'pin to taskbar');
    if WizardIsTaskSelected('startmenuicon') then
      TryShellPinVerb(ExpandConstant('{app}'), '{#MyAppExeName}', 'pin to start');
  end;
end;
