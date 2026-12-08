Unicode true
Name "DXDataParser"
OutFile "${OUTPUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\DXDataParser"
RequestExecutionLevel user
SetCompressor /SOLID lzma
VIProductVersion "${APP_VERSION}.0"
VIAddVersionKey "ProductName" "DXDataParser"
VIAddVersionKey "CompanyName" "DXDataParser"
VIAddVersionKey "FileDescription" "DXDataParser Setup"
VIAddVersionKey "FileVersion" "${APP_VERSION}"
VIAddVersionKey "LegalCopyright" "Copyright Nikita Kotenko"

!include "x64.nsh"
!include "MUI2.nsh"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\DXDataParser"
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "DXDataParser requires an x64 Windows installation."
    Abort
  ${EndIf}
  SetShellVarContext current
  SetRegView 64
FunctionEnd

Function EnsureVCRuntime
  InitPluginsDir
  File "/oname=$PLUGINSDIR\ensure_vc_runtime.ps1" "${VC_RUNTIME_HELPER}"
  DetailPrint "Checking Microsoft Visual C++ Runtime (x64)..."
  System::Call 'Kernel32::SetEnvironmentVariableW(w "DXDATAPARSER_VC_HELPER", w "$PLUGINSDIR\ensure_vc_runtime.ps1") i.r0'
  nsExec::ExecToStack `"$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -Command "exit (& ([ScriptBlock]::Create([IO.File]::ReadAllText($$env:DXDATAPARSER_VC_HELPER))) -MinimumVersion '${VC_RUNTIME_VERSION}' -RuntimeFiles '${VC_RUNTIME_FILES}' -DownloadDirectory ([IO.Path]::GetDirectoryName($$env:DXDATAPARSER_VC_HELPER)))"`
  Pop $0
  Pop $1
  DetailPrint "$1"
  Delete "$PLUGINSDIR\ensure_vc_runtime.ps1"
  ${If} $0 == "3010"
    SetRebootFlag true
  ${ElseIf} $0 != "0"
    MessageBox MB_OK|MB_ICONSTOP "Microsoft Visual C++ Runtime (x64) could not be installed. Install it from https://aka.ms/vc14/vc_redist.x64.exe and run DXDataParser Setup again." /SD IDOK
    SetErrorLevel 1
    Abort
  ${EndIf}
FunctionEnd

Function .onInstSuccess
  IfRebootFlag 0 done
  IfSilent restart_required
  MessageBox MB_OK|MB_ICONINFORMATION "Restart Windows before opening DXDataParser." /SD IDOK
  restart_required:
    SetErrorLevel 3010
  done:
FunctionEnd

Section
  Call EnsureVCRuntime
  IfFileExists "$INSTDIR\DXDataParser.exe" 0 install_payload
  ClearErrors
  !include "${VC_RUNTIME_CLEANUP}"
  IfErrors 0 install_payload
  MessageBox MB_OK|MB_ICONSTOP "Close DXDataParser and run Setup again to update the existing installation." /SD IDOK
  SetErrorLevel 1
  Abort
  install_payload:
  SetOutPath "$INSTDIR"
  File "${PAYLOAD_DIR}\DXDataParser.exe"
  File "${PAYLOAD_DIR}\LICENSE"
  File "${PAYLOAD_DIR}\THIRD_PARTY_NOTICES.txt"
  SetOutPath "$INSTDIR\licenses"
  File /r "${PAYLOAD_DIR}\licenses\*"
  SetOutPath "$INSTDIR\_internal"
  File /r "${PAYLOAD_DIR}\_internal\*"
  SetOutPath "$INSTDIR"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\DXDataParser.lnk" "$INSTDIR\DXDataParser.exe"

  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "DXDataParser"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\DXDataParser.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
SectionEnd

Function un.onInit
  SetShellVarContext current
  SetRegView 64
FunctionEnd

Section "Uninstall"
  Delete "$SMPROGRAMS\DXDataParser.lnk"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
  Delete "$INSTDIR\DXDataParser.exe"
  Delete "$INSTDIR\LICENSE"
  Delete "$INSTDIR\THIRD_PARTY_NOTICES.txt"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir /r "$INSTDIR\licenses"
  RMDir /r "$INSTDIR\_internal"
  RMDir "$INSTDIR"
SectionEnd
