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
; Η αυτόματη εκκίνηση γράφεται στο μητρώο του χρήστη από τον κώδικα (WriteAutostart), ώστε να πάει στον σωστό χρήστη
; και όταν τα δικαιώματα διαχειριστή τα δίνει άλλος λογαριασμός.
; Σβήνει την αυτόματη εκκίνηση στην απεγκατάσταση (και αν την ενεργοποίησε η ίδια η εφαρμογή)
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "PriceTracker"; Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\{#MyAppExe}"; Description: "Άνοιγμα του {#MyAppName}"; Flags: nowait postinstall skipifsilent runasoriginaluser
; Αναβάθμιση από την παλιά εγκατάσταση χρήστη: η παλιά έκδοση θα ξανάνοιγε την εφαρμογή από τον παλιό φάκελο, που
; μόλις αφαιρέθηκε. Την ανοίγει λοιπόν ο ίδιος ο εγκαταστάτης από τη νέα θέση.
Filename: "{app}\{#MyAppExe}"; Parameters: "--after-install"; Flags: nowait runasoriginaluser; Check: OpenAfterMove

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM {#MyAppExe}"; Flags: runhidden; RunOnceId: "KillApp"

[Code]
const
  LegacyUninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{6F3B2C1E-7A4D-4F0B-9C2E-5D8A1B3E7F42}_is1';
  RunKey = 'HKCU\Software\Microsoft\Windows\CurrentVersion\Run';

var
  HadAutostart: Boolean;
  LegacyDir: String;  // ο φάκελος της παλιάς εγκατάστασης χρήστη που έδωσε η παλιά έκδοση με /DIR (αλλιώς κενό)

// reg.exe ως ο χρήστης που ξεκίνησε την εγκατάσταση: το HKCU του Setup είναι του λογαριασμού που έδωσε τα δικαιώματα
// διαχειριστή, που μπορεί να είναι άλλος (π.χ. ο κωδικός του διαχειριστή σε λογαριασμό χωρίς δικαιώματα).
function OriginalUserReg(Params: String): Boolean;
var
  Code: Integer;
begin
  Result := ExecAsOriginalUser(ExpandConstant('{sys}\reg.exe'), Params, '', SW_HIDE, ewWaitUntilTerminated, Code)
    and (Code = 0);
end;

procedure WriteAutostart();
begin
  if not (HadAutostart or WizardIsTaskSelected('autostart')) then Exit;
  if OriginalUserReg('add "' + RunKey + '" /v PriceTracker /t REG_SZ /d "\"' + ExpandConstant('{app}\{#MyAppExe}') +
    '\" --tray" /f') then
    Log('Αυτόματη εκκίνηση: ' + ExpandConstant('{app}\{#MyAppExe}'))
  else
    Log('Δεν γράφτηκε η αυτόματη εκκίνηση');
end;

// Οι παλιές εκδόσεις τρέχουν τον installer με /DIR=<ο φάκελός τους στο %LOCALAPPDATA%\Programs>. Ο φάκελος είναι του
// χρήστη που τρέχει την εφαρμογή, όχι απαραίτητα του λογαριασμού που έδωσε τα δικαιώματα διαχειριστή.
function IsLegacyUserDir(Dir: String): Boolean;
var
  D, Own: String;
begin
  D := Lowercase(AddBackslash(Dir));
  Own := Lowercase(AddBackslash(ExpandConstant('{localappdata}\Programs')));
  Result := (Copy(D, 1, Length(Own)) = Own) or (Pos('\appdata\local\programs\', D) > 0);
end;

// Η νέα θέση είναι το Program Files, οπότε ο φάκελος του χρήστη αντικαθίσταται από την προεπιλογή.
procedure InitializeWizard();
begin
  if IsLegacyUserDir(WizardForm.DirEdit.Text) then
  begin
    LegacyDir := RemoveBackslash(WizardForm.DirEdit.Text);
    Log('Ο φάκελος ' + LegacyDir + ' είναι της παλιάς εγκατάστασης χρήστη: μπαίνει η προεπιλογή.');
    WizardForm.DirEdit.Text := ExpandConstant('{autopf}\Business Tools\PriceTracker');
  end;
end;

function LegacyUninstaller(): String;
begin
  Result := '';
  if RegQueryStringValue(HKCU, LegacyUninstallKey, 'UninstallString', Result) then
    Result := RemoveQuotes(Result)
  else if LegacyDir <> '' then
    Result := AddBackslash(LegacyDir) + 'unins000.exe';
  if (Result <> '') and not FileExists(Result) then
    Result := '';
end;

// Η παλιά εγκατάσταση μόνο για τον χρήστη είναι στο μητρώο του χρήστη (HKCU) και το Inno δεν τη βλέπει από
// εγκατάσταση για όλους τους χρήστες: αφαιρείται εδώ, πριν αντιγραφούν τα αρχεία, με τον uninstaller της και ως ο
// χρήστης στον οποίο ανήκει. Τα δεδομένα δεν αγγίζονται.
procedure RemoveLegacyUserInstall();
var
  Cmd: String;
  Code, I: Integer;
begin
  if not IsAdminInstallMode then Exit;
  Cmd := LegacyUninstaller();
  if Cmd = '' then Exit;
  Log('Αφαίρεση της παλιάς εγκατάστασης χρήστη: ' + Cmd);
  if not ExecAsOriginalUser(Cmd, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, Code) then
  begin
    Log('Δεν ξεκίνησε ο uninstaller της παλιάς εγκατάστασης: ' + SysErrorMessage(Code));
    Exit;
  end;
  // Ο uninstaller συνεχίζει σε προσωρινό αντίγραφο του εαυτού του και σβήνει τον εαυτό του στο τέλος.
  for I := 1 to 120 do
  begin
    if not FileExists(Cmd) then Break;
    Sleep(500);
  end;
  if FileExists(Cmd) then
    Log('Η παλιά εγκατάσταση χρήστη δεν αφαιρέθηκε πλήρως, κωδικός ' + IntToStr(Code))
  else
    Log('Η παλιά εγκατάσταση χρήστη αφαιρέθηκε, κωδικός ' + IntToStr(Code));
end;

// Ήθελε η παλιά έκδοση να ξανανοίξει η εφαρμογή μετά την ενημέρωση; Η 0.8.x πάντα. Η 0.9.0 κρατά, όσο τρέχει ο
// εγκαταστάτης, το installing.json και γράφει στο πιο πρόσφατο status-*.json αν ξανανοίγει ("relaunch"). Το «reopen»
// σημαίνει ότι ο χρήστης την άνοιξε στο μεταξύ.
function RelaunchWanted(): Boolean;
var
  Updates, Newest: String;
  FR: TFindRec;
  WHigh, WLow: Cardinal;
  Text: AnsiString;
begin
  Result := True;
  Updates := ExpandConstant('{localappdata}\PriceTracker\updates\');
  if not FileExists(Updates + 'installing.json') then Exit;
  if FileExists(Updates + 'reopen') then Exit;
  Newest := '';
  WHigh := 0;
  WLow := 0;
  if FindFirst(Updates + 'status-*.json', FR) then
  try
    repeat
      if (FR.LastWriteTimeHigh > WHigh) or ((FR.LastWriteTimeHigh = WHigh) and (FR.LastWriteTimeLow >= WLow)) then
      begin
        Newest := FR.Name;
        WHigh := FR.LastWriteTimeHigh;
        WLow := FR.LastWriteTimeLow;
      end;
    until not FindNext(FR);
  finally
    FindClose(FR);
  end;
  if (Newest <> '') and LoadStringFromFile(Updates + Newest, Text) then
    Result := Pos('"relaunch": true', String(Text)) > 0;
  if Result then
    Log('Η παλιά έκδοση ήθελε να ξανανοίξει η εφαρμογή (' + Newest + ')')
  else
    Log('Η παλιά έκδοση έκλεινε την εφαρμογή για την ενημέρωση (' + Newest + '): δεν ανοίγει');
end;

function OpenAfterMove(): Boolean;
begin
  Result := WizardSilent and (LegacyDir <> '') and not FileExists(AddBackslash(LegacyDir) + '{#MyAppExe}')
    and RelaunchWanted();
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
  begin
    // Πριν φύγει η παλιά εγκατάσταση: ο uninstaller της σβήνει και την αυτόματη εκκίνηση
    HadAutostart := OriginalUserReg('query "' + RunKey + '" /v PriceTracker');
    RemoveLegacyUserInstall();
  end;
  if CurStep = ssPostInstall then
    WriteAutostart();
end;
