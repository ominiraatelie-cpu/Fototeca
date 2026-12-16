#!/usr/bin/env python3
"""
Fototeca — v1.0.1

Programa de PC (Windows) que organiza a fototeca da família sem mandar
nenhuma foto para a internet: roda só em 127.0.0.1, no PC de quem usa.
Varredura somente-leitura, rostos agrupados por pessoa (YuNet + SFace,
modelos locais), Duplicadas estilo Tinder e quarentena reversível:
nada é apagado sem a revisão final da usuária.
"""
import hashlib
import io
import json
import mimetypes
import os
import shutil
import sys
import uuid
from datetime import datetime
import webbrowser
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

# Empacotado (PyInstaller): recursos vêm de _MEIPASS e os dados ficam na
# pasta do usuário (%LOCALAPPDATA%\Fototeca no Windows), para o programa
# funcionar em qualquer PC só instalando, sem Python nem Docker.
EMPACOTADO = getattr(sys, "frozen", False) or os.environ.get("FOTOTECA_INSTALADO") == "1"
VERSAO = "1.0.1"
# Fonte do botão Atualizar: GitHub Releases do repositório da Fototeca.
# Se o repositório for privado, a API sem login não enxerga as releases e
# o botão avisa com honestidade (ver RELATORIO). Dá para trocar pela
# configuração "url_atualizacao" ou pela variável FOTOTECA_UPDATE_URL.
URL_ATUALIZACAO_PADRAO = "https://api.github.com/repos/ominiraatelie-cpu/fototeca/releases/latest"
BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
STATIC = BASE / "static"
if EMPACOTADO:
    raiz_dados = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Fototeca"
else:
    raiz_dados = Path(__file__).resolve().parent
DADOS = raiz_dados / "dados"
DADOS.mkdir(parents=True, exist_ok=True)

EXT_IMAGEM = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".heic", ".tif", ".tiff"}
EXT_VIDEO = {".mp4", ".mov", ".mkv", ".avi", ".wmv", ".3gp", ".m4v"}
# Pastas que nunca entram na varredura (regra da Su + quarentena)
PASTAS_FORA = {"ominira", "' ominira", "duplicados", "fototeca - duplicadas", "$recycle.bin", "system volume information"}

try:
    from PIL import Image, ExifTags, ImageOps
    TEM_PIL = True
except Exception:
    TEM_PIL = False

# Janela própria do programa (pywebview/WebView2 no Windows). O servidor
# local continua por dentro, mas a pessoa vê só a janela "Fototeca" —
# sem abas nem barra de endereço de navegador (pedido da Su, 16/12/2026).
JANELA = None          # janela nativa, quando aberta
MODO_JANELA = "servidor"  # nativa | navegador | servidor (sem abrir nada)

try:
    from rostos import MotorRostos
    MOTOR = MotorRostos(BASE / "modelos", DADOS)
except Exception:
    MOTOR = None


def ler_indice() -> dict:
    arquivo = DADOS / "indice.json"
    if arquivo.is_file():
        try:
            return json.loads(arquivo.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def itens_do_indice() -> list:
    return ler_indice().get("itens", [])


def resumo() -> dict:
    itens = itens_do_indice()
    pessoas = MOTOR.pessoas() if MOTOR else []
    return {
        "versao": VERSAO,
        "pasta_fotos": ler_config().get("pasta_fotos", ""),
        "total_arquivos": len(itens),
        "total_bytes": sum(i.get("bytes", 0) for i in itens),
        "pessoas": len(pessoas),
        "pessoas_com_nome": len([p for p in pessoas if p["nome"]]),
        "quarentena": quarentena_status()["quantidade"],
        "rostos": MOTOR.status() if MOTOR else {"rodando": False},
        "ultimas": sorted(itens, key=lambda i: i.get("data_foto") or i.get("modificado") or "",
                           reverse=True)[:12],
    }


def sha256_arquivo(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def ahash(caminho: Path):
    """Hash perceptual simples (média 8x8). Acha parecidas: WhatsApp, recorte leve, sequência."""
    if not TEM_PIL:
        return None
    try:
        with Image.open(caminho) as im:
            cinza = im.convert("L").resize((8, 8))
            pixels = list(cinza.getdata())
        media = sum(pixels) / len(pixels)
        bits = 0
        for p in pixels:
            bits = (bits << 1) | (1 if p >= media else 0)
        return bits
    except Exception:
        return None


def distancia(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def info_imagem(caminho: Path) -> dict:
    info = {"largura": None, "altura": None, "data_foto": None}
    if not TEM_PIL:
        return info
    try:
        with Image.open(caminho) as im:
            info["largura"], info["altura"] = im.size
            exif = im.getexif()
            if exif:
                for tag_id, valor in exif.items():
                    nome = ExifTags.TAGS.get(tag_id, "")
                    if nome in ("DateTimeOriginal", "DateTime"):
                        # "2021:03:14 10:22:31" -> "2021-03-14"
                        txt = str(valor).strip()
                        if len(txt) >= 10:
                            info["data_foto"] = txt[:10].replace(":", "-")
                        break
    except Exception:
        pass
    return info


def item(caminho: Path, raiz: Path) -> dict:
    st = caminho.stat()
    dados = {
        "caminho": str(caminho),
        "relativo": str(caminho.relative_to(raiz)) if raiz in caminho.parents or caminho.parent == raiz else caminho.name,
        "nome": caminho.name,
        "pasta": str(caminho.parent),
        "bytes": st.st_size,
        "modificado": date.fromtimestamp(st.st_mtime).isoformat(),
        "tipo": "video" if caminho.suffix.lower() in EXT_VIDEO else "foto",
    }
    if dados["tipo"] == "foto":
        dados.update(info_imagem(caminho))
    else:
        dados.update({"largura": None, "altura": None, "data_foto": None})
    return dados


def varrer(pasta: str, limite: int = 200000) -> dict:
    raiz = Path(pasta).expanduser()
    if not raiz.is_dir():
        return {"erro": f"Pasta não encontrada: {pasta}"}

    arquivos = []
    pulados_ominira = 0
    for dirpath, dirnames, filenames in os.walk(raiz):
        # Nunca entra na OMINIRA nem na quarentena
        antes = len(dirnames)
        dirnames[:] = [d for d in dirnames if d.strip().lower() not in PASTAS_FORA]
        pulados_ominira += antes - len(dirnames)
        for nome in filenames:
            p = Path(dirpath) / nome
            if p.suffix.lower() in EXT_IMAGEM | EXT_VIDEO:
                arquivos.append(p)
                if len(arquivos) >= limite:
                    break

    itens = {}
    for p in arquivos:
        try:
            itens[str(p)] = item(p, raiz)
        except OSError:
            continue

    # --- Duplicadas exatas: mesmo tamanho -> mesmo hash ---
    por_tamanho = {}
    for p in arquivos:
        try:
            por_tamanho.setdefault(p.stat().st_size, []).append(p)
        except OSError:
            pass
    exatas = []
    hashes_exatos = {}
    for tamanho, grupo in por_tamanho.items():
        if len(grupo) < 2 or tamanho == 0:
            continue
        por_hash = {}
        for p in grupo:
            try:
                h = sha256_arquivo(p)
            except OSError:
                continue
            hashes_exatos[str(p)] = h
            por_hash.setdefault(h, []).append(p)
        for h, iguais in por_hash.items():
            if len(iguais) > 1:
                exatas.append({
                    "tipo": "exata",
                    "itens": [itens[str(p)] for p in iguais if str(p) in itens],
                    "libera_bytes": tamanho * (len(iguais) - 1),
                })

    # --- Parecidas: hash perceptual próximo, sem ser o mesmo arquivo ---
    fotos = [p for p in arquivos if p.suffix.lower() in EXT_IMAGEM]
    # Uma representante por duplicada exata: cópia idêntica não entra no Tinder
    vistos = set()
    unicas = []
    # representante da exata: caminho mais curto (original antes da cópia)
    for p in sorted(fotos, key=lambda p: (len(str(p)), str(p))):
        h = hashes_exatos.get(str(p))
        if h and h in vistos:
            continue
        if h:
            vistos.add(h)
        unicas.append(p)
    fotos = unicas
    hashes = {}
    for p in fotos:
        h = ahash(p)
        if h is not None:
            hashes[str(p)] = h
    pai = {k: k for k in hashes}

    def acha(x):
        while pai[x] != x:
            pai[x] = pai[pai[x]]
            x = pai[x]
        return x

    chaves = list(hashes)
    for i in range(len(chaves)):
        for j in range(i + 1, len(chaves)):
            a, b = chaves[i], chaves[j]
            if hashes_exatos.get(a) and hashes_exatos.get(a) == hashes_exatos.get(b):
                continue  # já é exata
            if distancia(hashes[a], hashes[b]) <= 5:
                pai[acha(a)] = acha(b)
    grupos = {}
    for k in chaves:
        grupos.setdefault(acha(k), []).append(k)
    parecidas = []
    for membros in grupos.values():
        if len(membros) < 2:
            continue
        lista = [itens[m] for m in membros if m in itens]
        if len(lista) < 2:
            continue
        maior = max(i["bytes"] for i in lista)
        parecidas.append({
            "tipo": "parecida",
            "itens": sorted(lista, key=lambda i: -i["bytes"]),
            "libera_bytes": sum(i["bytes"] for i in lista) - maior,
        })

    # Índice da varredura: base para a etapa de rostos não recomeçar do zero
    try:
        with open(DADOS / "indice.json", "w", encoding="utf-8") as f:
            json.dump({"pasta": str(raiz), "itens": list(itens.values())}, f, ensure_ascii=False)
    except OSError:
        pass

    exatas.sort(key=lambda g: -g["libera_bytes"])
    parecidas.sort(key=lambda g: -g["libera_bytes"])
    return {
        "pasta": str(raiz),
        "total_arquivos": len(arquivos),
        "total_bytes": sum(i["bytes"] for i in itens.values()),
        "pastas_puladas": pulados_ominira,
        "exatas": exatas,
        "parecidas": parecidas,
        "libera_exatas_bytes": sum(g["libera_bytes"] for g in exatas),
        "libera_parecidas_bytes": sum(g["libera_bytes"] for g in parecidas),
        "somente_leitura": True,
    }


# ---------------- quarentena (FOTOTECA - DUPLICADAS) ----------------

def ler_config() -> dict:
    arquivo = DADOS / "config.json"
    if arquivo.is_file():
        try:
            return json.loads(arquivo.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def salvar_config(novos: dict) -> dict:
    config = ler_config()
    config.update({k: v for k, v in novos.items() if v is not None})
    (DADOS / "config.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    return config


def ler_manifesto() -> list:
    arquivo = DADOS / "quarentena.json"
    if arquivo.is_file():
        try:
            return json.loads(arquivo.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []


def salvar_manifesto(entradas: list):
    (DADOS / "quarentena.json").write_text(
        json.dumps(entradas, ensure_ascii=False, indent=2), encoding="utf-8")


def destino_livre(pasta: Path, nome: str) -> Path:
    destino = pasta / nome
    if not destino.exists():
        return destino
    base, ext = Path(nome).stem, Path(nome).suffix
    n = 1
    while True:
        destino = pasta / f"{base} ({n}){ext}"
        if not destino.exists():
            return destino
        n += 1


def aplicar_decisoes(perdedoras: list) -> dict:
    """Move as perdedoras para a pasta de duplicadas escolhida pela pessoa.
    Registra origem/destino no manifesto. Nada é apagado aqui."""
    pasta_txt = ler_config().get("pasta_duplicadas", "").strip()
    if not pasta_txt:
        return {"erro": "Escolha primeiro a pasta de duplicadas (tela Quarentena)."}
    pasta = Path(pasta_txt).expanduser()
    pasta.mkdir(parents=True, exist_ok=True)
    entradas = ler_manifesto()
    movidos, erros = [], []
    for caminho in perdedoras:
        origem = Path(caminho)
        if not origem.is_file():
            erros.append({"caminho": caminho, "erro": "arquivo não encontrado"})
            continue
        partes = {parte.strip().lower() for parte in origem.parts}
        if "ominira" in partes:
            erros.append({"caminho": caminho, "erro": "pasta OMINIRA nunca é tocada"})
            continue
        if pasta.resolve() in origem.resolve().parents:
            erros.append({"caminho": caminho, "erro": "já está na pasta de duplicadas"})
            continue
        destino = destino_livre(pasta, origem.name)
        try:
            tamanho = origem.stat().st_size
            shutil.move(str(origem), str(destino))
        except OSError as e:
            erros.append({"caminho": caminho, "erro": str(e)})
            continue
        entrada = {
            "id": uuid.uuid4().hex,
            "origem": str(origem),
            "destino": str(destino),
            "bytes": tamanho,
            "quando": datetime.now().isoformat(timespec="seconds"),
            "status": "esperando",
        }
        entradas.append(entrada)
        movidos.append(entrada)
    salvar_manifesto(entradas)
    return {"movidos": movidos, "erros": erros, "pasta": str(pasta)}


def quarentena_status() -> dict:
    esperando = [e for e in ler_manifesto()
                 if e.get("status") == "esperando" and Path(e["destino"]).is_file()]
    return {
        "pasta": ler_config().get("pasta_duplicadas", ""),
        "quantidade": len(esperando),
        "bytes": sum(e.get("bytes", 0) for e in esperando),
        "itens": esperando,
    }


def restaurar_tudo() -> dict:
    entradas = ler_manifesto()
    restaurados, erros = [], []
    for e in entradas:
        if e.get("status") != "esperando":
            continue
        destino_atual, origem = Path(e["destino"]), Path(e["origem"])
        if not destino_atual.is_file():
            erros.append({"caminho": e["destino"], "erro": "não está mais na pasta"})
            continue
        origem.parent.mkdir(parents=True, exist_ok=True)
        volta = destino_livre(origem.parent, origem.name)
        try:
            shutil.move(str(destino_atual), str(volta))
        except OSError as ex:
            erros.append({"caminho": e["destino"], "erro": str(ex)})
            continue
        e["status"] = "restaurado"
        e["restaurado_para"] = str(volta)
        restaurados.append(e)
    salvar_manifesto(entradas)
    return {"restaurados": restaurados, "erros": erros}


def apagar_tudo() -> dict:
    """Apaga só o que o programa moveu e registrou no manifesto.
    Arquivo colocado na pasta na mão nunca é tocado."""
    entradas = ler_manifesto()
    apagados, erros, liberados = [], [], 0
    for e in entradas:
        if e.get("status") != "esperando":
            continue
        destino = Path(e["destino"])
        if not destino.is_file():
            e["status"] = "sumiu"
            continue
        try:
            liberados += destino.stat().st_size
            destino.unlink()
        except OSError as ex:
            erros.append({"caminho": e["destino"], "erro": str(ex)})
            continue
        e["status"] = "apagado"
        apagados.append(e)
    salvar_manifesto(entradas)
    return {"apagados": apagados, "erros": erros, "bytes_liberados": liberados}


def biblioteca(limite=600) -> dict:
    """Fotos do índice agrupadas por mês (data da foto; sem ela, mês do arquivo)."""
    meses = {}
    for it in itens_do_indice():
        data = it.get("data_foto") or it.get("modificado") or ""
        chave = data[:7] if len(data) >= 7 else "sem-data"
        meses.setdefault(chave, []).append({**it, "data_certa": bool(it.get("data_foto"))})
    saida = []
    restantes = limite
    for chave in sorted(meses, reverse=True):
        lista = sorted(meses[chave], key=lambda i: i.get("data_foto") or i.get("modificado") or "",
                       reverse=True)
        saida.append({"mes": chave, "total": len(lista), "itens": lista[:restantes]})
        restantes -= min(restantes, len(lista))
        if restantes <= 0:
            break
    return {"meses": saida, "total": len(itens_do_indice())}


def buscar_texto(termo: str) -> dict:
    """Busca por nome de arquivo, pasta e pessoa nomeada (sem nuvem)."""
    termo = (termo or "").strip().lower()
    if not termo:
        return {"itens": []}
    pessoas = {p["nome"].lower(): p["id"] for p in (MOTOR.pessoas() if MOTOR else []) if p["nome"]}
    caminhos_pessoa = set()
    for nome, pid in pessoas.items():
        if termo in nome or nome in termo:
            caminhos_pessoa.update(MOTOR.fotos_da_pessoa(pid))
    itens = [it for it in itens_do_indice()
             if termo in it["nome"].lower() or termo in it["relativo"].lower()
             or it["caminho"] in caminhos_pessoa]
    return {"itens": itens[:300], "total": len(itens)}


def buscar_idade(pessoa_id: str, meses: int, nascimento: str = "") -> dict:
    pessoa = None
    if MOTOR:
        pessoa = next((p for p in MOTOR.pessoas() + MOTOR.pessoas("pet")
                       if p["id"] == pessoa_id), None)
    nasc = nascimento or (pessoa or {}).get("nascimento", "")
    if not nasc:
        return {"erro": "Falta a data de nascimento dessa pessoa (cadastra uma vez, em Pessoas)."}
    intervalo = intervalo_idade(nasc, meses)
    caminhos = set(MOTOR.fotos_da_pessoa(pessoa_id)) if MOTOR and pessoa_id else set()
    por_caminho = {it["caminho"]: it for it in itens_do_indice()}
    com_data, sem_data = [], []
    for caminho in caminhos:
        it = por_caminho.get(caminho)
        if not it:
            continue
        if not it.get("data_foto"):
            sem_data.append(it)
        elif intervalo["inicio"] <= it["data_foto"] < intervalo["fim_exclusivo"]:
            com_data.append(it)
    com_data.sort(key=lambda i: i["data_foto"])
    return {"pessoa": (pessoa or {}).get("nome", ""), "meses": meses,
            "intervalo": intervalo, "fotos": com_data, "sem_data_certa": sem_data}


def verificar_atualizacao() -> dict:
    """Consulta o GitHub Releases (só a versão; nenhuma foto sai do PC)."""
    import urllib.request
    url = (os.environ.get("FOTOTECA_UPDATE_URL")
           or ler_config().get("url_atualizacao")
           or URL_ATUALIZACAO_PADRAO)
    try:
        pedido = urllib.request.Request(url, headers={"User-Agent": "Fototeca"})
        with urllib.request.urlopen(pedido, timeout=8) as resp:
            dados = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return {"versao_atual": VERSAO, "atualizado": None,
                "mensagem": "Não consegui verificar agora (sem internet ou fonte ainda não publicada). "
                            "Suas fotos e decisões estão seguras."}
    nova = (dados.get("tag_name") or "").lstrip("v")
    def tupla(v):
        return tuple(int(x) if x.isdigit() else 0 for x in v.split("."))
    if nova and tupla(nova) > tupla(VERSAO):
        baixar = next((a.get("browser_download_url") for a in dados.get("assets", [])
                       if a.get("name", "").endswith(".exe")), dados.get("html_url", ""))
        return {"versao_atual": VERSAO, "atualizado": False, "versao_nova": nova,
                "baixar": baixar,
                "mensagem": f"Tem versão nova: {nova}. Baixa o instalador e instala por cima, sem perder nada."}
    return {"versao_atual": VERSAO, "atualizado": True,
            "mensagem": f"Você já está na versão mais nova ({VERSAO})."}


def intervalo_idade(nascimento: str, meses: int) -> dict:
    """Intervalo de datas em que a pessoa tinha exatamente `meses` meses."""
    ano, mes, dia = (int(x) for x in nascimento.split("-"))

    def soma_meses(m):
        total = (ano * 12 + (mes - 1)) + m
        a, mm = divmod(total, 12)
        # último dia válido do mês
        import calendar
        d = min(dia, calendar.monthrange(a, mm + 1)[1])
        return date(a, mm + 1, d)

    inicio = soma_meses(meses)
    fim = soma_meses(meses + 1)
    return {"inicio": inicio.isoformat(), "fim_exclusivo": fim.isoformat(), "meses": meses}


def escolher_pasta():
    """Abre o seletor de pasta do sistema. Retorna (pasta_ou_None, erro_ou_None).

    Dentro da janela própria, usa o diálogo dela (fica na frente, modal);
    fora dela, tkinter; no instalador embutido (sem tkinter), PowerShell.
    """
    if JANELA is not None:
        try:
            import webview
            resultado = JANELA.create_file_dialog(webview.FOLDER_DIALOG)
            if resultado:
                return str(resultado[0]), None
            return None, None  # pessoa cancelou
        except Exception:
            pass  # cai para os seletores abaixo
    try:
        import tkinter as tk
        from tkinter import filedialog
        raiz = tk.Tk(); raiz.withdraw(); raiz.attributes("-topmost", True)
        pasta = filedialog.askdirectory(title="Escolha a pasta")
        raiz.destroy()
        return (pasta or None), None
    except Exception:
        pass
    if sys.platform.startswith("win"):
        try:
            import subprocess
            script = (
                "Add-Type -AssemblyName System.Windows.Forms;"
                "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
                "$d.Description = 'Escolha a pasta';"
                "$d.ShowNewFolderButton = $true;"
                "if ($d.ShowDialog() -eq 'OK') { [Console]::Out.Write($d.SelectedPath) }"
            )
            r = subprocess.run(
                ["powershell", "-NoProfile", "-STA", "-Command", script],
                capture_output=True, text=True, timeout=300)
            pasta = (r.stdout or "").strip()
            return (pasta or None), None
        except Exception as e:
            return None, str(e)
    return None, "seletor de pasta indisponível neste sistema"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, obj, status=200):
        corpo = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        url = urlparse(self.path)
        qs = parse_qs(url.query)
        if url.path in ("/", "/index.html"):
            arquivo = STATIC / "index.html"
            corpo = arquivo.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)
        elif url.path == "/api/saude":
            self._json({"ok": True, "versao": VERSAO, "pillow": TEM_PIL,
                        "janela": MODO_JANELA,
                        "rostos": bool(MOTOR and MOTOR.disponivel())})
        elif url.path == "/api/varrer":
            pasta = unquote(qs.get("pasta", [""])[0])
            if not pasta:
                return self._json({"erro": "Informe a pasta"}, 400)
            self._json(varrer(pasta))
        elif url.path == "/api/indice":
            arquivo = DADOS / "indice.json"
            if arquivo.is_file():
                dados = json.loads(arquivo.read_text(encoding="utf-8"))
                self._json({"pasta": dados.get("pasta"), "total": len(dados.get("itens", []))})
            else:
                self._json({"pasta": None, "total": 0})
        elif url.path == "/api/atualizacao":
            self._json(verificar_atualizacao())
        elif url.path == "/api/resumo":
            self._json(resumo())
        elif url.path == "/api/biblioteca":
            self._json(biblioteca())
        elif url.path == "/api/buscar":
            self._json(buscar_texto(unquote(qs.get("q", [""])[0])))
        elif url.path == "/api/idade-busca":
            try:
                self._json(buscar_idade(qs.get("pessoa", [""])[0],
                                         int(qs.get("meses", ["0"])[0]),
                                         qs.get("nascimento", [""])[0]))
            except Exception as e:
                self._json({"erro": str(e)}, 400)
        elif url.path == "/api/pessoas":
            tipo = qs.get("tipo", ["pessoa"])[0]
            self._json({"pessoas": MOTOR.pessoas(tipo) if MOTOR else [],
                        "status": MOTOR.status() if MOTOR else {}})
        elif url.path == "/api/pessoa/fotos":
            pid = qs.get("id", [""])[0]
            por_caminho = {it["caminho"]: it for it in itens_do_indice()}
            fotos = [por_caminho[c] for c in (MOTOR.fotos_da_pessoa(pid) if MOTOR else [])
                     if c in por_caminho]
            fotos.sort(key=lambda i: i.get("data_foto") or i.get("modificado") or "", reverse=True)
            self._json({"fotos": fotos})
        elif url.path == "/api/rostos/status":
            self._json(MOTOR.status() if MOTOR else {"erro": "motor indisponível"})
        elif url.path == "/api/rosto":
            self._rosto(qs)
        elif url.path == "/api/escolher-pasta":
            # seletor de pasta nativo, aberto pelo programa local.
            # Instalador embutido não traz tkinter: no Windows usa a
            # janelinha do próprio sistema (PowerShell + Windows Forms).
            pasta, erro = escolher_pasta()
            self._json({"pasta": pasta, **({"erro": erro} if erro else {})})
        elif url.path == "/api/quarentena":
            self._json(quarentena_status())
        elif url.path == "/api/config":
            self._json(ler_config())
        elif url.path == "/api/idade":
            try:
                self._json(intervalo_idade(qs["nascimento"][0], int(qs["meses"][0])))
            except Exception as e:
                self._json({"erro": str(e)}, 400)
        elif url.path == "/api/miniatura":
            self._miniatura(unquote(qs.get("caminho", [""])[0]))
        else:
            self._json({"erro": "não encontrado"}, 404)

    def _rosto(self, qs):
        """Recorte quadrado do rostinho para a tela Pessoas."""
        caminho = unquote(qs.get("caminho", [""])[0])
        p = Path(caminho)
        if not p.is_file() or not TEM_PIL:
            return self._json({"erro": "imagem não encontrada"}, 404)
        try:
            x, y, w, h = (int(float(qs[k][0])) for k in ("x", "y", "w", "h"))
            with Image.open(p) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                lado = int(max(w, h) * 1.7)
                cx, cy = x + w // 2, y + int(h * 0.45)
                caixa = (max(0, cx - lado // 2), max(0, cy - lado // 2),
                         min(im.width, cx + lado // 2), min(im.height, cy + lado // 2))
                recorte = im.crop(caixa)
                recorte.thumbnail((320, 320))
                buf = io.BytesIO()
                recorte.save(buf, "JPEG", quality=85)
            corpo = buf.getvalue()
        except Exception as e:
            return self._json({"erro": str(e)}, 400)
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def _miniatura(self, caminho: str):
        p = Path(caminho)
        if not p.is_file() or p.suffix.lower() not in EXT_IMAGEM:
            return self._json({"erro": "imagem não encontrada"}, 404)
        if TEM_PIL:
            try:
                with Image.open(p) as im:
                    im = ImageOps.exif_transpose(im).convert("RGB")
                    im.thumbnail((640, 640))
                    buf = io.BytesIO()
                    im.save(buf, "JPEG", quality=82)
                corpo = buf.getvalue()
                tipo = "image/jpeg"
            except Exception:
                corpo = p.read_bytes()
                tipo = mimetypes.guess_type(p.name)[0] or "image/jpeg"
        else:
            corpo = p.read_bytes()
            tipo = mimetypes.guess_type(p.name)[0] or "image/jpeg"
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def do_POST(self):
        url = urlparse(self.path)
        if url.path == "/api/config":
            tamanho = int(self.headers.get("Content-Length", 0))
            try:
                config = json.loads(self.rfile.read(tamanho) or b"{}")
            except Exception:
                return self._json({"erro": "json inválido"}, 400)
            self._json({"ok": True, "config": salvar_config(config)})
        elif url.path == "/api/decisao":
            tamanho = int(self.headers.get("Content-Length", 0))
            try:
                decisao = json.loads(self.rfile.read(tamanho) or b"{}")
            except Exception:
                return self._json({"erro": "json inválido"}, 400)
            # Só registra. Mover para quarentena é etapa posterior, com aprovação.
            with open(DADOS / "decisoes.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(decisao, ensure_ascii=False) + "\n")
            self._json({"ok": True, "registrado": True, "moveu_arquivo": False})
        elif url.path == "/api/achar-por-foto":
            tamanho = int(self.headers.get("Content-Length", 0))
            conteudo = self.rfile.read(tamanho)
            if not MOTOR or not MOTOR.disponivel():
                return self._json({"erro": "Motor de rostos indisponível."}, 400)
            try:
                faces = MOTOR.detectar_bytes(conteudo)
            except Exception as e:
                return self._json({"erro": f"Não consegui ler essa foto: {e}"}, 400)
            if not faces:
                return self._json({"erro": "Não achei nenhum rostinho nessa foto. Tenta uma foto mais nítida, de frente."})
            maior = max(faces, key=lambda f: f["caixa"][2] * f["caixa"][3])
            resultado = MOTOR.achar_por_embedding(maior["emb"])
            por_caminho = {it["caminho"]: it for it in itens_do_indice()}
            resultado["fotos"] = [{**por_caminho[f["caminho"]], "semelhanca": f["semelhanca"]}
                                   for f in resultado["fotos"] if f["caminho"] in por_caminho]
            resultado["rostos_na_referencia"] = len(faces)
            self._json(resultado)
        elif url.path.startswith("/api/rostos/") or url.path.startswith("/api/pessoa/"):
            tamanho = int(self.headers.get("Content-Length", 0))
            try:
                corpo = json.loads(self.rfile.read(tamanho) or b"{}")
            except Exception:
                corpo = {}
            if not MOTOR:
                return self._json({"erro": "Motor de rostos indisponível."}, 400)
            if url.path == "/api/rostos/iniciar":
                self._json(MOTOR.iniciar(itens_do_indice()))
            elif url.path == "/api/rostos/pausar":
                self._json(MOTOR.pausar(True))
            elif url.path == "/api/rostos/retomar":
                self._json(MOTOR.pausar(False))
            elif url.path == "/api/pessoa/nomear":
                self._json(MOTOR.nomear(corpo.get("id", ""), corpo.get("nome", ""),
                                        corpo.get("nascimento", "")))
            elif url.path == "/api/pessoa/juntar":
                self._json(MOTOR.juntar(corpo.get("ids", [])))
            elif url.path == "/api/pessoa/tipo":
                self._json(MOTOR.definir_tipo(corpo.get("id", ""), corpo.get("tipo", "")))
            else:
                self._json({"erro": "não encontrado"}, 404)
        elif url.path in ("/api/quarentena/aplicar", "/api/quarentena/restaurar", "/api/quarentena/apagar"):
            tamanho = int(self.headers.get("Content-Length", 0))
            try:
                corpo = json.loads(self.rfile.read(tamanho) or b"{}")
            except Exception:
                corpo = {}
            if url.path.endswith("/aplicar"):
                resultado = aplicar_decisoes(corpo.get("perdedoras", []))
                self._json(resultado, 400 if "erro" in resultado else 200)
            elif url.path.endswith("/restaurar"):
                self._json(restaurar_tudo())
            else:
                self._json(apagar_tudo())
        else:
            self._json({"erro": "não encontrado"}, 404)


def abrir_janela_nativa(endereco: str) -> bool:
    """Abre a janela própria do programa (pywebview; no Windows, WebView2,
    que já vem no Windows 10/11). Retorna True se a janela abriu e fechou
    normalmente; False se não deu (aí quem chama cai para o navegador)."""
    global JANELA, MODO_JANELA
    try:
        import webview
    except Exception:
        return False
    try:
        JANELA = webview.create_window(
            "Fototeca", endereco, width=1440, height=900,
            min_size=(1024, 640))
        MODO_JANELA = "nativa"
        icone = BASE / "fototeca.ico"
        opcoes = {}
        if sys.platform.startswith("win"):
            opcoes["gui"] = "edgechromium"  # WebView2, sem navegador visível
        if icone.is_file():
            opcoes["icon"] = str(icone)
        webview.start(**opcoes)
        return True
    except Exception:
        JANELA = None
        MODO_JANELA = "servidor"
        return False


def main():
    global MODO_JANELA
    porta = int(os.environ.get("PORTA", "8765"))
    # Se a porta estiver ocupada (já aberto), usa a próxima livre
    servidor = None
    for tentativa in range(porta, porta + 20):
        try:
            servidor = ThreadingHTTPServer(("127.0.0.1", tentativa), Handler)
            porta = tentativa
            break
        except OSError:
            continue
    if servidor is None:
        raise SystemExit("Não consegui abrir uma porta local para a Fototeca.")
    endereco = f"http://127.0.0.1:{porta}"
    print(f"Fototeca {VERSAO} rodando em {endereco} (só neste PC)")
    print("Varredura somente leitura. Mover/apagar só nas Duplicadas, com a sua decisão.")
    abrir = EMPACOTADO or "--abrir" in sys.argv
    if abrir and os.environ.get("FOTOTECA_SEM_JANELA") != "1":
        # Servidor numa thread; a janela própria manda no programa:
        # fechou a janela, o programa fecha junto.
        import threading
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        if abrir_janela_nativa(endereco):
            servidor.shutdown()
            return
        # Fallback honesto: sem janela nativa neste PC, abre no navegador
        # (melhor abrir assim do que não abrir).
        MODO_JANELA = "navegador"
        webbrowser.open(endereco)
        threading.Event().wait()  # servidor já roda na thread; espera aqui
        return
    servidor.serve_forever()


if __name__ == "__main__":
    main()
