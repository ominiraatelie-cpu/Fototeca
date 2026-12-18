"""Abrir o caminho da foto (pergunta da Su, 18/12/2026).

"como faz pra abrir o caminho da foto??" — toda foto ganha
"📂 Abrir pasta da foto" (Explorer na pasta, arquivo selecionado)
e "Copiar caminho"; foto grande mostra o caminho completo.
Backend só abre caminho que está no índice: caminho arbitrário
vindo da tela é recusado e nada é lançado.
"""
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
html = (RAIZ / "static" / "index.html").read_text(encoding="utf-8")

# --- tela: botão escrito em toda foto + caminho completo ---
for trecho in ("📂 Abrir pasta da foto", "Copiar caminho",
               "botoesCaminhoHTML", "data-abrir-pasta",
               "data-copiar-caminho", "/api/foto/abrir-pasta",
               "foto-caminho-acoes",
               # foto grande: botões + caminho completo na legenda
               "foto-grande-abrir-pasta", "foto-grande-copiar-caminho",
               "foto-grande-caminho-status",
               "caminho completo visível na foto grande",
               # copiar com reserva quando a API de clipboard falha
               "navigator.clipboard.writeText", 'execCommand("copy")',
               "Caminho copiado"):
    assert trecho in html, trecho
# grade (Biblioteca, pessoa, Achar por foto, idade, busca, início)
# usa fotoHTML com os botões; Duplicadas tem os seus na candidata
assert 'foto-caminho-acoes">${botoesCaminhoHTML(it.caminho)}' in html
assert html.count("📂 Abrir pasta da foto") >= 4  # grade, grande, candidata, lista
assert 'class="caminho-completo">${esc(p.caminho' in html
# clique no botão não abre a foto grande nem decide: captura + para
assert 'document.addEventListener("click", e=>{\n  const abrir' in html
assert "e.preventDefault(); e.stopPropagation();" in html
# versão do rodapé acompanha a do programa (já ficou velha uma vez)
assert f"Versão {app.VERSAO}" in html

node = shutil.which("node")
if node:
    js = re.search(r"<script>(.*)</script>", html, re.S).group(1)
    arquivo_js = Path(tempfile.mkdtemp()) / "fototeca.js"
    arquivo_js.write_text(js, encoding="utf-8")
    checagem = subprocess.run([node, "--check", str(arquivo_js)],
                              capture_output=True, text=True, timeout=60)
    assert checagem.returncode == 0, checagem.stderr

# --- comando do explorador: seleciona o arquivo, não só a pasta ---
assert app.comando_abrir_pasta(r"G:\FOTOS - TODAS\praia.jpg",
                              plataforma="win32") == \
    ["explorer.exe", r"/select,G:\FOTOS - TODAS\praia.jpg"]
assert app.comando_abrir_pasta(r"G:\FOTOS - TODAS", somente_pasta=True,
                              plataforma="win32") == \
    ["explorer.exe", r"G:\FOTOS - TODAS"]
assert app.comando_abrir_pasta("/fotos/praia.jpg", plataforma="darwin") == \
    ["open", "-R", "/fotos/praia.jpg"]

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    fotos = tmp / "FOTOS - TODAS NUM LUGAR SO" / "01-Heitor"
    fotos.mkdir(parents=True)
    foto = fotos / "IMG_20191229_175619885.jpg"
    foto.write_bytes(b"foto sintetica")
    sumiu = fotos / "sumiu.jpg"          # no índice, fora do disco
    sem_pasta = tmp / "disco-desligado" / "foto.jpg"
    quarentena = tmp / "FOTOTECA - DUPLICADAS"
    quarentena.mkdir()
    perdedora = quarentena / "copia.jpg"
    perdedora.write_bytes(b"perdedora")

    dados_real = app.DADOS
    app.DADOS = tmp / "dados"
    app.DADOS.mkdir()
    app._cache_caminhos.update({"chave": None, "mapa": {}})
    try:
        (app.DADOS / "indice.json").write_text(json.dumps(
            {"pasta": str(fotos), "itens": [
                {"caminho": str(foto)}, {"caminho": str(sumiu)},
                {"caminho": str(sem_pasta)}]}), encoding="utf-8")
        (app.DADOS / "varredura.json").write_text(json.dumps(
            {"parecidas": [{"itens": [{"caminho": str(foto)}]}],
             "exatas": []}), encoding="utf-8")
        (app.DADOS / "quarentena.json").write_text(json.dumps(
            [{"origem": str(fotos / "origem.jpg"),
              "destino": str(perdedora), "status": "esperando"}]),
            encoding="utf-8")

        lancados = []
        # foto do índice: abre a pasta com ela selecionada
        r = app.abrir_pasta_foto(str(foto), abrir=lancados.append)
        assert r["ok"] and r["selecionou"] and r["pasta"] == str(fotos), r
        if sys.platform.startswith("win"):
            assert lancados[-1][0] == "explorer.exe"
            assert lancados[-1][1] == f"/select,{foto}", lancados
        elif sys.platform == "darwin":
            assert lancados[-1][-1] == str(foto), lancados
        else:  # Linux de desenvolvimento: abre a pasta
            assert lancados[-1] == ["xdg-open", str(fotos)], lancados

        # perdedora na quarentena também é caminho conhecido
        r = app.abrir_pasta_foto(str(perdedora), abrir=lancados.append)
        assert r["ok"] and r["selecionou"], r

        # caminho arbitrário: recusado, nada lançado
        antes = len(lancados)
        for arbitrario in (str(tmp / "segredo.txt"), "/etc/passwd",
                           r"C:\Windows\System32\cmd.exe", "", "   ",
                           str(fotos / ".." / "fora.jpg")):
            r = app.abrir_pasta_foto(arbitrario, abrir=lancados.append)
            assert r.get("erro"), (arbitrario, r)
        assert len(lancados) == antes, lancados

        # foto sumiu mas a pasta existe: abre a pasta e avisa honesto
        r = app.abrir_pasta_foto(str(sumiu), abrir=lancados.append)
        assert r["ok"] and not r["selecionou"], r
        assert "não está mais nessa pasta" in r["mensagem"], r
        assert lancados[-1][-1] == str(fotos), lancados

        # pasta também sumiu (HD desligado): erro claro, nada lançado
        antes = len(lancados)
        r = app.abrir_pasta_foto(str(sem_pasta), abrir=lancados.append)
        assert r.get("erro") and "disco" in r["erro"], r
        assert len(lancados) == antes

        # qualidade continua só do índice (mesma trava)
        assert app.qualidade_foto(str(tmp / "fora.jpg")).get("erro")

        # endpoint HTTP: conhecido abre (lançador trocado), fora recusa
        lancados_http = []
        lancador_real = app._lancar_explorador
        app._lancar_explorador = lancados_http.append
        servidor = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        porta = servidor.server_address[1]
        fio = threading.Thread(target=servidor.serve_forever, daemon=True)
        fio.start()
        try:
            def post(caminho):
                pedido = urllib.request.Request(
                    f"http://127.0.0.1:{porta}/api/foto/abrir-pasta",
                    data=json.dumps({"caminho": caminho}).encode(),
                    headers={"Content-Type": "application/json"})
                try:
                    with urllib.request.urlopen(pedido, timeout=10) as resp:
                        return resp.status, json.loads(resp.read())
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read())

            status, r = post(str(foto))
            assert status == 200 and r["ok"] and r["selecionou"], (status, r)
            assert len(lancados_http) == 1
            status, r = post(str(tmp / "arbitrario.jpg"))
            assert status == 400 and r.get("erro"), (status, r)
            assert len(lancados_http) == 1  # nada a mais foi lançado
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{porta}/api/saude", timeout=10) as resp:
                saude = json.loads(resp.read())
            assert saude["versao"] == app.VERSAO, saude
        finally:
            servidor.shutdown()
            app._lancar_explorador = lancador_real
    finally:
        app.DADOS = dados_real
        app._cache_caminhos.update({"chave": None, "mapa": {}})

print("OK: abrir pasta da foto só do índice, copiar caminho, foto grande")
