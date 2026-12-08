; Πρόγραμμα εγκατάστασης Price Tracker (Inno Setup 6)
; Build:  iscc /DMyAppVersion=0.3.0 installer\PriceTracker.iss
; Εγκατάσταση για όλους τους χρήστες στο Program Files\Business Tools\PriceTracker (ζητά διαχειριστή, ο χρήστης
; μπορεί να διαλέξει άλλον φάκελο). Οι ενημερώσεις κρατούν τον φάκελο που διάλεξε. Η παλιά εγκατάσταση μόνο για τον
; χρήστη (%LOCALAPPDATA%\Programs\PriceTracker) αφαιρείται από τον ίδιο τον installer (ενότητα [Code]).
; Τα δεδομένα (Έγγραφα\Business Tools\PriceTracker και %LOCALAPPDATA%\PriceTracker) ΔΕΝ σβήνονται στην απεγκατάσταση.

#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif
#define MyAppName "Price Tracker"
#define MyAppExe "PriceTracker.exe"

[Setup]
AppId={{6F3B2C1E-7A4D-4F0B-9C2E-5D8A1B3E7F42}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher=Nikos-1
AppPublisherURL=https://github.com/Nikos-1/price-tracker
AppSupportURL=https://github.com/Nikos-1/price-tracker
AppUpdatesURL=https://github.com/Nikos-1/price-tracker/releases
DefaultDirName={autopf}\Business Tools\PriceTracker
DefaultGroupName=Business Tools
DisableProgramGroupPage=yes
PrivilegesRequired=admin
OutputDir=..\dist
OutputBaseFilename=PriceTracker-Setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExe}
UninstallDisplayName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no

[Languages]
#ifexist "Greek.isl"
Name: "greek"; MessagesFile: "Greek.isl"
#endif
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Εικονίδιο στην επιφάνεια εργασίας"; GroupDescription: "Επιπλέον:"
Name: "autostart"; Description: "Εκκίνηση μαζί με τα Windows (στο system tray)"; GroupDescription: "Επιπλέον:"; Flags: unchecked

[Files]
Source: "..\dist\PriceTracker\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"
Name: "{group}\Απεγκατάσταση {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "PriceTracker"; ValueData: """{app}\{#MyAppExe}"" --tray"; Flags: uninsdeletevalue; Tasks: autostart
; Όποιος είχε αυτόματη εκκίνηση στην παλιά εγκατάσταση την κρατά, με τη νέα διαδρομή (ο παλιός uninstaller τη σβήνει)
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "PriceTracker"; ValueData: """{app}\{#MyAppExe}"" --tray"; Flags: uninsdeletevalue; Check: KeepAutostart
; Σβήνει την αυτόματη εκκίνηση αν την ενεργοποίησε η ίδια η εφαρμογή
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "PriceTracker"; Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\{#MyAppExe}"; Description: "Άνοιγμα του {#MyAppName}"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM {#MyAppExe}"; Flags: runhidden; RunOnceId: "KillApp"

[Code]
const
  LegacyUninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{6F3B2C1E-7A4D-4F0B-9C2E-5D8A1B3E7F42}_is1';
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';

var
  HadAutostart: Boolean;

function InitializeSetup(): Boolean;
begin
  HadAutostart := RegValueExists(HKCU, RunKey, 'PriceTracker');
  Result := True;
end;

function KeepAutostart(): Boolean;
begin
  Result := HadAutostart;
end;

// Οι παλιές εκδόσεις τρέχουν τον installer με /DIR=<ο φάκελός τους στο %LOCALAPPDATA%\Programs>. Η νέα θέση είναι το
// Program Files, οπότε ο φάκελος του χρήστη αντικαθίσταται από την προεπιλογή.
procedure InitializeWizard();
var
  UserPrograms: String;
begin
  UserPrograms := AddBackslash(ExpandConstant('{localappdata}\Programs'));
  if CompareText(Copy(WizardForm.DirEdit.Text, 1, Length(UserPrograms)), UserPrograms) = 0 then
  begin
    Log('Ο φάκελος ' + WizardForm.DirEdit.Text + ' είναι της παλιάς εγκατάστασης χρήστη: μπαίνει η προεπιλογή.');
    WizardForm.DirEdit.Text := ExpandConstant('{autopf}\Business Tools\PriceTracker');
  end;
end;

// Η παλιά εγκατάσταση μόνο για τον χρήστη είναι στο μητρώο του χρήστη (HKCU) και το Inno δεν τη βλέπει από
// εγκατάσταση για όλους τους χρήστες: αφαιρείται εδώ, πριν αντιγραφούν τα αρχεία. Τα δεδομένα δεν αγγίζονται.
procedure RemoveLegacyUserInstall();
var
  Cmd: String;
  Code, I: Integer;
begin
  if not IsAdminInstallMode then Exit;
  if not RegQueryStringValue(HKCU, LegacyUninstallKey, 'UninstallString', Cmd) then Exit;
  Cmd := RemoveQuotes(Cmd);
  if not FileExists(Cmd) then Exit;
  Log('Αφαίρεση της παλιάς εγκατάστασης χρήστη: ' + Cmd);
  if not Exec(Cmd, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, Code) then
  begin
    Log('Δεν ξεκίνησε ο uninstaller της παλιάς εγκατάστασης: ' + SysErrorMessage(Code));
    Exit;
  end;
  // Ο uninstaller συνεχίζει σε προσωρινό αντίγραφο του εαυτού του: η εγγραφή του φεύγει όταν τελειώσει.
  for I := 1 to 120 do
  begin
    if not RegKeyExists(HKCU, LegacyUninstallKey) then Break;
    Sleep(500);
  end;
  if RegKeyExists(HKCU, LegacyUninstallKey) then
    Log('Η παλιά εγκατάσταση χρήστη δεν αφαιρέθηκε πλήρως, κωδικός ' + IntToStr(Code))
  else
    Log('Η παλιά εγκατάσταση χρήστη αφαιρέθηκε, κωδικός ' + IntToStr(Code));
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then RemoveLegacyUserInstall();
end;
