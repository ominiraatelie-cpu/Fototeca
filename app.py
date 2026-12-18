#!/usr/bin/env python3
"""
Fototeca — v1.0.15

Programa de PC (Windows) que organiza a fototeca da família sem mandar
nenhuma foto para a internet: roda só em 127.0.0.1, no PC de quem usa.
Varredura somente-leitura, rostos agrupados por pessoa (YuNet + SFace,
modelos locais), Duplicadas estilo Tinder e quarentena reversível:
nada é apagado sem a revisão final da usuária.
"""
import concurrent.futures
import hashlib
import io
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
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
VERSAO = "1.0.15"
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
    from PIL import Image, ExifTags, ImageFilter, ImageOps, ImageStat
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
    MOTOR.reagrupar_em_segundo_plano()  # índice antigo: reagrupa sem reler fotos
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
    filtrado = filtrar_resultado_decidido(carregar_resultado_varredura() or {})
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
        "grupos_parecidos": len(filtrado.get("parecidas", [])),
        "grupos_exatos": len(filtrado.get("exatas", [])),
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


def _bits_media(cinza) -> int:
    pixels = list(cinza.getdata())
    media = sum(pixels) / len(pixels)
    bits = 0
    for p in pixels:
        bits = (bits << 1) | (1 if p >= media else 0)
    return bits


def _bits_gradiente(cinza) -> int:
    """dHash: compara cada pixel com o vizinho da direita. Pega o
    desenho da foto (bordas), não só o fundo claro/escuro."""
    largura, altura = cinza.size
    pixels = list(cinza.getdata())
    bits = 0
    for y in range(altura):
        for x in range(largura - 1):
            bits = (bits << 1) | (1 if pixels[y * largura + x]
                                  > pixels[y * largura + x + 1] else 0)
    return bits


HASH_VERSAO = 2  # v2: reduz antes de converter (hash não mistura com v1)


def _bits_numpy(matriz) -> int:
    import numpy as np
    return int.from_bytes(np.packbits(matriz).tobytes(), "big")


def hash_parecida_da_imagem(im) -> tuple:
    """Três hashes perceptuais da mesma abertura: média 8x8 (a8),
    média 16x16 (a16) e gradiente 17x16 (d16).

    Só o a8 encadeava milhares de fotos de fundo parecido (print da
    Su, 18/12/2026: "Grupo com 20361 parecidas" — mockups diferentes
    no mesmo grupo). Medido numa amostra do índice dela: a8<=5 sozinho
    agrupava 64 de 216 fotos do grupo gigante; a8<=5 + a16<=32 +
    d16<=48 agrupava 11, mantendo ~80% dos pares parecidos de verdade.

    v1.0.14 (reagrupamento a ~1 foto/s no PC dela): a foto é reduzida
    para no máximo 96px ANTES de converter/girar — antes convertia e
    girava a imagem inteira (PNG de 6000x4000/33 MB decodificado por
    completo, três resizes a partir do tamanho cheio). Bits calculados
    com numpy a partir de uma base 32x32 só. Medido com PNGs grandes
    sintéticos: 1,20 -> 2,08 fotos/s só nessa parte; o ganho maior no
    PC dela é a leitura ordenada por pasta (ver reagrupar).
    """
    orientacao = 1
    try:
        orientacao = im.getexif().get(274, 1)
    except Exception:
        pass
    pequena = im
    if max(im.size) > 96:
        pequena = im.copy()
        # reducing_gap: redução em caixa por etapas, sem decodificar
        # mais do que precisa para chegar a 96px (JPEG já vem do draft)
        pequena.thumbnail((96, 96), Image.LANCZOS, reducing_gap=3.0)
    if orientacao != 1:
        pequena = ImageOps.exif_transpose(pequena)
    cinza32 = pequena.convert("L").resize((32, 32), Image.LANCZOS)
    try:
        import numpy as np
        base = np.asarray(cinza32, dtype=np.float32)
        a16 = base.reshape(16, 2, 16, 2).mean(axis=(1, 3))
        a8 = base.reshape(8, 4, 8, 4).mean(axis=(1, 3))
        grad = np.asarray(cinza32.resize((17, 16), Image.LANCZOS), dtype=np.int16)
        return (_bits_numpy(a8 >= a8.mean()),
                _bits_numpy(a16 >= a16.mean()),
                _bits_numpy(grad[:, :-1] > grad[:, 1:]))
    except Exception:
        return (_bits_media(cinza32.resize((8, 8), Image.LANCZOS)),
                _bits_media(cinza32.resize((16, 16), Image.LANCZOS)),
                _bits_gradiente(cinza32.resize((17, 16), Image.LANCZOS)))


def hash_parecida(caminho: Path):
    if not TEM_PIL:
        return None
    try:
        with Image.open(caminho) as im:
            try:
                im.draft("L", (128, 128))  # JPEG: decodifica reduzido
            except Exception:
                pass
            return hash_parecida_da_imagem(im)
    except Exception:
        return None


def ahash(caminho: Path):
    """Compatibilidade: só o hash médio 8x8."""
    h = hash_parecida(caminho)
    return h[0] if h else None


def distancia(a: int, b: int) -> int:
    return (a ^ b).bit_count()


# Limiares do critério combinado (medidos no índice da Su, ver acima)
DIST_A8, DIST_A16, DIST_D16 = 5, 32, 48


def _normalizar_hash(h):
    if isinstance(h, (list, tuple)) and len(h) == 3:
        return tuple(h)
    if isinstance(h, str) and "-" in h:
        try:
            return tuple(int(parte, 16) for parte in h.split("-"))
        except ValueError:
            return None
    if isinstance(h, int):
        return (h, None, None)
    return None


def hash_para_texto(h) -> str:
    return "-".join(f"{parte:x}" for parte in h)


def parecidas_de_verdade(h1, h2) -> bool:
    """Critério combinado: fundo (a8), detalhe (a16) e desenho (d16)
    têm que concordar. Hash antigo só com a8 usa só o a8."""
    if distancia(h1[0], h2[0]) > DIST_A8:
        return False
    if h1[1] is not None and h2[1] is not None:
        if distancia(h1[1], h2[1]) > DIST_A16:
            return False
    if h1[2] is not None and h2[2] is not None:
        if distancia(h1[2], h2[2]) > DIST_D16:
            return False
    return True


# Bandas do hash de 64 bits: com distância máxima 5, pelo princípio da
# casa dos pombos, duas fotos parecidas têm pelo menos uma banda idêntica
# (6 bandas > 5 bits diferentes). Só comparamos quem divide uma banda —
# em vez de todos contra todos (65 mil fotos = 2,1 bilhões de pares).
BANDAS = [(53, 11), (42, 11), (31, 11), (20, 11), (10, 10), (0, 10)]


def agrupar_parecidas(hashes: dict, hashes_exatos: dict = None,
                      pesos: dict = None) -> list:
    """Agrupa fotos realmente parecidas entre si, sem encadear.

    Antes era union-find (single-linkage): A~B, B~C, C~D... e o grupo
    crescia até 20.361 fotos que não se parecem (print da Su,
    18/12/2026). Agora é líder (representante): cada foto só entra num
    grupo se for parecida com a foto líder dele pelo critério
    combinado — a cadeia não anda. A líder é a maior do grupo
    (pesos = bytes), que costuma ser o original.
    """
    hashes_exatos = hashes_exatos or {}
    pesos = pesos or {}
    norm = {}
    for k, h in hashes.items():
        nh = _normalizar_hash(h)
        if nh is not None:
            norm[k] = nh
    # Hash idêntico: um representante por hash, os outros vão junto
    por_hash = {}
    for k, h in norm.items():
        por_hash.setdefault(h, []).append(k)
    representantes = []
    for chaves in por_hash.values():
        chaves.sort(key=lambda k: (-pesos.get(k, 0), str(k)))
        representantes.append(chaves[0])
    representantes.sort(key=lambda k: (-pesos.get(k, 0), str(k)))

    grupos = []          # lista de listas; [0] é a líder
    indice = {}          # (banda, valor) -> índices de grupos (líderes)
    for k in representantes:
        h = norm[k]
        candidatos = set()
        for bi, (desloc, largura) in enumerate(BANDAS):
            valor = (h[0] >> desloc) & ((1 << largura) - 1)
            candidatos.update(indice.get((bi, valor), ()))
        melhor, melhor_nota = None, None
        for gi in candidatos:
            lider = grupos[gi][0]
            if (hashes_exatos.get(k)
                    and hashes_exatos.get(k) == hashes_exatos.get(lider)):
                continue  # já é duplicada exata, não parecida
            lh = norm[lider]
            if not parecidas_de_verdade(h, lh):
                continue
            nota = (distancia(h[1], lh[1]) if h[1] is not None
                    and lh[1] is not None else 0) + \
                   (distancia(h[2], lh[2]) if h[2] is not None
                    and lh[2] is not None else 0)
            if melhor_nota is None or nota < melhor_nota:
                melhor, melhor_nota = gi, nota
        if melhor is None:
            grupos.append([k])
            gi = len(grupos) - 1
            for bi, (desloc, largura) in enumerate(BANDAS):
                valor = (h[0] >> desloc) & ((1 << largura) - 1)
                indice.setdefault((bi, valor), []).append(gi)
        else:
            grupos[melhor].append(k)

    saida = []
    for grupo in grupos:
        membros = []
        for rep in grupo:
            membros.extend(por_hash[norm[rep]])
        if len(membros) >= 2:
            saida.append(membros)
    return saida


_RE_DATA_NOME = re.compile(
    r"(19\d{2}|20\d{2})(\d{2})(\d{2})[_\- ]?(\d{2})(\d{2})(\d{2})(\d{1,3})?")


def data_hora_do_nome(nome: str):
    """Data e hora embutidas no nome (IMG_20191229_175620626).

    Câmera de celular grava o instante no nome, com milissegundos —
    é o que separa duas fotos do mesmo segundo nas Duplicadas
    (pergunta da Su, 18/12/2026: "como saber a mais antiga??").
    """
    m = _RE_DATA_NOME.search(nome or "")
    if not m:
        return None
    ano, mes, dia, hora, minuto, segundo, mili = m.groups()
    try:
        instante = datetime(int(ano), int(mes), int(dia), int(hora),
                            int(minuto), int(segundo),
                            int((mili or "0").ljust(3, "0")) * 1000)
    except ValueError:
        return None
    return instante.isoformat(timespec="milliseconds")


def completar_data_hora(dados: dict) -> dict:
    """Garante data_hora_foto + fonte rotulada, sem reler a foto.

    Ordem: EXIF (já em dados) -> nome do arquivo -> data do arquivo.
    A fonte vai junto pra tela nunca fingir precisão que não tem.
    """
    if dados.get("data_hora_foto"):
        dados.setdefault("fonte_data_hora", "EXIF")
        return dados
    do_nome = data_hora_do_nome(dados.get("nome", ""))
    if do_nome:
        dados["data_hora_foto"] = do_nome
        dados["fonte_data_hora"] = "nome do arquivo"
        if not dados.get("data_foto"):
            dados["data_foto"] = do_nome[:10]
        return dados
    if dados.get("data_hora_arquivo"):
        dados["data_hora_foto"] = dados["data_hora_arquivo"]
        dados["fonte_data_hora"] = "arquivo"
        return dados
    caminho = dados.get("caminho")
    if caminho:
        try:
            mtime = Path(caminho).stat().st_mtime
            dados["data_hora_foto"] = datetime.fromtimestamp(
                mtime).isoformat(timespec="milliseconds")
            dados["fonte_data_hora"] = "arquivo"
            return dados
        except OSError:
            pass
    if dados.get("data_foto"):
        dados["data_hora_foto"] = dados["data_foto"]
        dados["fonte_data_hora"] = "só o dia"
    return dados


def info_imagem(caminho: Path) -> dict:
    """Dimensões, data EXIF e hash perceptual numa abertura só do arquivo
    (antes eram duas aberturas por foto — pesava em dezenas de milhares)."""
    info = {"largura": None, "altura": None, "data_foto": None,
            "data_hora_foto": None, "fonte_data_hora": None, "_hash_parecida": None}
    if not TEM_PIL:
        return info
    try:
        with Image.open(caminho) as im:
            info["largura"], info["altura"] = im.size
            # orientação EXIF 5-8 gira a foto: as dimensões que a tela
            # mostra (e onde a caixa do rosto vive) são as giradas
            try:
                if im.getexif().get(274, 1) >= 5:
                    info["largura"], info["altura"] = im.size[1], im.size[0]
            except Exception:
                pass
            exif = im.getexif()
            tags = {}
            if exif:
                tags.update({ExifTags.TAGS.get(t, ""): v
                             for t, v in exif.items()})
                try:  # DateTimeOriginal/SubSec moram no IFD Exif
                    ifd = exif.get_ifd(0x8769)
                    tags.update({ExifTags.TAGS.get(t, ""): v
                                 for t, v in ifd.items()})
                except Exception:
                    pass
            bruto = tags.get("DateTimeOriginal") or tags.get("DateTime")
            if bruto:
                # "2021:03:14 10:22:31" (+ SubSec "626") -> ISO com ms
                txt = str(bruto).strip()
                if len(txt) >= 10:
                    info["data_foto"] = txt[:10].replace(":", "-")
                if len(txt) >= 19:
                    sub = str(tags.get("SubsecTimeOriginal") or tags.get("SubSecTimeOriginal")
                              or tags.get("SubsecTime") or tags.get("SubSecTime") or "").strip()
                    mili = (sub[:3].ljust(3, "0") if sub.isdigit()
                            else "000")
                    info["data_hora_foto"] = (
                        txt[:10].replace(":", "-") + "T" + txt[11:19]
                        + "." + mili)
                    info["fonte_data_hora"] = "EXIF"
            try:
                im.draft("L", (128, 128))  # JPEG: decodifica reduzido, bem mais rápido
            except Exception:
                pass
            info["_hash_parecida"] = hash_parecida_da_imagem(im)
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
        "data_hora_arquivo": datetime.fromtimestamp(
            st.st_mtime).isoformat(timespec="milliseconds"),
        "tipo": "video" if caminho.suffix.lower() in EXT_VIDEO else "foto",
    }
    if dados["tipo"] == "foto":
        dados.update(info_imagem(caminho))
    else:
        dados.update({"largura": None, "altura": None, "data_foto": None,
                      "data_hora_foto": None, "fonte_data_hora": None})
    return completar_data_hora(dados)


def _carregar_cache_varredura() -> dict:
    """Cache da varredura: foto que não mudou (tamanho+data) não é
    reaberta nem re-hasheada na próxima varredura."""
    try:
        dados = json.loads((DADOS / "cache-varredura.json").read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    except Exception:
        return {}


def _salvar_cache_varredura(cache: dict):
    try:
        temporario = DADOS / "cache-varredura.json.tmp"
        temporario.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        temporario.replace(DADOS / "cache-varredura.json")
    except OSError:
        pass


# Cache persistente de hashes das parecidas: uma linha por foto,
# gravada na hora (append). Fechar/atualizar no meio do reagrupamento
# não perde o que já foi lido — antes o cache só salvava a cada 2.000
# fotos e o reagrupamento da Su (32.921 fotos) recomeçaria do zero.
# Chave: caminho + bytes + data do arquivo; hash_v separa o método.
def _carregar_hashes_parecidas() -> dict:
    hashes = {}
    try:
        with open(DADOS / "hashes-parecidas.jsonl", encoding="utf-8") as f:
            for linha in f:
                try:
                    reg = json.loads(linha)
                except Exception:
                    continue
                if reg.get("hash_v") == HASH_VERSAO and reg.get("hash"):
                    hashes[reg["caminho"]] = reg
    except OSError:
        pass
    return hashes


def _anexar_hash_parecida(caminho, bytes_, mtime, hash_texto, arquivo=None):
    reg = {"caminho": caminho, "bytes": bytes_, "mtime": mtime,
           "hash": hash_texto, "hash_v": HASH_VERSAO}
    linha = json.dumps(reg, ensure_ascii=False) + "\n"
    if arquivo is not None:
        arquivo.write(linha)
    else:
        try:
            with open(DADOS / "hashes-parecidas.jsonl", "a",
                      encoding="utf-8") as f:
                f.write(linha)
        except OSError:
            pass
    return reg


def varrer(pasta: str, limite: int = 200000, progresso=None) -> dict:
    """Varredura somente-leitura. `progresso` é chamado com
    {etapa, feitos, total} para a tela mostrar o andamento."""
    def avisar(etapa, feitos=0, total=0):
        if progresso:
            try:
                progresso({"etapa": etapa, "feitos": feitos, "total": total})
            except Exception:
                pass

    raiz = Path(pasta).expanduser()
    if not raiz.is_dir():
        return {"erro": f"Pasta não encontrada: {pasta}"}
    avisar("Procurando fotos e vídeos nas pastas…")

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

    # Ordem por caminho: no HD externo, ler pasta a pasta em sequência
    # é muito mais rápido que pular de pasta em pasta (seek). Medido no
    # PC da Su: reagrupamento fora de ordem, 4 leitores, ~1 foto/s com
    # CPU a 10% — era o disco esperando, não o cálculo.
    arquivos.sort(key=lambda p: str(p).lower())
    itens = {}
    hashes_parecidas = {}
    total = len(arquivos)
    cache = _carregar_cache_varredura()
    cache_novo = {}

    def ler(p):
        st = p.stat()
        guardado = cache.get(str(p))
        if (guardado and guardado.get("bytes") == st.st_size
                and guardado.get("mtime") == st.st_mtime
                and (p.suffix.lower() in EXT_VIDEO
                     or (guardado.get("hash_parecida")
                         and guardado.get("hash_v") == HASH_VERSAO))):
            dados = {
                "caminho": str(p),
                "relativo": str(p.relative_to(raiz)) if raiz in p.parents or p.parent == raiz else p.name,
                "nome": p.name,
                "pasta": str(p.parent),
                "bytes": st.st_size,
                "modificado": date.fromtimestamp(st.st_mtime).isoformat(),
                "tipo": "video" if p.suffix.lower() in EXT_VIDEO else "foto",
                "largura": guardado.get("largura"),
                "altura": guardado.get("altura"),
                "data_foto": guardado.get("data_foto"),
                "data_hora_foto": guardado.get("data_hora_foto"),
                "fonte_data_hora": guardado.get("fonte_data_hora"),
                "data_hora_arquivo": datetime.fromtimestamp(
                    st.st_mtime).isoformat(timespec="milliseconds"),
                "_hash_parecida": guardado.get("hash_parecida"),
                "_sha256": guardado.get("sha256"),
                "_mtime": st.st_mtime,
            }
            return completar_data_hora(dados)
        dados = item(p, raiz)
        dados["_mtime"] = st.st_mtime
        dados["_sha256"] = None
        return dados

    # Leitura em paralelo: num HD externo com dezenas de milhares de
    # fotos, uma por vez levava horas; várias ao mesmo tempo aproveitam
    # o disco e a decodificação. Foto travada não segura as outras.
    feitos = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        futuros = {executor.submit(ler, p): p for p in arquivos}
        for futuro in concurrent.futures.as_completed(futuros):
            p = futuros[futuro]
            feitos += 1
            try:
                dados = futuro.result()
            except OSError:
                continue
            h = dados.pop("_hash_parecida", None)
            if h is not None:
                hashes_parecidas[str(p)] = h
            cache_novo[str(p)] = {
                "bytes": dados["bytes"], "mtime": dados.pop("_mtime", None),
                "largura": dados.get("largura"), "altura": dados.get("altura"),
                "data_foto": dados.get("data_foto"),
                "data_hora_foto": dados.get("data_hora_foto"),
                "fonte_data_hora": dados.get("fonte_data_hora"),
                "hash_parecida": hash_para_texto(h) if isinstance(h, tuple) else h,
                "hash_v": HASH_VERSAO,
                "sha256": dados.pop("_sha256", None),
            }
            itens[str(p)] = dados
            if feitos % 200 == 0 or feitos == total:
                avisar("Lendo data, tamanho e resolução das fotos…", feitos, total)
            if feitos % 2000 == 0:
                # checkpoint: se fechar no meio, a próxima varredura
                # reaproveita o que já foi lido em vez de recomeçar
                _salvar_cache_varredura({**cache, **cache_novo})

    # --- Duplicadas exatas: mesmo tamanho -> mesmo hash ---
    por_tamanho = {}
    for p in arquivos:
        try:
            por_tamanho.setdefault(p.stat().st_size, []).append(p)
        except OSError:
            pass
    exatas = []
    hashes_exatos = {}
    avisar("Conferindo duplicadas idênticas…", 0, total)
    candidatos = [p for tamanho, grupo in por_tamanho.items()
                  if len(grupo) >= 2 and tamanho > 0 for p in grupo]

    def hash_exato(p):
        guardado = cache_novo.get(str(p), {}).get("sha256")
        return guardado or sha256_arquivo(p)

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        futuros = {executor.submit(hash_exato, p): p for p in candidatos}
        for futuro in concurrent.futures.as_completed(futuros):
            p = futuros[futuro]
            try:
                h = futuro.result()
            except OSError:
                continue
            hashes_exatos[str(p)] = h
            if str(p) in cache_novo:
                cache_novo[str(p)]["sha256"] = h
    for tamanho, grupo in por_tamanho.items():
        if len(grupo) < 2 or tamanho == 0:
            continue
        por_hash = {}
        for p in grupo:
            h = hashes_exatos.get(str(p))
            if h:
                por_hash.setdefault(h, []).append(p)
        for h, iguais in por_hash.items():
            if len(iguais) > 1:
                exatas.append({
                    "tipo": "exata",
                    "itens": [itens[str(p)] for p in iguais if str(p) in itens],
                    "libera_bytes": tamanho * (len(iguais) - 1),
                })
    _salvar_cache_varredura(cache_novo)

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
    hashes = {str(p): hashes_parecidas[str(p)] for p in fotos if str(p) in hashes_parecidas}
    avisar("Agrupando fotos parecidas…", len(hashes), len(hashes))
    parecidas = []
    pesos = {str(p): itens[str(p)]["bytes"] for p in fotos if str(p) in itens}
    for membros in agrupar_parecidas(hashes, hashes_exatos, pesos):
        # hash guardado no grupo: reagrupar depois não relê a foto
        lista = [{**itens[m],
                  "hash_parecida": hash_para_texto(_normalizar_hash(hashes[m])),
                  "hash_v": HASH_VERSAO}
                 for m in membros if m in itens]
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

    avisar("Guardando o índice…", total, total)
    exatas.sort(key=lambda g: -g["libera_bytes"])
    parecidas.sort(key=lambda g: -g["libera_bytes"])
    resultado = {
        "pasta": str(raiz),
        "total_arquivos": len(arquivos),
        "total_bytes": sum(i["bytes"] for i in itens.values()),
        "pastas_puladas": pulados_ominira,
        "exatas": exatas,
        "parecidas": parecidas,
        "libera_exatas_bytes": sum(g["libera_bytes"] for g in exatas),
        "libera_parecidas_bytes": sum(g["libera_bytes"] for g in parecidas),
        "somente_leitura": True,
        "agrupamento": 2,
        "quando": datetime.now().isoformat(timespec="seconds"),
    }
    # Persiste para fechar/abrir (e atualizar) sem varrer de novo:
    # o card de grupos parecidos não pode voltar para "—".
    salvar_resultado_varredura(resultado)
    # A tela recebe só o que falta decidir (decisão guardada não volta)
    return filtrar_resultado_decidido(resultado)


def salvar_resultado_varredura(resultado: dict):
    try:
        temporario = DADOS / "varredura.json.tmp"
        temporario.write_text(json.dumps(resultado, ensure_ascii=False),
                              encoding="utf-8")
        temporario.replace(DADOS / "varredura.json")
    except OSError:
        pass


def carregar_resultado_varredura():
    arquivo = DADOS / "varredura.json"
    if not arquivo.is_file():
        return None
    try:
        resultado = json.loads(arquivo.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(resultado, dict) or "parecidas" not in resultado:
        return None
    # Varredura antiga guardou só o dia: completa a hora pelo nome do
    # arquivo/arquivo, sem varrer de novo (Duplicadas mostra a hora).
    for grupo in resultado.get("parecidas", []) + resultado.get("exatas", []):
        for it in grupo.get("itens", []):
            completar_data_hora(it)
    return resultado


# ---------- decisões das Duplicadas (guardadas de verdade) ----------
# Pedido da Su (18/12/2026): "quando clicar em fica as duas nao
# aparece mais em duplicadas". Antes a decisão só ia para um
# decisoes.jsonl que ninguém lia de volta — ela clicou "Ficam as
# duas" 3 vezes no mesmo grupo gigante e ele voltava sempre.
# Agora: decisoes-duplicadas.json é a fonte da verdade; a fila, o
# contador do menu e o resumo só mostram o que falta decidir.
_DECISOES_TRAVA = threading.RLock()


def _arquivo_decisoes() -> Path:
    return DADOS / "decisoes-duplicadas.json"


def _salvar_decisoes(decisoes: list):
    temporario = DADOS / "decisoes-duplicadas.json.tmp"
    temporario.write_text(json.dumps({"decisoes": decisoes},
                                     ensure_ascii=False), encoding="utf-8")
    temporario.replace(_arquivo_decisoes())


def _migrar_decisoes_antigas() -> list:
    """decisoes.jsonl antigo -> decisões de verdade, sem duplicar.

    O par decidido era os dois primeiros caminhos do grupo (A e B da
    tela). Clicar de novo no mesmo par não cria decisão nova.
    """
    decisoes, vistos = [], set()
    arquivo = DADOS / "decisoes.jsonl"
    if not arquivo.is_file():
        return decisoes
    for linha in arquivo.read_text(encoding="utf-8", errors="ignore").splitlines():
        try:
            antiga = json.loads(linha)
        except Exception:
            continue
        caminhos = antiga.get("caminhos") or []
        escolha = antiga.get("escolha")
        if escolha not in ("a", "b", "duas") or len(caminhos) < 2:
            continue
        a, b = caminhos[0], caminhos[1]
        chave = (escolha, frozenset((a, b)))
        if chave in vistos:
            continue
        vistos.add(chave)
        decisoes.append(_nova_decisao(escolha, a, b,
                                      caminhos if len(caminhos) <= 100 else None,
                                      antiga.get("quando")))
    return decisoes


def _nova_decisao(escolha: str, a: str, b: str, grupo=None,
                  quando=None) -> dict:
    decisao = {"escolha": escolha, "a": a, "b": b,
               "quando": quando or datetime.now().isoformat(timespec="seconds"),
               "aplicado": False}
    if escolha == "a":
        decisao["vencedora"], decisao["perdedora"] = a, b
    elif escolha == "b":
        decisao["vencedora"], decisao["perdedora"] = b, a
    if escolha == "duas" and grupo and len(grupo) <= 100:
        decisao["grupo"] = list(grupo)
    return decisao


def carregar_decisoes() -> list:
    """Decisões guardadas, reconciliadas com a quarentena: perdedora
    que já foi movida (manifesto esperando/apagado) está aplicada;
    restaurada volta a ser pendente (restaurar converte em 'duas',
    ver restaurar_tudo)."""
    with _DECISOES_TRAVA:
        arquivo = _arquivo_decisoes()
        if arquivo.is_file():
            try:
                decisoes = json.loads(
                    arquivo.read_text(encoding="utf-8")).get("decisoes", [])
            except Exception:
                decisoes = []
        else:
            decisoes = _migrar_decisoes_antigas()
            try:
                _salvar_decisoes(decisoes)
            except OSError:
                pass
    movidas = {e["origem"] for e in ler_manifesto()
               if e.get("status") in ("esperando", "apagado")}
    for d in decisoes:
        if d.get("perdedora"):
            d["aplicado"] = d["perdedora"] in movidas
    return decisoes


def registrar_decisao(corpo: dict) -> dict:
    escolha = corpo.get("escolha")
    caminhos = corpo.get("caminhos") or []
    a = corpo.get("a") or (caminhos[0] if len(caminhos) > 0 else None)
    b = corpo.get("b") or (caminhos[1] if len(caminhos) > 1 else None)
    if escolha not in ("a", "b", "duas") or not a or not b or a == b:
        return {"erro": "decisão inválida"}
    grupo = corpo.get("grupo") or (caminhos if escolha == "duas" else None)
    with _DECISOES_TRAVA:
        decisoes = carregar_decisoes()
        # Mesmo par de novo não duplica; decisão nova troca a antiga
        decisoes = [d for d in decisoes
                    if frozenset((d.get("a"), d.get("b"))) != frozenset((a, b))
                    or d.get("aplicado")]
        decisoes.append(_nova_decisao(escolha, a, b, grupo,
                                      corpo.get("quando")))
        _salvar_decisoes(decisoes)
    return {"ok": True, "registrado": True, "moveu_arquivo": False}


def desfazer_decisao(corpo: dict) -> dict:
    caminhos = corpo.get("caminhos") or []
    a = corpo.get("a") or (caminhos[0] if len(caminhos) > 0 else None)
    b = corpo.get("b") or (caminhos[1] if len(caminhos) > 1 else None)
    if not a or not b:
        return {"erro": "decisão inválida"}
    with _DECISOES_TRAVA:
        decisoes = carregar_decisoes()
        for i in range(len(decisoes) - 1, -1, -1):
            d = decisoes[i]
            if (frozenset((d.get("a"), d.get("b"))) == frozenset((a, b))
                    and not d.get("aplicado")):
                del decisoes[i]
                break
        _salvar_decisoes(decisoes)
    return {"ok": True}


def _marcar_decisoes_aplicadas(perdedoras_movidas: list):
    if not perdedoras_movidas:
        return
    movidas = set(perdedoras_movidas)
    with _DECISOES_TRAVA:
        decisoes = carregar_decisoes()
        mudou = False
        for d in decisoes:
            if d.get("perdedora") in movidas and not d.get("aplicado"):
                d["aplicado"] = True
                mudou = True
        if mudou:
            _salvar_decisoes(decisoes)


def filtrar_resultado_decidido(resultado: dict) -> dict:
    """Só o que falta decidir: par/grupo decidido e perdedora já
    aplicada não voltam à fila — nem fechando/abrir, nem
    atualizando, nem varrendo de novo."""
    if not resultado:
        return resultado
    decisoes = carregar_decisoes()
    perdedoras_aplicadas = {d["perdedora"] for d in decisoes
                            if d.get("perdedora") and d.get("aplicado")}
    pares_decididos = {frozenset((d["a"], d["b"])) for d in decisoes
                       if d.get("a") and d.get("b")}
    grupos_duas = [set(d["grupo"]) for d in decisoes
                   if d.get("escolha") == "duas" and d.get("grupo")]
    pendentes = [d["perdedora"] for d in decisoes
                 if d.get("perdedora") and not d.get("aplicado")]

    def filtrar_grupos(grupos):
        saida = []
        for grupo in grupos or []:
            itens = [it for it in grupo.get("itens", [])
                     if it["caminho"] not in perdedoras_aplicadas]
            if len(itens) < 2:
                continue
            caminhos = {it["caminho"] for it in itens}
            if any(caminhos <= g for g in grupos_duas):
                continue  # "ficam as duas" no grupo inteiro
            total_pares = len(itens) * (len(itens) - 1) // 2
            decididos = sum(1 for par in pares_decididos if par <= caminhos)
            if decididos >= total_pares:
                continue  # todos os pares já decididos
            maior = max(it["bytes"] for it in itens)
            saida.append({**grupo, "itens": itens,
                          "libera_bytes": sum(it["bytes"] for it in itens) - maior})
        return saida

    parecidas = filtrar_grupos(resultado.get("parecidas"))
    exatas = filtrar_grupos(resultado.get("exatas"))
    return {**resultado,
            "parecidas": parecidas,
            "exatas": exatas,
            "libera_parecidas_bytes": sum(g["libera_bytes"] for g in parecidas),
            "libera_exatas_bytes": sum(g["libera_bytes"] for g in exatas),
            "decisoes_pares": [sorted(par) for par in pares_decididos],
            "decisoes_pendentes": pendentes,
            "reagrupar_necessario": bool(
                parecidas and resultado.get("agrupamento") != 2)}


# ---------- reagrupar o resultado guardado (sem varrer tudo) ----------
# Resultado antigo (agrupamento encadeado, sem hash guardado) é
# reagrupado lendo só as fotos que estão nos grupos de parecidas,
# com progresso. Decisões guardadas continuam valendo (filtro acima).
REAGRUPAR = {"rodando": False, "etapa": "", "feitos": 0, "total": 0,
             "erro": None, "inicio": None}
_REAGRUPAR_TRAVA = threading.Lock()


def reagrupar_parecidas_guardadas(progresso=None) -> dict:
    def avisar(etapa, feitos=0, total=0):
        if progresso:
            try:
                progresso({"etapa": etapa, "feitos": feitos, "total": total})
            except Exception:
                pass

    resultado = carregar_resultado_varredura()
    if not resultado:
        return {"erro": "Nenhuma varredura guardada."}
    itens_por_caminho = {}
    for grupo in resultado.get("parecidas", []):
        for it in grupo.get("itens", []):
            itens_por_caminho[it["caminho"]] = it
    # Ordem por caminho (pasta a pasta, em sequência) + só 2 leitores:
    # no HD externo da Su, 4 leitores pulando entre pastas faziam
    # ~1 foto/s (CPU a 10%, disco em seek); sequencial o disco entrega.
    caminhos = sorted(itens_por_caminho, key=lambda c: c.lower())
    total = len(caminhos)
    cache = _carregar_cache_varredura()
    hashes_guardados = _carregar_hashes_parecidas()
    hashes = {}
    feitos = 0
    do_cache = 0

    def ler_hash(caminho):
        it = itens_por_caminho[caminho]
        reg = hashes_guardados.get(caminho) or {}
        if (reg.get("hash") and reg.get("bytes") == it["bytes"]
                and (not reg.get("mtime")
                     or not it.get("data_hora_arquivo")
                     or reg["mtime"] == it["data_hora_arquivo"])):
            return caminho, reg["hash"], True
        guardado = cache.get(caminho) or {}
        if (guardado.get("hash_parecida")
                and guardado.get("hash_v") == HASH_VERSAO
                and guardado.get("bytes") == it["bytes"]):
            return caminho, guardado["hash_parecida"], True
        if it.get("hash_parecida") and it.get("hash_v") == HASH_VERSAO:
            return caminho, it["hash_parecida"], True
        h = hash_parecida(Path(caminho))
        return caminho, (hash_para_texto(h) if h else None), False

    avisar("Reagrupando as parecidas sem encadear…", 0, total)
    # Append aberto durante o trabalho: cada hash novo cai no disco na
    # hora (flush a cada 50), então fechar/atualizar retoma do cache.
    try:
        arquivo_hashes = open(DADOS / "hashes-parecidas.jsonl", "a",
                              encoding="utf-8")
    except OSError:
        arquivo_hashes = None
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            futuros = {executor.submit(ler_hash, c): c for c in caminhos}
            for futuro in concurrent.futures.as_completed(futuros):
                feitos += 1
                try:
                    caminho, h, veio_cache = futuro.result()
                except Exception:
                    continue
                if veio_cache:
                    do_cache += 1
                if h:
                    hashes[caminho] = h
                    it = itens_por_caminho[caminho]
                    cache[caminho] = {**cache.get(caminho, {}),
                                      "bytes": it["bytes"],
                                      "hash_parecida": h,
                                      "hash_v": HASH_VERSAO}
                    if not veio_cache:
                        _anexar_hash_parecida(
                            caminho, it["bytes"],
                            it.get("data_hora_arquivo"), h,
                            arquivo=arquivo_hashes)
                        if arquivo_hashes and feitos % 50 == 0:
                            arquivo_hashes.flush()
                if feitos % 100 == 0 or feitos == total:
                    avisar("Reagrupando as parecidas sem encadear…",
                           feitos, total)
    finally:
        if arquivo_hashes:
            arquivo_hashes.close()
    _salvar_cache_varredura(cache)

    pesos = {c: itens_por_caminho[c]["bytes"] for c in hashes}
    parecidas = []
    for membros in agrupar_parecidas(hashes, pesos=pesos):
        lista = [{**itens_por_caminho[m], "hash_parecida": hashes[m],
                       "hash_v": HASH_VERSAO}
                 for m in membros if m in itens_por_caminho]
        if len(lista) < 2:
            continue
        lista.sort(key=lambda i: -i["bytes"])
        maior = lista[0]["bytes"]
        parecidas.append({"tipo": "parecida", "itens": lista,
                          "libera_bytes": sum(i["bytes"] for i in lista) - maior})
    parecidas.sort(key=lambda g: -g["libera_bytes"])
    resultado = {**resultado, "parecidas": parecidas, "agrupamento": 2,
                 "libera_parecidas_bytes": sum(g["libera_bytes"]
                                               for g in parecidas)}
    salvar_resultado_varredura(resultado)
    VARREDURA["resultado"] = resultado
    return filtrar_resultado_decidido(resultado)


def iniciar_reagrupar() -> dict:
    with _REAGRUPAR_TRAVA:
        if REAGRUPAR["rodando"]:
            return {"erro": "Já está reagrupando."}
        REAGRUPAR.update({"rodando": True, "etapa": "Começando…",
                          "feitos": 0, "total": 0, "erro": None,
                          "inicio": time.time()})

    def trabalho():
        try:
            resultado = reagrupar_parecidas_guardadas(
                progresso=lambda e: REAGRUPAR.update(
                    {"etapa": e["etapa"], "feitos": e["feitos"],
                     "total": e["total"]}))
            if resultado.get("erro"):
                REAGRUPAR["erro"] = resultado["erro"]
        except Exception as e:
            REAGRUPAR["erro"] = str(e)
        finally:
            REAGRUPAR["rodando"] = False
            REAGRUPAR["etapa"] = "Pronto" if not REAGRUPAR["erro"] else "Não consegui"

    threading.Thread(target=trabalho, daemon=True).start()
    return {"ok": True}


def status_reagrupar() -> dict:
    return {"rodando": REAGRUPAR["rodando"], "etapa": REAGRUPAR["etapa"],
            "feitos": REAGRUPAR["feitos"], "total": REAGRUPAR["total"],
            "erro": REAGRUPAR["erro"],
            "segundos": round(time.time() - REAGRUPAR["inicio"])
            if REAGRUPAR["inicio"] else 0}


# Varredura em segundo plano com progresso para a tela acompanhar
VARREDURA = {"rodando": False, "etapa": "", "feitos": 0, "total": 0,
             "resultado": None, "erro": None, "inicio": None}
_VARREDURA_TRAVA = threading.Lock()


def iniciar_varredura(pasta: str) -> dict:
    with _VARREDURA_TRAVA:
        if VARREDURA["rodando"]:
            return {"erro": "Já tem uma varredura rodando."}
        VARREDURA.update({"rodando": True, "etapa": "Começando…", "feitos": 0,
                          "total": 0, "resultado": None, "erro": None,
                          "inicio": time.time()})

    def trabalho():
        try:
            resultado = varrer(
                pasta,
                progresso=lambda e: VARREDURA.update(
                    {"etapa": e["etapa"], "feitos": e["feitos"],
                     "total": e["total"]}))
            if resultado.get("erro"):
                VARREDURA["erro"] = resultado["erro"]
            else:
                VARREDURA["resultado"] = resultado
        except Exception as e:  # nunca derruba o programa
            VARREDURA["erro"] = str(e)
        finally:
            VARREDURA["rodando"] = False
            VARREDURA["etapa"] = "Pronto" if not VARREDURA["erro"] else "Não consegui"

    threading.Thread(target=trabalho, daemon=True).start()
    return {"ok": True}


def status_varredura() -> dict:
    if VARREDURA["resultado"] is None and not VARREDURA["rodando"]:
        VARREDURA["resultado"] = carregar_resultado_varredura()
    return {"rodando": VARREDURA["rodando"], "etapa": VARREDURA["etapa"],
            "feitos": VARREDURA["feitos"], "total": VARREDURA["total"],
            "erro": VARREDURA["erro"],
            "pronto": VARREDURA["resultado"] is not None,
            "segundos": round(time.time() - VARREDURA["inicio"])
            if VARREDURA["inicio"] else 0}


# ---------- qualidade da foto (selo nas Duplicadas) ----------
# Pedido da Su (18/12/2026): indicar a mais antiga e/ou a de melhor
# qualidade — a mais nova pode ter qualidade melhor. Nitidez medida
# na hora, só do par que está na tela (não varre a fototeca inteira).
_nitidez_cache = {}


def medir_nitidez(caminho: str):
    """Variância do laplaciano em cinza reduzido: foto nítida tem
    bordas fortes e variância alta; foto borrada/comprimida, baixa.
    Só compara dentro do par — não é nota absoluta de qualidade."""
    if caminho in _nitidez_cache:
        return _nitidez_cache[caminho]
    valor = None
    if TEM_PIL:
        try:
            with Image.open(caminho) as im:
                cinza = ImageOps.exif_transpose(im).convert("L")
                cinza.thumbnail((512, 512))
                bordas = cinza.filter(ImageFilter.Kernel(
                    (3, 3), [0, 1, 0, 1, -4, 1, 0, 1, 0], scale=1))
                valor = round(ImageStat.Stat(bordas).var[0], 2)
        except Exception:
            valor = None
    _nitidez_cache[caminho] = valor
    return valor


def qualidade_foto(caminho: str) -> dict:
    """Nitidez do par das Duplicadas; só arquivo do índice/varredura."""
    if _normalizar_caminho(caminho) not in _caminhos_conhecidos():
        return {"erro": "foto fora do índice"}
    return {"caminho": caminho, "nitidez": medir_nitidez(caminho)}


# ---------- abrir a pasta da foto (caminho da foto) ----------
# Pergunta da Su (18/12/2026): "como faz pra abrir o caminho da
# foto??" — não havia jeito claro. Agora toda foto tem "📂 Abrir
# pasta da foto" (Explorer na pasta, arquivo selecionado) e
# "Copiar caminho". O backend SÓ abre caminho que está no índice
# (índice da varredura, grupos guardados ou manifesto da
# quarentena): caminho arbitrário vindo da tela é recusado, pra
# tela nunca virar um "abre qualquer arquivo do PC".
_cache_caminhos = {"chave": None, "mapa": {}}


def _normalizar_caminho(caminho) -> str:
    texto = str(caminho or "").strip().strip('"')
    if not texto:
        return ""
    return os.path.normcase(os.path.abspath(texto))


def _caminhos_conhecidos() -> dict:
    """Mapa caminho normalizado -> caminho como está no índice.

    Cacheado pela data/tamanho dos arquivos de dados: o índice da
    Su tem dezenas de milhares de fotos e reler tudo a cada clique
    no botão pesaria sem necessidade.
    """
    arquivos = [DADOS / "indice.json", DADOS / "varredura.json",
                DADOS / "quarentena.json"]
    chave = [str(DADOS)]
    for arquivo in arquivos:
        try:
            st = arquivo.stat()
            chave.append((arquivo.name, st.st_mtime_ns, st.st_size))
        except OSError:
            chave.append((arquivo.name, None, None))
    chave = tuple(chave)
    if _cache_caminhos["chave"] == chave:
        return _cache_caminhos["mapa"]
    mapa = {}

    def registrar(caminho):
        if caminho:
            mapa.setdefault(_normalizar_caminho(caminho), str(caminho))

    for it in itens_do_indice():
        registrar(it.get("caminho"))
    try:
        resultado = json.loads(
            (DADOS / "varredura.json").read_text(encoding="utf-8"))
    except Exception:
        resultado = {}
    if isinstance(resultado, dict):
        for grupo in (resultado.get("parecidas", [])
                      + resultado.get("exatas", [])):
            for it in grupo.get("itens", []):
                registrar(it.get("caminho"))
    for entrada in ler_manifesto():
        registrar(entrada.get("origem"))
        registrar(entrada.get("destino"))
    _cache_caminhos.update({"chave": chave, "mapa": mapa})
    return mapa


def comando_abrir_pasta(caminho: str, somente_pasta: bool = False,
                        plataforma: str = None) -> list:
    """Comando do explorador de arquivos, com a foto selecionada."""
    plataforma = plataforma or sys.platform
    if plataforma.startswith("win"):
        if somente_pasta:
            return ["explorer.exe", caminho]
        return ["explorer.exe", f"/select,{caminho}"]
    if plataforma == "darwin":
        return ["open", caminho] if somente_pasta else ["open", "-R", caminho]
    pasta = caminho if somente_pasta else str(Path(caminho).parent)
    return ["xdg-open", pasta]


def _lancar_explorador(comando: list):
    # O explorer.exe devolve código 1 mesmo quando abre certo:
    # lança e não espera nem confere código de saída.
    subprocess.Popen(comando, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     close_fds=True)


def abrir_pasta_foto(caminho: str, abrir=None) -> dict:
    """Abre a pasta da foto com o arquivo selecionado.

    Só caminho do índice; arquivo que sumiu mas a pasta continua lá
    abre a pasta e avisa, sem fingir que selecionou a foto.
    """
    if not str(caminho or "").strip():
        return {"erro": "Informe a foto."}
    original = _caminhos_conhecidos().get(_normalizar_caminho(caminho))
    if not original:
        return {"erro": "Essa foto não está no índice da Fototeca, "
                        "então não abro o caminho dela."}
    foto = Path(original)
    lancar = abrir or _lancar_explorador
    try:
        if foto.is_file():
            lancar(comando_abrir_pasta(original))
            return {"ok": True, "caminho": original,
                    "pasta": str(foto.parent), "selecionou": True,
                    "mensagem": "Abri a pasta com a foto selecionada 📂"}
        if foto.parent.is_dir():
            lancar(comando_abrir_pasta(str(foto.parent),
                                       somente_pasta=True))
            return {"ok": True, "caminho": original,
                    "pasta": str(foto.parent), "selecionou": False,
                    "mensagem": "Essa foto não está mais nessa pasta "
                                "(foi movida ou apagada fora da Fototeca). "
                                "Abri a pasta pra você conferir."}
    except OSError as e:
        return {"erro": f"Não consegui abrir a pasta: {e}"}
    return {"erro": "Não achei mais essa pasta — o disco pode estar "
                    "desligado ou desconectado."}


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
    novos = dict(novos)
    if "secoes_ocultas" in novos:
        # estado das setinhas de ocultar/mostrar: só chave->True,
        # com teto, pra config não virar depósito
        bruto = novos["secoes_ocultas"]
        novos["secoes_ocultas"] = {
            str(k)[:80]: True for k, v in list(bruto.items())[:500] if v
        } if isinstance(bruto, dict) else {}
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
    _marcar_decisoes_aplicadas([e["origem"] for e in movidos])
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
    # Restaurar é dizer "ficam as duas": a decisão de perdedora vira
    # "duas" pra foto restaurada não voltar à fila nem ser movida de novo
    if restaurados:
        voltas = {e["origem"] for e in restaurados}
        with _DECISOES_TRAVA:
            decisoes = carregar_decisoes()
            for d in decisoes:
                if d.get("perdedora") in voltas:
                    d["escolha"] = "duas"
                    d.pop("vencedora", None)
                    d.pop("perdedora", None)
                    d["aplicado"] = False
            _salvar_decisoes(decisoes)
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


# ---------- destaque do rostinho nas fotos da pessoa ----------
# Pedido da Su (17/12/2026): na página da pessoa, foto de grupo/print
# não mostrava onde a pessoa está. Cada foto ganha um anel sobre o
# rosto dela. A caixa do índice vive na foto já girada pela orientação
# EXIF (mesmo espaço da miniatura); a grade mostra a foto inteira em
# 4/3 com object-fit:contain (retrato não corta), então a posição do
# anel compensa a faixa vazia — é a conta de caixa_no_recorte,
# testada com retrato, paisagem, foto fora do centro e foto girada.

_dimensoes_cache = {}


def dimensoes_exibidas(caminho: str):
    """(largura, altura) da foto como a tela mostra (EXIF aplicado).

    Lê só o cabeçalho, sem decodificar a foto. Índice antigo de rostos
    não guardava dimensões; isto completa sem varrer de novo.
    """
    if caminho in _dimensoes_cache:
        return _dimensoes_cache[caminho]
    resultado = (None, None)
    if TEM_PIL:
        try:
            with Image.open(caminho) as im:
                largura, altura = im.size
                try:
                    if im.getexif().get(274, 1) >= 5:
                        largura, altura = altura, largura
                except Exception:
                    pass
                resultado = (largura, altura)
        except Exception:
            pass
    _dimensoes_cache[caminho] = resultado
    return resultado


def caixa_no_recorte(caixa, largura, altura, aspecto=4 / 3):
    """Posição do anel (%) dentro da miniatura sem corte (contain).

    Pedido da Su (18/12/2026): foto em modo retrato aparecia cortada
    no card paisagem. A grade agora mostra a foto INTEIRA
    (object-fit:contain, fundo combinando nas sobras) e o anel
    compensa a faixa vazia (letterbox) dos lados ou de cima/baixo.
    Devolve left/top/width/height do anel e posicao, em % do quadro.
    """
    x, y, w, h = caixa
    if not largura or not altura:
        return None
    aspecto_foto = largura / altura
    if aspecto_foto > aspecto:      # paisagem: sobra cima/baixo
        largura_vista, altura_vista = 1.0, aspecto / aspecto_foto
    else:                           # retrato: sobra dos lados
        largura_vista, altura_vista = aspecto_foto / aspecto, 1.0
    inicio_x = (1 - largura_vista) / 2
    inicio_y = (1 - altura_vista) / 2
    return {"left": round((inicio_x + x / largura * largura_vista) * 100, 2),
            "top": round((inicio_y + y / altura * altura_vista) * 100, 2),
            "width": round(w / largura * largura_vista * 100, 2),
            "height": round(h / altura * altura_vista * 100, 2),
            "posicao": {"x": 50, "y": 50}}

def fotos_da_pessoa_detalhadas(pessoa_id: str) -> list:
    """Fotos da pessoa com o rosto dela marcado, maior/nítido primeiro.

    Print de tela com rostinho minúsculo vai para o fim; a data continua
    visível em cada foto. Vídeo não ganha anel (a grade mostra ícone).
    """
    if not MOTOR:
        return []
    faces = MOTOR.faces_da_pessoa(pessoa_id)
    por_caminho = {it["caminho"]: it for it in itens_do_indice()}
    fotos = []
    for caminho, rosto in faces.items():
        it = por_caminho.get(caminho)
        if not it:
            continue
        foto = dict(it)
        largura, altura = rosto.get("largura"), rosto.get("altura")
        if (not largura or not altura) and it.get("tipo") != "video":
            largura, altura = dimensoes_exibidas(caminho)
        destaque = None
        if it.get("tipo") != "video" and largura and altura:
            destaque = caixa_no_recorte(rosto["caixa"], largura, altura)
        # qualidade: tamanho do rosto em relação à foto, pesado pela
        # nitidez da detecção — selfie grande primeiro, print por último
        if it.get("tipo") == "video":
            relativo = 0  # grade mostra ícone, sem anel: vai pro fim
        elif largura and altura:
            relativo = min(rosto["caixa"][2], rosto["caixa"][3]) / min(largura, altura)
        else:
            relativo = min(rosto["caixa"][2], rosto["caixa"][3]) / 4000
        foto["rosto"] = {"face_id": rosto.get("face_id"),
                         "caixa": rosto["caixa"], "nota": rosto.get("nota", 0),
                         "largura": largura, "altura": altura,
                         "destaque": destaque,
                         "qualidade": round(relativo * (0.5 + 0.5 * rosto.get("nota", 0)), 5)}
        fotos.append(foto)
    fotos.sort(key=lambda f: (f["rosto"]["qualidade"],
                              f.get("data_foto") or f.get("modificado") or ""),
               reverse=True)
    return fotos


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
        ativos = dados.get("assets", [])
        instalador = next((a for a in ativos
                           if "instalador" in a.get("name", "").lower()
                           and a.get("name", "").endswith(".exe")), None)
        if instalador is None:
            instalador = next((a for a in ativos
                               if a.get("name", "").endswith(".exe")), {})
        return {"versao_atual": VERSAO, "atualizado": False, "versao_nova": nova,
                "baixar": instalador.get("browser_download_url") or dados.get("html_url", ""),
                "baixar_bytes": instalador.get("size"),
                "mensagem": f"Tem versão nova: {nova}. Clica em Baixar e atualizar: "
                            "o programa fecha, atualiza e abre de novo sozinho, sem perder nada."}
    return {"versao_atual": VERSAO, "atualizado": True,
            "mensagem": f"Você já está na versão mais nova ({VERSAO})."}


def _ps(valor) -> str:
    """Aspas simples seguras para PowerShell."""
    return "'" + str(valor).replace("'", "''") + "'"


def script_ajudante_atualizacao(instalador: Path, pid: int, exe_final: Path) -> str:
    """Script que espera o programa fechar, instala e REABRE.

    Roda fora do Fototeca.exe: é ele que garante que nenhum arquivo do
    programa esteja em uso quando o instalador copiar por cima (o erro
    "DeleteFile falhou; código 5" da Su em 17/12/2026).

    Relato da Su em 18/12/2026: "CLICA EM ATUALIZAR, FECHA O APP E NAO
    REABRE COMO DIZ O MODAL" — no PC dela o instalador nem rodou e os
    arquivos do ajudante ficaram para trás. Correções: registro em
    atualizar.log desde a primeira linha, espera o instalador terminar
    de verdade (WaitForExit; o ExitCode do Start-Process -Wait pode
    vir vazio e travava a reabertura), reabre SEMPRE que o exe existe
    (mesmo se instalar falhar, ela não fica sem programa), com janela
    normal (não herda o escondido do ajudante), confere se o processo
    subiu, tenta de novo e, se não conseguir, avisa na tela em vez de
    prometer o que não fez.
    """
    log = instalador.parent / "atualizar.log"
    return f"""$ErrorActionPreference = 'SilentlyContinue'
$pidPrograma = {int(pid)}
$instalador = {_ps(instalador)}
$exeFinal = {_ps(exe_final)}
$log = {_ps(log)}
function Registrar($msg) {{
  try {{ "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $msg" | Out-File -FilePath $log -Append -Encoding utf8 }} catch {{}}
}}
Registrar "ajudante comecou; esperando o programa fechar (pid $pidPrograma)"
# Espera o programa fechar de verdade (até 2 minutos)
$limite = (Get-Date).AddSeconds(120)
while ((Get-Process -Id $pidPrograma -ErrorAction SilentlyContinue) -and ((Get-Date) -lt $limite)) {{
  Start-Sleep -Milliseconds 500
}}
# Qualquer resíduo do programa antigo sai antes de instalar
Stop-Process -Name 'Fototeca' -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 1
Registrar "instalando $instalador"
$processo = Start-Process -FilePath $instalador -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/FORCECLOSEAPPLICATIONS' -PassThru
if ($processo) {{ $processo.WaitForExit() }}
$codigo = if ($processo) {{ $processo.ExitCode }} else {{ 'sem processo' }}
Registrar "instalador terminou (codigo $codigo); reabrindo $exeFinal"
# Reabre sempre que o exe existe: janela NORMAL (não herda o
# escondido), na pasta dele, conferindo se o processo subiu.
$reabriu = $false
for ($tentativa = 1; $tentativa -le 3 -and -not $reabriu; $tentativa++) {{
  if (Test-Path $exeFinal) {{
    Start-Process -FilePath $exeFinal -WorkingDirectory (Split-Path $exeFinal) -WindowStyle Normal
    Start-Sleep -Seconds 4
    if (Get-Process -Name 'Fototeca' -ErrorAction SilentlyContinue) {{ $reabriu = $true }}
  }}
  if (-not $reabriu) {{ Start-Sleep -Seconds 2 }}
}}
Registrar "reabriu: $reabriu"
if (-not $reabriu) {{
  try {{
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show('A Fototeca atualizou, mas nao consegui reabrir sozinha. Clica no atalho Fototeca da Area de Trabalho.', 'Fototeca') | Out-Null
  }} catch {{}}
}}
Remove-Item -LiteralPath $instalador -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue
"""


def lancar_ajudante_atualizacao(ajudante: Path):
    """Arma o ajudante fora do programa e confere que ele subiu.

    Antes era DETACHED_PROCESS sem redirecionar entrada/saída: no PC
    da Su o PowerShell simplesmente não rodava (instalador e script
    ficaram parados na pasta, relato de 18/12/2026). Agora: sem
    janela (CREATE_NO_WINDOW), entrada/saída fechadas, grupo novo e
    conferência de que o processo continua vivo; se morrer na hora,
    tenta pelo cmd start.
    """
    comando = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
               "-WindowStyle", "Hidden", "-File", str(ajudante)]
    processo = subprocess.Popen(
        comando,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0)
                       | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)),
        close_fds=True)
    time.sleep(0.7)
    if processo.poll() is not None:
        # Morreu na largada: tenta de novo pelo cmd, que desgruda do pai
        subprocess.Popen(
            ["cmd.exe", "/c", "start", "", "/min"] + comando,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            close_fds=True)
    return processo


def fechar_programa_para_atualizar():
    """Fecha a janela (e o processo) depois que o ajudante já está rodando."""
    time.sleep(1)
    try:
        if JANELA is not None:
            JANELA.destroy()
            time.sleep(2)
    except Exception:
        pass
    os._exit(0)


def baixar_e_instalar_atualizacao() -> dict:
    """Baixa o instalador novo, arma o ajudante e fecha o programa.

    O instalador NUNCA roda com o programa aberto: quem instala é o
    ajudante, depois que este processo termina; no fim ele reabre a
    Fototeca já atualizada.
    """
    import urllib.request
    info = verificar_atualizacao()
    if info.get("atualizado") is not False or not info.get("baixar"):
        return {"ok": False, **info}
    if not sys.platform.startswith("win"):
        return {"ok": False, "erro": "Atualização automática só no Windows instalado.",
                "baixar": info["baixar"], "versao_nova": info.get("versao_nova")}
    pasta = DADOS / "atualizacao"
    pasta.mkdir(parents=True, exist_ok=True)
    # Sem resíduo: instalador/script de atualização anterior sai
    for velho in pasta.glob("Fototeca-Instalador-*.exe"):
        velho.unlink(missing_ok=True)
    instalador = pasta / f"Fototeca-Instalador-{info['versao_nova']}.exe"
    pedido = urllib.request.Request(info["baixar"], headers={"User-Agent": "Fototeca"})
    with urllib.request.urlopen(pedido, timeout=120) as resp, open(instalador, "wb") as f:
        shutil.copyfileobj(resp, f, length=1024 * 1024)
    esperado = info.get("baixar_bytes")
    if esperado and instalador.stat().st_size != esperado:
        instalador.unlink(missing_ok=True)
        return {"ok": False, "erro": "O download veio incompleto. Tenta de novo."}
    with open(instalador, "rb") as f:
        if f.read(2) != b"MZ":
            instalador.unlink(missing_ok=True)
            return {"ok": False, "erro": "O arquivo baixado não é o instalador. Tenta de novo."}
    exe_final = Path(sys.executable)
    if not exe_final.name.lower().startswith("fototeca"):
        exe_final = (Path(os.environ.get("LOCALAPPDATA") or Path.home())
                     / "Programs" / "Fototeca" / "Fototeca.exe")
    ajudante = pasta / "atualizar.ps1"
    ajudante.write_text(
        script_ajudante_atualizacao(instalador, os.getpid(), exe_final),
        encoding="utf-8-sig")
    lancar_ajudante_atualizacao(ajudante)
    threading.Thread(target=fechar_programa_para_atualizar, daemon=True).start()
    return {"ok": True, "versao_nova": info["versao_nova"],
            "mensagem": "Baixado! O programa vai fechar, atualizar e abrir de novo sozinho."}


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
        elif url.path == "/api/varrer/status":
            self._json(status_varredura())
        elif url.path == "/api/duplicadas/reagrupar/status":
            self._json(status_reagrupar())
        elif url.path == "/api/varrer/resultado":
            if VARREDURA["resultado"] is None:
                VARREDURA["resultado"] = carregar_resultado_varredura()
            if VARREDURA["resultado"] is None:
                self._json({"erro": VARREDURA["erro"] or "Varredura ainda não terminou."}, 409)
            else:
                # Só o que falta decidir: decisão guardada não volta
                self._json(filtrar_resultado_decidido(VARREDURA["resultado"]))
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
            self._json({"fotos": fotos_da_pessoa_detalhadas(pid)})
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
        elif url.path == "/api/qualidade":
            self._json(qualidade_foto(unquote(qs.get("caminho", [""])[0])))
        elif url.path == "/api/miniatura":
            try:
                tamanho = min(2000, max(160, int(qs.get("tamanho", ["640"])[0])))
            except ValueError:
                tamanho = 640
            self._miniatura(unquote(qs.get("caminho", [""])[0]), tamanho)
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

    def _miniatura(self, caminho: str, tamanho: int = 640):
        p = Path(caminho)
        if not p.is_file() or p.suffix.lower() not in EXT_IMAGEM:
            return self._json({"erro": "imagem não encontrada"}, 404)
        if TEM_PIL:
            try:
                with Image.open(p) as im:
                    im = ImageOps.exif_transpose(im).convert("RGB")
                    im.thumbnail((tamanho, tamanho))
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
        if url.path == "/api/varrer/iniciar":
            tamanho = int(self.headers.get("Content-Length", 0))
            try:
                corpo = json.loads(self.rfile.read(tamanho) or b"{}")
            except Exception:
                corpo = {}
            pasta = (corpo.get("pasta") or "").strip()
            if not pasta:
                return self._json({"erro": "Informe a pasta"}, 400)
            resultado = iniciar_varredura(pasta)
            self._json(resultado, 409 if resultado.get("erro") else 200)
        elif url.path == "/api/atualizacao/instalar":
            tamanho = int(self.headers.get("Content-Length", 0))
            if tamanho:
                self.rfile.read(tamanho)
            try:
                resultado = baixar_e_instalar_atualizacao()
            except Exception as e:
                resultado = {"ok": False, "erro": f"Não consegui baixar a atualização: {e}"}
            self._json(resultado, 200 if resultado.get("ok") else 400)
        elif url.path == "/api/config":
            tamanho = int(self.headers.get("Content-Length", 0))
            try:
                config = json.loads(self.rfile.read(tamanho) or b"{}")
            except Exception:
                return self._json({"erro": "json inválido"}, 400)
            self._json({"ok": True, "config": salvar_config(config)})
        elif url.path in ("/api/decisao", "/api/decisao/desfazer",
                          "/api/duplicadas/reagrupar/iniciar"):
            tamanho = int(self.headers.get("Content-Length", 0))
            try:
                corpo = json.loads(self.rfile.read(tamanho) or b"{}")
            except Exception:
                return self._json({"erro": "json inválido"}, 400)
            # Decisão guardada de verdade: o par/grupo não volta à fila.
            # Mover para quarentena continua etapa posterior, com aprovação.
            if url.path == "/api/decisao":
                resultado = registrar_decisao(corpo)
            elif url.path == "/api/decisao/desfazer":
                resultado = desfazer_decisao(corpo)
            else:
                resultado = iniciar_reagrupar()
            self._json(resultado, 400 if resultado.get("erro") else 200)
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
        elif url.path == "/api/foto/abrir-pasta":
            tamanho = int(self.headers.get("Content-Length", 0))
            try:
                corpo = json.loads(self.rfile.read(tamanho) or b"{}")
            except Exception:
                return self._json({"erro": "json inválido"}, 400)
            # Só abre caminho que está no índice (ver abrir_pasta_foto)
            resultado = abrir_pasta_foto(corpo.get("caminho", ""))
            self._json(resultado, 400 if resultado.get("erro") else 200)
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
            elif url.path == "/api/pessoa/remover-rosto":
                self._json(MOTOR.remover_rosto(corpo.get("id", ""),
                                               corpo.get("face_id", ""),
                                               corpo.get("acao", "")))
            elif url.path == "/api/pessoa/desfazer-remocao":
                self._json(MOTOR.desfazer_remocao(corpo.get("face_id", "")))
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
        if not icone.is_file():
            icone = BASE / "pacote" / "fototeca.ico"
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


def definir_identidade_windows():
    """AppUserModelID próprio: a barra de tarefas agrupa/mostra a
    Fototeca com o ícone embutido no exe, sem herdar ícone genérico."""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "AtelieOminira.Fototeca")
    except Exception:
        pass


def main():
    global MODO_JANELA
    definir_identidade_windows()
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
