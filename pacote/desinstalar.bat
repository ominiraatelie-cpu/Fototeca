@echo off
chcp 65001 >nul
title Desinstalar a Fototeca
rem Desinstalador simples (caminho SFX). Remove só o programa e os atalhos;
rem os dados em %LOCALAPPDATA%\Fototeca\dados ficam guardados.
if /i not "%~1"=="--confirmado" (
  set /p RESP=Desinstalar a Fototeca? Seus dados ficam guardados. (S/N)
  if /i not "%RESP%"=="S" exit /b 0
  copy /y "%~f0" "%TEMP%\fototeca-desinstalar.bat" >nul
  start "" /wait "%TEMP%\fototeca-desinstalar.bat" --confirmado
  exit /b 0
)
set "DEST=%LOCALAPPDATA%\Fototeca\programa"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq '%DEST%\python\pythonw.exe' } | Stop-Process -Force"
del /q "%USERPROFILE%\Desktop\Fototeca.lnk" 2>nul
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=[Environment]::GetFolderPath('Desktop'); Remove-Item \"$d\Fototeca.lnk\" -ErrorAction SilentlyContinue; $m=[Environment]::GetFolderPath('Programs'); Remove-Item \"$m\Fototeca\" -Recurse -Force -ErrorAction SilentlyContinue"
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" /f >nul 2>&1
rmdir /s /q "%DEST%"
echo A Fototeca foi desinstalada. Seus dados ficaram em %%LOCALAPPDATA%%\Fototeca\dados.
pause
