"""Fechar/abrir mantém os grupos da varredura (card não volta p/ "—").

Pedido da Su em 17/12/2026: depois de atualizar/reabrir, o card
"grupos parecidos esperando decisão" mostrava "—" porque o resultado
da varredura vivia só na memória. Agora ele persiste nos dados e é
restaurado na abertura, sem varrer de novo.
"""
import http.client
import json
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app  # noqa: E402
from PIL import Image  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    fotos = tmp / "fotos"
    fotos.mkdir()
    # Duas cópias idênticas + uma parecida (mesma imagem, outro tamanho)
    Image.new("RGB", (64, 64), (200, 30, 30)).save(fotos / "a.jpg")
    (fotos / "a-copia.jpg").write_bytes((fotos / "a.jpg").read_bytes())
    Image.new("RGB", (32, 32), (205, 35, 35)).save(fotos / "a-menor.jpg")

    dados_real = app.DADOS
    app.DADOS = tmp / "dados"
    app.DADOS.mkdir()
    try:
        resultado = app.varrer(str(fotos))
        assert resultado["exatas"], resultado
        assert (app.DADOS / "varredura.json").is_file(), "não persistiu"

        # Simula fechar e abrir: memória zerada, só o disco resta
        app.VARREDURA["resultado"] = None
        servidor = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        try:
            conexao = http.client.HTTPConnection("127.0.0.1", servidor.server_port)
            conexao.request("GET", "/api/varrer/resultado")
            resp = conexao.getresponse()
            restaurado = json.loads(resp.read())
            assert resp.status == 200, restaurado
            assert len(restaurado["exatas"]) == len(resultado["exatas"])
            assert len(restaurado["parecidas"]) == len(resultado["parecidas"])
            assert restaurado["pasta"] == resultado["pasta"]

            conexao.request("GET", "/api/resumo")
            resumo = json.loads(conexao.getresponse().read())
            assert resumo["grupos_exatos"] == len(resultado["exatas"]), resumo
            assert resumo["grupos_parecidos"] == len(resultado["parecidas"]), resumo
        finally:
            servidor.shutdown()
    finally:
        app.DADOS = dados_real
        app.VARREDURA["resultado"] = None

# Tela restaura na abertura e monta a fila (card sai do "—")
html = (RAIZ / "static" / "index.html").read_text(encoding="utf-8")
assert "restaurarVarredura" in html and "montarFila" in html

# Ícone da barra de tarefas: identidade própria + prova no build + cache
codigo = (RAIZ / "app.py").read_text(encoding="utf-8")
assert "SetCurrentProcessExplicitAppUserModelID" in codigo
build = (RAIZ / "pacote" / "build-windows.ps1").read_text(encoding="utf-8")
assert "ExtractAssociatedIcon" in build, "build não prova o ícone do exe"
iss = (RAIZ / "pacote" / "Fototeca.iss").read_text(encoding="utf-8")
assert "ChangesAssociations=yes" in iss and "ie4uinit.exe" in iss

print("PERSISTÊNCIA: TODOS OS TESTES PASSARAM")
