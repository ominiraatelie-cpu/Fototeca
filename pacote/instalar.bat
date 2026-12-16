@echo off
chcp 65001 >nul
title Instalar a Fototeca
rem Instalador alternativo (SFX): copia o programa para a pasta do usuário,
rem sem administrador. Dados ficam em %LOCALAPPDATA%\Fototeca\dados.
set "DEST=%LOCALAPPDATA%\Fototeca\programa"
echo Instalando a Fototeca em "%DEST%"...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq '%DEST%\python\pythonw.exe' } | Stop-Process -Force"
if not exist "%DEST%" mkdir "%DEST%"
robocopy "%~dp0programa" "%DEST%" /E /NFL /NDL /NJH /NJS /NP >nul
if %ERRORLEVEL% GEQ 8 (
  echo Nao consegui copiar os arquivos. Feche a Fototeca e tente de novo.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell); $d=[Environment]::GetFolderPath('Desktop'); $m=[Environment]::GetFolderPath('Programs'); New-Item -ItemType Directory -Force \"$m\Fototeca\" | Out-Null; foreach($p in @(\"$d\Fototeca.lnk\",\"$m\Fototeca\Fototeca.lnk\")){ $a=$s.CreateShortcut($p); $a.TargetPath='%DEST%\python\pythonw.exe'; $a.Arguments='\"%DEST%\iniciar.pyw\"'; $a.WorkingDirectory='%DEST%'; $a.IconLocation='%DEST%\fototeca.ico'; $a.Save() }; $a=$s.CreateShortcut(\"$m\Fototeca\Desinstalar a Fototeca.lnk\"); $a.TargetPath='%DEST%\desinstalar.bat'; $a.IconLocation='%DEST%\fototeca.ico'; $a.Save()"
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" /v DisplayName /d "Fototeca" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" /v DisplayVersion /d "1.0.0" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" /v InstallLocation /d "%DEST%" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" /v DisplayIcon /d "%DEST%\fototeca.ico" /f >nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Fototeca" /v UninstallString /d "\"%DEST%\desinstalar.bat\"" /f >nul
echo Pronto! Abrindo a Fototeca...
start "" "%DEST%\python\pythonw.exe" "%DEST%\iniciar.pyw"
