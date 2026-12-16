"""Janela própria do programa (pywebview) — sem abrir navegador.

Usa um webview de mentira: confere que a janela abre com o título
"Fototeca", que o seletor de pasta usa o diálogo da própria janela e
que, sem pywebview, o programa cai para o fallback (navegador) em vez
de quebrar. Pedido da Su em 16/12/2026: programa executável instalado,
não aba de navegador.
"""
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app  # noqa: E402

chamadas = {}


class JanelaFalsa:
    def create_file_dialog(self, tipo):
        chamadas["dialogo"] = tipo
        return ("G:\\FOTOTECA - DUPLICADAS",)


def webview_falso():
    modulo = types.ModuleType("webview")
    modulo.FOLDER_DIALOG = "pasta"

    def create_window(titulo, url, **opcoes):
        chamadas["titulo"] = titulo
        chamadas["url"] = url
        chamadas["opcoes"] = opcoes
        return JanelaFalsa()

    def start(**opcoes):
        chamadas["start"] = opcoes

    modulo.create_window = create_window
    modulo.start = start
    return modulo


# 1) Janela nativa abre com título do programa e endereço local
sys.modules["webview"] = webview_falso()
assert app.abrir_janela_nativa("http://127.0.0.1:8765") is True
assert chamadas["titulo"] == "Fototeca", chamadas
assert chamadas["url"] == "http://127.0.0.1:8765"
assert app.MODO_JANELA == "nativa"
if sys.platform.startswith("win"):
    assert chamadas["start"].get("gui") == "edgechromium", chamadas

# 2) Seletor de pasta usa o diálogo da própria janela
pasta, erro = app.escolher_pasta()
assert pasta == "G:\\FOTOTECA - DUPLICADAS" and erro is None, (pasta, erro)
assert chamadas["dialogo"] == "pasta"

# 3) Sem pywebview: fallback honesto (False), sem quebrar
app.JANELA = None
app.MODO_JANELA = "servidor"
sys.modules["webview"] = None  # import webview levanta ImportError
assert app.abrir_janela_nativa("http://127.0.0.1:8765") is False
assert app.MODO_JANELA == "servidor"

print("JANELA: TODOS OS TESTES PASSARAM")
