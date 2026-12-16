"""Lançador da Fototeca instalada (atalho aponta para cá, via pythonw).

Marca o modo instalado (dados em %LOCALAPPDATA%\\Fototeca\\dados, fora da
pasta do programa, para atualizar por cima sem perder nada) e abre a
janela própria do programa (pywebview/WebView2). Sem console, sem navegador.
"""
import os
import runpy
import sys
from pathlib import Path

os.environ["FOTOTECA_INSTALADO"] = "1"
if "--abrir" not in sys.argv:
    sys.argv.append("--abrir")
aqui = Path(__file__).resolve().parent
os.chdir(aqui)
runpy.run_path(str(aqui / "app.py"), run_name="__main__")
