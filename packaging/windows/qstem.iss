; Inno Setup script of the QSTEM installer for Windows (Inno Setup 6).
;
;   iscc /DAppVersion=3.0.0 /DBundle=..\..\dist\bundle packaging\windows\qstem.iss
;
; The bundle folder (made by .github/workflows/installer.yml) contains
;   python\     a relocatable Python with QSTEM and its packages (python-build-standalone)
;   bin\        stem3.exe with its DLLs
;   docs\       the user manual (PDF)
;   examples\   example simulations (copied into the working folder)
;   qstem.ico, qstem.png
;
; Like the installer of QSTEM 2: program folder, start menu entries, an optional desktop icon, stem3 on the PATH,
; .qsc files open with QSTEM.  New: a working folder (Documents\QSTEM) that receives the examples, and the
; examples of an earlier QSTEM 2 installation if they are still there.

#ifndef AppVersion
  #define AppVersion "3.0.0"
#endif
#ifndef Bundle
  #define Bundle "..\..\dist\bundle"
#endif

[Setup]
AppId={{8A99D27C-7175-436F-B23D-F87A98630ED7}
AppName=QSTEM
AppVersion={#AppVersion}
AppVerName=QSTEM {#AppVersion}
AppPublisher=Christoph T. Koch
AppPublisherURL=https://github.com/christophys/QSTEM
AppSupportURL=https://github.com/christophys/QSTEM/issues
AppUpdatesURL=https://github.com/christophys/QSTEM/releases
DefaultDirName={autopf}\QSTEM
DefaultGroupName=QSTEM
DisableProgramGroupPage=auto
LicenseFile=..\..\License.txt
OutputDir=..\..\dist
OutputBaseFilename=QSTEM-Setup-Windows
SetupIconFile=..\icons\qstem.ico
UninstallDisplayIcon={app}\qstem.ico
UninstallDisplayName=QSTEM {#AppVersion}
Compression=lzma2/max
SolidCompression=yes
; the compressor in its own process (the compiler itself is a 32-bit program: out of memory otherwise)
LZMAUseSeparateProcess=yes
WizardStyle=modern
; all users (administrator) or only for me, asked at the start
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ChangesEnvironment=yes
ChangesAssociations=yes
CloseApplications=yes
VersionInfoVersion={#AppVersion}
VersionInfoDescription=QSTEM installer

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "addpath"; Description: "Add stem3 to the PATH (run ""stem3 config.qsc"" in any terminal)"; GroupDescription: "Command line:"
Name: "assocqsc"; Description: "Open .qsc files (QSTEM configurations) with QSTEM"; GroupDescription: "File types:"

[Files]
Source: "{#Bundle}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; files of an older QSTEM 3 version that are replaced as a whole
Type: filesandordirs; Name: "{app}\python"

[Icons]
Name: "{group}\QSTEM"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m qstem.launcher ""{code:GetWorkDir}"""; WorkingDir: "{code:GetWorkDir}"; IconFilename: "{app}\qstem.ico"; Comment: "QSTEM: STEM, TEM and CBED simulation"
Name: "{group}\QSTEM working folder"; Filename: "{code:GetWorkDir}"
Name: "{group}\QSTEM user manual"; Filename: "{app}\docs\QSTEM_User_Manual.pdf"
Name: "{group}\stem3 command prompt"; Filename: "{cmd}"; Parameters: "/K ""set ""PATH={app}\bin;%PATH%"" && stem3 --help"""; WorkingDir: "{code:GetWorkDir}"; IconFilename: "{app}\qstem.ico"
Name: "{group}\QSTEM on GitHub"; Filename: "https://github.com/christophys/QSTEM"
Name: "{group}\{cm:UninstallProgram,QSTEM}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\QSTEM"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m qstem.launcher ""{code:GetWorkDir}"""; WorkingDir: "{code:GetWorkDir}"; IconFilename: "{app}\qstem.ico"; Tasks: desktopicon

[Registry]
; .qsc files (HKA: all users for an administrator installation, otherwise the current user)
Root: HKA; Subkey: "Software\Classes\.qsc\OpenWithProgids"; ValueType: string; ValueName: "QSTEM.qsc"; ValueData: ""; Flags: uninsdeletevalue; Tasks: assocqsc
Root: HKA; Subkey: "Software\Classes\.qsc"; ValueType: string; ValueName: ""; ValueData: "QSTEM.qsc"; Flags: uninsdeletevalue; Tasks: assocqsc
Root: HKA; Subkey: "Software\Classes\QSTEM.qsc"; ValueType: string; ValueName: ""; ValueData: "QSTEM simulation configuration"; Flags: uninsdeletekey; Tasks: assocqsc
Root: HKA; Subkey: "Software\Classes\QSTEM.qsc\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\qstem.ico,0"; Tasks: assocqsc
Root: HKA; Subkey: "Software\Classes\QSTEM.qsc\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\python\pythonw.exe"" -m qstem.launcher ""%1"""; Tasks: assocqsc
; where QSTEM is installed and the working folder
Root: HKA; Subkey: "Software\QSTEM"; ValueType: string; ValueName: "InstallDir"; ValueData: "{app}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\QSTEM"; ValueType: string; ValueName: "WorkDir"; ValueData: "{code:GetWorkDir}"
Root: HKA; Subkey: "Software\QSTEM"; ValueType: string; ValueName: "Version"; ValueData: "{#AppVersion}"

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: "-m qstem.launcher ""{code:GetWorkDir}"""; WorkingDir: "{code:GetWorkDir}"; Description: "{cm:LaunchProgram,QSTEM}"; Flags: nowait postinstall skipifsilent runasoriginaluser

[Code]
var
  WorkDirPage: TInputDirWizardPage;

function GetWorkDir(Param: String): String;
begin
  Result := WorkDirPage.Values[0];
end;

procedure InitializeWizard;
begin
  WorkDirPage := CreateInputDirPage(wpSelectDir, 'Working folder',
    'Where should QSTEM keep your simulations?',
    'QSTEM starts in this folder. The examples are copied into it (existing files are not changed), as well as '
    + 'the examples of an earlier QSTEM 2 installation if they are still on this computer.'#13#10#13#10
    + 'Click Next to continue, or Browse to choose another folder.', False, 'QSTEM');
  WorkDirPage.Add('');
  WorkDirPage.Values[0] := GetPreviousData('WorkDir', ExpandConstant('{userdocs}\QSTEM'));
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'WorkDir', WorkDirPage.Values[0]);
end;

{ copies a folder tree; files that exist in the target are kept }
procedure CopyTree(const Src, Dst: String);
var
  FR: TFindRec;
  S, D: String;
begin
  if not DirExists(Src) then Exit;
  ForceDirectories(Dst);
  if FindFirst(Src + '\*', FR) then
  try
    repeat
      if (FR.Name <> '.') and (FR.Name <> '..') then
      begin
        S := Src + '\' + FR.Name;
        D := Dst + '\' + FR.Name;
        if (FR.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
          CopyTree(S, D)
        else if not FileExists(D) then
          FileCopy(S, D, True);
      end;
    until not FindNext(FR);
  finally
    FindClose(FR);
  end;
end;

{ the Examples folder of QSTEM 2 (installed by the Matlab version), or '' }
function OldExamples: String;
var
  Dir: String;
begin
  Result := '';
  if RegQueryStringValue(HKLM32, 'SOFTWARE\TEM Solutions\QSTEM', 'Installation Directory', Dir) and
     DirExists(AddBackslash(Dir) + 'Examples') then
    Result := AddBackslash(Dir) + 'Examples'
  else if IsWin64 and RegQueryStringValue(HKLM64, 'SOFTWARE\TEM Solutions\QSTEM', 'Installation Directory', Dir) and
     DirExists(AddBackslash(Dir) + 'Examples') then
    Result := AddBackslash(Dir) + 'Examples'
  else if DirExists(ExpandConstant('{commonpf32}\QSTEM\Examples')) then
    Result := ExpandConstant('{commonpf32}\QSTEM\Examples')
  else if IsWin64 and DirExists(ExpandConstant('{commonpf64}\QSTEM\Examples')) then
    Result := ExpandConstant('{commonpf64}\QSTEM\Examples');
end;

{ PATH (all users: system environment; only for me: user environment) }
function PathKeyRoot: Integer;
begin
  if IsAdminInstallMode then Result := HKEY_LOCAL_MACHINE else Result := HKEY_CURRENT_USER;
end;

function PathKey: String;
begin
  if IsAdminInstallMode then
    Result := 'SYSTEM\CurrentControlSet\Control\Session Manager\Environment'
  else
    Result := 'Environment';
end;

procedure AddToPath(const Dir: String);
var
  Paths: String;
begin
  if not RegQueryStringValue(PathKeyRoot, PathKey, 'Path', Paths) then Paths := '';
  if Pos(';' + Uppercase(Dir) + ';', ';' + Uppercase(Paths) + ';') > 0 then Exit;
  if (Paths <> '') and (Copy(Paths, Length(Paths), 1) <> ';') then Paths := Paths + ';';
  RegWriteExpandStringValue(PathKeyRoot, PathKey, 'Path', Paths + Dir);
end;

procedure RemoveFromPath(const Dir: String);
var
  Paths: String;
  P: Integer;
begin
  if not RegQueryStringValue(PathKeyRoot, PathKey, 'Path', Paths) then Exit;
  Paths := ';' + Paths + ';';
  P := Pos(';' + Uppercase(Dir) + ';', Uppercase(Paths));
  if P = 0 then Exit;
  Delete(Paths, P, Length(Dir) + 1);
  Paths := Copy(Paths, 2, Length(Paths) - 2);
  RegWriteExpandStringValue(PathKeyRoot, PathKey, 'Path', Paths);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Work, Old: String;
begin
  if CurStep = ssPostInstall then
  begin
    Work := GetWorkDir('');
    ForceDirectories(Work);
    CopyTree(ExpandConstant('{app}\examples'), Work + '\examples');
    Old := OldExamples;
    if Old <> '' then
      CopyTree(Old, Work + '\Examples_QSTEM2');
    if WizardIsTaskSelected('addpath') then
      AddToPath(ExpandConstant('{app}\bin'));
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  { the working folder with the user's simulations is kept }
  if CurUninstallStep = usUninstall then
    RemoveFromPath(ExpandConstant('{app}\bin'));
end;
