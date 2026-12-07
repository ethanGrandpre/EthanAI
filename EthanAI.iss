#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
[Setup]
AppId={{A70A5720-C2AB-47EE-9DE7-7DABD418DB96}
AppName=EthanAI
AppVersion={#MyAppVersion}
AppPublisher=EthanAI
AppPublisherURL=https://github.com/ethanGrandpre/EthanAI
DefaultDirName={localappdata}\Programs\EthanAI
DefaultGroupName=EthanAI
DisableProgramGroupPage=yes
DisableDirPage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=release
OutputBaseFilename=EthanAI-Setup
SetupIconFile=ethanai\assets\ethanai.ico
UninstallDisplayIcon={app}\EthanAI.exe
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
VersionInfoVersion={#MyAppVersion}
VersionInfoDescription=EthanAI Setup

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "dist\EthanAI\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\EthanAI"; Filename: "{app}\EthanAI.exe"; AppUserModelID: "EthanAI.Desktop"
Name: "{userdesktop}\EthanAI"; Filename: "{app}\EthanAI.exe"; Tasks: desktopicon; AppUserModelID: "EthanAI.Desktop"

[Run]
Filename: "{app}\EthanAI.exe"; Description: "Launch EthanAI"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpWelcome then
  begin
    if FileExists(ExpandConstant('{localappdata}\Programs\Ollama\ollama.exe')) or
       FileExists(ExpandConstant('{autopf}\Ollama\ollama.exe')) then
      WizardForm.WelcomeLabel2.Caption := WizardForm.WelcomeLabel2.Caption + #13#10#13#10 + 'Ollama was detected.'
    else
      WizardForm.WelcomeLabel2.Caption := WizardForm.WelcomeLabel2.Caption + #13#10#13#10 + 'EthanAI can guide you through Ollama setup when you first open the app.';
  end;
end;
