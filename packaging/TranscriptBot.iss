; Bộ cài đặt Windows cho TranscriptBot (Inno Setup 6).
; Không chạy trực tiếp: dùng  python packaging/build.py  (truyền AppVersion/SourceDir/OutputDir).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\TranscriptBot"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

[Setup]
AppId={{6F3E2B7A-5C1D-4E8B-9A2F-7D4C3B1E0A95}
AppName=TranscriptBot
AppVersion={#AppVersion}
AppVerName=TranscriptBot {#AppVersion}
AppPublisher=TranscriptBot
DefaultDirName={autopf}\TranscriptBot
DefaultGroupName=TranscriptBot
DisableProgramGroupPage=yes
; Mặc định cài cho người dùng hiện tại (không cần quyền admin); có thể chọn cài cho mọi người dùng
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=TranscriptBot-Setup-{#AppVersion}-windows-x64
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\TranscriptBot.exe
UninstallDisplayName=TranscriptBot {#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
en.DesktopIcon=Tạo biểu tượng trên Desktop (Create a desktop shortcut)
en.LaunchApp=Mở TranscriptBot ngay (Launch TranscriptBot)

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\TranscriptBot"; Filename: "{app}\TranscriptBot.exe"; Comment: "YouTube Transcript Bot"
Name: "{group}\{cm:UninstallProgram,TranscriptBot}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\TranscriptBot"; Filename: "{app}\TranscriptBot.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\TranscriptBot.exe"; Description: "{cm:LaunchApp}"; Flags: nowait postinstall skipifsilent

; Gỡ cài đặt KHÔNG xóa Documents\TranscriptBot (transcript và cache của người dùng)
[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
