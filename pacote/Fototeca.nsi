; Instalador Windows da Fototeca — gerado no Linux com makensis (NSIS).
; Instala só na pasta do usuário (%LOCALAPPDATA%\Fototeca\programa),
; sem pedir administrador. Os dados ficam em %LOCALAPPDATA%\Fototeca\dados,
; fora da pasta do programa: atualizar por cima não apaga nada da usuária.
; Uso: makensis -DPAYLOAD=/caminho/payload/programa Fototeca.nsi
Unicode True
!include "MUI2.nsh"

!ifndef PAYLOAD
  !define PAYLOAD "..\..\build-instalador\payload\programa"
!endif
!ifndef VERSAO
  !define VERSAO "1.0.0"
!endif

Name "Fototeca"
OutFile "..\..\Fototeca-Instalador-${VERSAO}.exe"
InstallDir "$LOCALAPPDATA\Fototeca\programa"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "Fototeca — suas fotos, no seu PC. Nada sai daqui."
VIProductVersion "${VERSAO}.0"
VIAddVersionKey "ProductName" "Fototeca"
VIAddVersionKey "FileDescription" "Instalador da Fototeca"
VIAddVersionKey "FileVersion" "${VERSAO}"
VIAddVersionKey "CompanyName" "Atelie Ominira"

!define MUI_ICON "fototeca.ico"
!define MUI_UNICON "fototeca.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\python\pythonw.exe"
!define MUI_FINISHPAGE_RUN_PARAMETERS '"$INSTDIR\iniciar.pyw"'
!define MUI_FINISHPAGE_RUN_TEXT "Abrir a Fototeca agora"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "PortugueseBR"

; Fecha uma Fototeca aberta desta mesma pasta (para atualizar por cima
; sem arquivo travado). Não toca em nenhum outro programa.
!macro FecharFototeca
  FileOpen $0 "$TEMP\fototeca-fechar.ps1" w
  FileWrite $0 "Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object { $$_.Path -eq '$INSTDIR\python\pythonw.exe' } | Stop-Process -Force$\r$\n"
  FileClose $0
  ExecWait 'powershell -NoProfile -ExecutionPolicy Bypass -File "$TEMP\fototeca-fechar.ps1"'
  Delete "$TEMP\fototeca-fechar.ps1"
  Sleep 500
!macroend

Section "Fototeca" SecPrincipal
  !insertmacro FecharFototeca
  SetOutPath "$INSTDIR"
  File /r "${PAYLOAD}\*.*"

  CreateDirectory "$SMPROGRAMS\Fototeca"
  CreateShortCut "$DESKTOP\Fototeca.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\iniciar.pyw"' "$INSTDIR\fototeca.ico" 0
  CreateShortCut "$SMPROGRAMS\Fototeca\Fototeca.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\iniciar.pyw"' "$INSTDIR\fototeca.ico" 0
  CreateShortCut "$SMPROGRAMS\Fototeca\Desinstalar a Fototeca.lnk" "$INSTDIR\desinstalar.exe" "" "$INSTDIR\fototeca.ico" 0

  WriteUninstaller "$INSTDIR\desinstalar.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" "DisplayName" "Fototeca"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" "DisplayVersion" "${VERSAO}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" "Publisher" "Atelie Ominira"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" "DisplayIcon" "$INSTDIR\fototeca.ico"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" "UninstallString" '"$INSTDIR\desinstalar.exe"'
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" "NoRepair" 1
SectionEnd

Section "Uninstall"
  !insertmacro FecharFototeca
  Delete "$DESKTOP\Fototeca.lnk"
  Delete "$SMPROGRAMS\Fototeca\Fototeca.lnk"
  Delete "$SMPROGRAMS\Fototeca\Desinstalar a Fototeca.lnk"
  RMDir "$SMPROGRAMS\Fototeca"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca"
  ; Só a pasta do programa. Os dados (%LOCALAPPDATA%\Fototeca\dados:
  ; índice, nomes, decisões) ficam guardados, de propósito.
  RMDir /r "$INSTDIR"
  MessageBox MB_OK "A Fototeca foi desinstalada.$\r$\n$\r$\nSeus dados (índice, nomes das pessoas e decisões) ficaram guardados em %LOCALAPPDATA%\Fototeca\dados. Se um dia reinstalar, está tudo lá."
SectionEnd
