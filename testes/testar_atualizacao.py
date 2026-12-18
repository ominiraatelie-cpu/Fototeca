"""Atualizar com o programa aberto (erros da Su em 17 e 18/12/2026).

17/12: o instalador travou com "DeleteFile falhou; código 5" porque
a Fototeca continuava aberta. 18/12: "CLICA EM ATUALIZAR, FECHA O
APP E NAO REABRE COMO DIZ O MODAL" — no PC dela o ajudante nem
rodou (instalador e script ficaram na pasta) e a reabertura estava
atrás de um ExitCode que pode vir vazio. Este teste prova o fluxo
de ponta a ponta com o programa "aberto" (servidor respondendo):
baixa, arma o ajudante conferindo que ele subiu, só então fecha; o
ajudante espera instalar terminar, reabre com janela normal,
confere o processo e avisa se não conseguir.
"""
import io
import json
import sys
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent

# 1) Ajudante: espera o PID, mata resíduo, instala silencioso, reabre, limpa
script = app.script_ajudante_atualizacao(
    Path(r"C:\Dados\atualizacao\Fototeca-Instalador-9.9.9.exe"), 4242,
    Path(r"C:\Users\su\AppData\Local\Programs\Fototeca\Fototeca.exe"))
for trecho in ["$pidPrograma = 4242", "Get-Process -Id $pidPrograma",
               "Stop-Process -Name 'Fototeca' -Force",
               "'/VERYSILENT'", "'/FORCECLOSEAPPLICATIONS'",
               "$processo.WaitForExit()",
               "Start-Process -FilePath $exeFinal",
               "-WindowStyle Normal", "-WorkingDirectory",
               "Get-Process -Name 'Fototeca'",
               "atualizar.log", "MessageBox",
               "Remove-Item -LiteralPath $instalador"]:
    assert trecho in script, f"ajudante sem: {trecho}"
# A instalação só pode vir DEPOIS da espera pelo fechamento, e a
# reabertura DEPOIS de o instalador terminar de verdade
assert script.index("Get-Process -Id") < script.index("Start-Process -FilePath $instalador")
assert script.index("WaitForExit") < script.index("Start-Process -FilePath $exeFinal")
# Reabertura não pode depender só do ExitCode (pode vir vazio)
assert "ExitCode -eq 0" not in script
# Lançador: sem janela, entrada/saída fechadas, confere que subiu
codigo = (RAIZ / "app.py").read_text(encoding="utf-8")
assert "CREATE_NO_WINDOW" in codigo and "getattr(subprocess, \"DETACHED_PROCESS\"" not in codigo
assert "processo.poll()" in codigo and "cmd.exe" in codigo

# 2) Verificação escolhe o INSTALADOR, não o Fototeca.exe solto da Release
resposta = json.dumps({
    "tag_name": "v9.9.9",
    "assets": [
        {"name": "Fototeca.exe", "size": 10,
         "browser_download_url": "https://exemplo/Fototeca.exe"},
        {"name": "Fototeca-Instalador-9.9.9.exe", "size": 1234,
         "browser_download_url": "https://exemplo/Fototeca-Instalador-9.9.9.exe"},
    ]}).encode()


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


urlopen_real = urllib.request.urlopen
urllib.request.urlopen = lambda pedido, timeout=None: Resp(resposta)
try:
    info = app.verificar_atualizacao()
finally:
    urllib.request.urlopen = urlopen_real
assert info["baixar"].endswith("Fototeca-Instalador-9.9.9.exe"), info
assert info["baixar_bytes"] == 1234, info

# 3) Fluxo com o programa aberto: POST baixa, arma ajudante e fecha depois
instalador_falso = b"MZ" + b"\0" * 1232
eventos = []
verificar_real = app.verificar_atualizacao
fechar_real = app.fechar_programa_para_atualizar
popen_real = app.subprocess.Popen
plataforma_real = sys.platform
dados_real = app.DADOS
import tempfile  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    app.DADOS = Path(tmp)
    app.verificar_atualizacao = lambda: {
        "atualizado": False, "versao_nova": "9.9.9",
        "baixar": "https://exemplo/Fototeca-Instalador-9.9.9.exe",
        "baixar_bytes": len(instalador_falso)}
    app.fechar_programa_para_atualizar = lambda: eventos.append("fechou")
    class ProcessoFalso:
        def poll(self):
            return None  # ajudante vivo, como tem que ser
    def popen_falso(*a, **k):
        eventos.append(("ajudante", a[0], k))
        return ProcessoFalso()
    app.subprocess.Popen = popen_falso
    sys.platform = "win32"
    urllib.request.urlopen = lambda pedido, timeout=None: Resp(instalador_falso)
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        pedido = urllib.request.Request(
            f"http://127.0.0.1:{servidor.server_port}/api/atualizacao/instalar",
            data=b"{}", headers={"Content-Type": "application/json"})
        # urlopen está mockado para o download; usa conexão crua p/ o POST
        import http.client
        conexao = http.client.HTTPConnection("127.0.0.1", servidor.server_port)
        conexao.request("POST", "/api/atualizacao/instalar", body=b"{}",
                        headers={"Content-Type": "application/json"})
        resp = conexao.getresponse()
        corpo = json.loads(resp.read())
        assert resp.status == 200 and corpo["ok"], corpo
        # Ajudante armado ANTES de fechar; programa fecha em seguida
        for _ in range(50):
            if len(eventos) >= 2:
                break
            threading.Event().wait(0.1)
        assert eventos[0][0] == "ajudante", eventos
        assert "powershell.exe" in eventos[0][1][0], eventos
        # Entrada/saída fechadas: herdar as do programa matava o ajudante
        assert eventos[0][2]["stdin"] is app.subprocess.DEVNULL, eventos
        assert eventos[0][2]["stdout"] is app.subprocess.DEVNULL, eventos
        assert eventos[1] == "fechou", eventos
        ajudante = Path(tmp) / "atualizacao" / "atualizar.ps1"
        assert ajudante.is_file(), "ajudante não foi gravado"
        assert "FORCECLOSEAPPLICATIONS" in ajudante.read_text(encoding="utf-8-sig")
    finally:
        servidor.shutdown()
        urllib.request.urlopen = urlopen_real
        app.verificar_atualizacao = verificar_real
        app.fechar_programa_para_atualizar = fechar_real
        app.subprocess.Popen = popen_real
        app.DADOS = dados_real
        sys.platform = plataforma_real

# 4) Instalador Inno fecha a Fototeca aberta antes de copiar (manual também)
iss = (RAIZ / "pacote" / "Fototeca.iss").read_text(encoding="utf-8")
for trecho in ["CloseApplications=force", "CloseApplicationsFilter=Fototeca.exe",
               "PrepareToInstall", "taskkill.exe", "/IM Fototeca.exe /F"]:
    assert trecho in iss, f"Fototeca.iss sem: {trecho}"

# 5) Tela usa o fluxo novo (não só link de download com o programa aberto)
html = (RAIZ / "static" / "index.html").read_text(encoding="utf-8")
assert "/api/atualizacao/instalar" in html
assert "Baixar e atualizar" in html

print("ATUALIZAÇÃO: TODOS OS TESTES PASSARAM")
