@echo off
chcp 65001 >nul
title Fototeca
cd /d "%~dp0"
echo Abrindo a Fototeca...
echo Deixe esta janela aberta enquanto usa o programa.
start "" http://127.0.0.1:8765
python app.py
pause
