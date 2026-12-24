; VideoLibraryOptimizer - installateur Windows (Inno Setup 6)
; Emballe le paquet portable (dist\VideoLibraryOptimizer-portable) :
;   pwsh packaging/build_portable.ps1
;   iscc /DAppVersion=0.1.9 packaging\windows\installer.iss
; Installation par utilisateur, sans droits administrateur : le dossier reste
; modifiable (base de donnees data\, travail work\, ffmpeg telecharge).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "VideoLibraryOptimizer"
#define Src "..\..\dist\VideoLibraryOptimizer-portable"
#define Launch "-m vlo.main --open-browser --supervise"

[Setup]
AppId={{6E0B5C0A-6D0F-4F5B-9C8E-5A1B7F3D2C41}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=CWARPED
AppPublisherURL=https://github.com/CWARPED/VideoLibraryOptimizer
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=VideoLibraryOptimizer-setup
SetupIconFile=vlo.ico
UninstallDisplayIcon={app}\vlo.ico
LicenseFile=..\..\LICENSE
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=no

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "autostart"; Description: "Lancer VideoLibraryOptimizer au démarrage de Windows (en arrière-plan)"
Name: "lan"; Description: "Autoriser l'accès depuis le téléphone et les autres appareils du réseau (mot de passe demandé)"; Flags: unchecked
Name: "desktopicon"; Description: "Créer un raccourci sur le Bureau"; Flags: unchecked

[Files]
Source: "{#Src}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "vlo.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "stop.ps1"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; pythonw = pas de fenetre console. Un second lancement ouvre juste le navigateur.
Name: "{group}\{#AppName}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "{#Launch}"; WorkingDir: "{app}"; IconFilename: "{app}\vlo.ico"
Name: "{group}\Arrêter {#AppName}"; Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\stop.ps1"""; IconFilename: "{app}\vlo.ico"
Name: "{group}\Désinstaller {#AppName}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "{#Launch}"; WorkingDir: "{app}"; IconFilename: "{app}\vlo.ico"; Tasks: desktopicon
Name: "{userstartup}\{#AppName}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-m vlo.main --supervise"; WorkingDir: "{app}"; IconFilename: "{app}\vlo.ico"; Tasks: autostart

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: "{#Launch}"; WorkingDir: "{app}"; Description: "Lancer {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\stop.ps1"""; Flags: runhidden; RunOnceId: "StopVLO"

[UninstallDelete]
; Le runtime, le code et ffmpeg sont supprimes ; data\ (base) et work\ sont conserves.
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\backend"
Type: filesandordirs; Name: "{app}\ffmpeg"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
  Script: String;
begin
  // Mise a jour : arreter l'instance en cours avant de remplacer les fichiers.
  Script := ExpandConstant('{app}\stop.ps1');
  if FileExists(Script) then
    Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + Script + '"',
         '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  EnvFile: String;
begin
  // Acces reseau : VLO lit .env dans son dossier (VLO_HOST). Jamais ecrase.
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('lan') then
  begin
    EnvFile := ExpandConstant('{app}\.env');
    if not FileExists(EnvFile) then
      SaveStringToFile(EnvFile, 'VLO_HOST=0.0.0.0' + #13#10 + 'VLO_PORT=8077' + #13#10, False);
  end;
end;
