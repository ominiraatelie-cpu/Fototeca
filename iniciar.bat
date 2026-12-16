@echo off
chcp 65001 >nul
title Fototeca
cd /d "%~dp0"
echo Abrindo a Fototeca na janela do programa...
python app.py --abrir
pause
