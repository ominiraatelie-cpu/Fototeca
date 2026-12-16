@echo off
chcp 65001 >nul
title Fototeca
rem Roda logo depois da extração do instalador (pasta do programa = %~dp0).
rem Cria atalhos (área de trabalho + menu Iniciar), registra o desinstalador
rem e abre a Fototeca. Os dados ficam em %LOCALAPPDATA%\Fototeca\dados.
set "DEST=%~dp0"
if "%DEST:~-1%"=="\" set "DEST=%DEST:~0,-1%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell); $d=[Environment]::GetFolderPath('Desktop'); $m=[Environment]::GetFolderPath('Programs'); New-Item -ItemType Directory -Force \"$m\Fototeca\" | Out-Null; foreach($p in @(\"$d\Fototeca.lnk\",\"$m\Fototeca\Fototeca.lnk\")){ $a=$s.CreateShortcut($p); $a.TargetPath='%DEST%\python\pythonw.exe'; $a.Arguments='\"%DEST%\iniciar.pyw\"'; $a.WorkingDirectory='%DEST%'; $a.IconLocation='%DEST%\fototeca.ico'; $a.Description='Fototeca - suas fotos organizadas, sem sair do seu PC'; $a.Save() }; $a=$s.CreateShortcut(\"$m\Fototeca\Desinstalar a Fototeca.lnk\"); $a.TargetPath='%DEST%\desinstalar.bat'; $a.IconLocation='%DEST%\fototeca.ico'; $a.Save()"
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" /v DisplayName /d "Fototeca" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" /v DisplayVersion /d "1.0.3" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" /v Publisher /d "Atelie Ominira" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" /v InstallLocation /d "%DEST%" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" /v DisplayIcon /d "%DEST%\fototeca.ico" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" /v UninstallString /d "\"%DEST%\desinstalar.bat\"" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" /v NoModify /t REG_DWORD /d 1 /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" /v NoRepair /t REG_DWORD /d 1 /f >nul
start "" "%DEST%\python\pythonw.exe" "%DEST%\iniciar.pyw"
