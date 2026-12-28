; NexaDub native Windows setup — NSIS 3.x.
Unicode True
!include "MUI2.nsh"
!include "x64.nsh"
!include "LogicLib.nsh"

!ifndef APP_VERSION
  !error "APP_VERSION must be defined"
!endif
!ifndef PAYLOAD
  !error "PAYLOAD must be defined"
!endif
!ifndef OUTPUT_EXE
  !error "OUTPUT_EXE must be defined"
!endif

Name "NexaDub"
Caption "NexaDub Setup"
OutFile "${OUTPUT_EXE}"
InstallDir "$LOCALAPPDATA\Programs\NexaDub"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetOverwrite on
ShowInstDetails show
ShowUninstDetails show
BrandingText "NexaSecure Cloud and AI"

!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\NexaDub"
!define MUI_ICON "${APP_ICON}"
!define MUI_UNICON "${APP_ICON}"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "Welcome to NexaDub"
!define MUI_WELCOMEPAGE_TEXT "Install NexaDub, which dubs any video into Urdu. Close any running copy before continuing."
!define MUI_FINISHPAGE_RUN "$INSTDIR\NexaDub.exe"
!define MUI_FINISHPAGE_RUN_NOTCHECKED
!define MUI_FINISHPAGE_TITLE "NexaDub is ready"

VIProductVersion "${APP_VERSION}.0"
VIAddVersionKey /LANG=1033 "ProductName" "NexaDub"
VIAddVersionKey /LANG=1033 "CompanyName" "NexaSecure Cloud and AI"
VIAddVersionKey /LANG=1033 "FileDescription" "NexaDub Windows Installer"
VIAddVersionKey /LANG=1033 "FileVersion" "${APP_VERSION}"
VIAddVersionKey /LANG=1033 "ProductVersion" "${APP_VERSION}"
VIAddVersionKey /LANG=1033 "LegalCopyright" "NexaSecure Cloud and AI"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  SetShellVarContext current
  SetRegView 64
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "NexaDub requires 64-bit Windows." /SD IDOK
    SetErrorLevel 1
    Abort
  ${EndIf}
  ; Install only into a dedicated current-user application folder.
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\NexaDub"
FunctionEnd

Section "NexaDub (required)" SEC_MAIN
  SectionIn RO
  ; Remove previous installed files through their recorded uninstaller.
  IfFileExists "$INSTDIR\Uninstall.exe" 0 copy_files
    ExecWait '"$INSTDIR\Uninstall.exe" /S _?=$INSTDIR' $0
    ${If} $0 != 0
      MessageBox MB_OK|MB_ICONSTOP "Close NexaDub and retry setup." /SD IDOK
      SetErrorLevel 1
      Abort
    ${EndIf}
    Delete "$INSTDIR\Uninstall.exe"
    IfFileExists "$INSTDIR\NexaDub.exe" 0 copy_files
      MessageBox MB_OK|MB_ICONSTOP "An existing NexaDub executable could not be removed. Close the application and retry." /SD IDOK
      SetErrorLevel 1
      Abort

  copy_files:
    SetOutPath "$INSTDIR"
    ClearErrors
    File /r "${PAYLOAD}\*"
    IfErrors install_failed
    WriteUninstaller "$INSTDIR\Uninstall.exe"
    IfErrors install_failed
    CreateShortcut "$SMPROGRAMS\NexaDub.lnk" "$INSTDIR\NexaDub.exe"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "NexaDub"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${APP_VERSION}"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "NexaSecure Cloud and AI"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\NexaDub.exe,0"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "URLInfoAbout" "https://github.com/atifrather001/nexadub"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
    WriteRegStr HKCU "${UNINSTALL_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
    WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
    WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
    IfErrors install_failed
    Goto install_done
  install_failed:
    SetErrorLevel 1
    Abort "Setup failed. Close NexaDub and try again."
  install_done:
SectionEnd

Section /o "Desktop shortcut" SEC_DESKTOP
  CreateShortcut "$DESKTOP\NexaDub.lnk" "$INSTDIR\NexaDub.exe"
SectionEnd

Function un.onInit
  SetShellVarContext current
  SetRegView 64
FunctionEnd

Section "Uninstall"
  ; If the main executable is running, do not remove its libraries.
  ClearErrors
  Delete "$INSTDIR\NexaDub.exe"
  IfFileExists "$INSTDIR\NexaDub.exe" 0 remove_files
    MessageBox MB_OK|MB_ICONSTOP "Close NexaDub before uninstalling." /SD IDOK
    SetErrorLevel 1
    Abort
  remove_files:
    !include "${UNINSTALL_LIST}"
    Delete "$SMPROGRAMS\NexaDub.lnk"
    Delete "$DESKTOP\NexaDub.lnk"
    DeleteRegKey HKCU "${UNINSTALL_KEY}"
    Delete "$INSTDIR\Uninstall.exe"
    ; Never recursively delete the application directory.
    RMDir "$INSTDIR"
    ; Updates run this uninstaller silently, and must keep these files.
    IfFileExists "$LOCALAPPDATA\NexaDub\cuda\*.*" 0 cuda_done
      MessageBox MB_YESNO|MB_ICONQUESTION "Also remove the NVIDIA files NexaDub downloaded for your graphics card (2 GB)?" /SD IDNO IDNO cuda_done
      RMDir /r "$LOCALAPPDATA\NexaDub\cuda"
      RMDir "$LOCALAPPDATA\NexaDub"
  cuda_done:
SectionEnd
