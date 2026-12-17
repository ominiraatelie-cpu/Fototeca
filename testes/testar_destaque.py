"""Anel no rosto da pessoa (pedido da Su, 17/12/2026).

Na página da pessoa, foto de grupo/print não mostrava onde a pessoa
está. Agora cada foto tem um anel sobre o rosto dela — e a marca tem
que cair no lugar certo mesmo com o recorte 4/3 da grade e com foto
girada pela orientação EXIF. A prova aqui é desenhada: recorta a foto
como a grade recorta (object-fit:cover), desenha o anel na posição
que o servidor mandou e confere que o marcador do rosto ficou dentro.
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
from PIL import Image, ImageDraw, ImageOps  # noqa: E402
from rostos import MotorRostos  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent


def miniatura_da_grade(img, destaque=None):
    """Simula .foto{aspect-ratio:4/3} + img{object-fit:cover} com o
    object-position que o servidor mandou (recorte acompanha o rosto)."""
    largura, altura = img.size
    alvo = 4 / 3
    pos = (destaque or {}).get("posicao", {"x": 50, "y": 50})
    if largura / altura > alvo:
        nova_largura = int(altura * alvo)
        x = int((largura - nova_largura) * pos["x"] / 100)
        recorte = img.crop((x, 0, x + nova_largura, altura))
    else:
        nova_altura = int(largura / alvo)
        y = int((altura - nova_altura) * pos["y"] / 100)
        recorte = img.crop((0, y, largura, y + nova_altura))
    return recorte.resize((400, 300))


def conferir_anel(img_exibida, caixa, rotulo):
    """Desenha o anel (%) na miniatura e exige o marcador dentro dele."""
    largura, altura = img_exibida.size
    d = app.caixa_no_recorte(caixa, largura, altura)
    assert d, rotulo
    mini = miniatura_da_grade(img_exibida, d)
    # centro do anel como a tela desenha (translate -50%,-50%)
    cx = (d["left"] + d["width"] / 2) / 100 * mini.width
    cy = (d["top"] + d["height"] / 2) / 100 * mini.height
    rx = max(d["width"], 6) / 100 * mini.width / 2
    ry = max(d["height"], 8) / 100 * mini.height / 2
    # marcador magenta do "rosto" tem que estar dentro do anel
    pixels = mini.load()
    dentro = [(x, y) for y in range(mini.height) for x in range(mini.width)
              if pixels[x, y] == (255, 0, 255)
              and abs(x - cx) <= rx + 2 and abs(y - cy) <= ry + 2]
    total = sum(1 for y in range(mini.height) for x in range(mini.width)
                if pixels[x, y] == (255, 0, 255))
    assert total > 0, f"{rotulo}: marcador sumiu no recorte"
    assert len(dentro) >= total * 0.8, \
        f"{rotulo}: anel fora do rosto ({len(dentro)}/{total} dentro)"
    return d


# 1) foto larga, rosto fora do centro (à direita, encostando no corte)
larga = Image.new("RGB", (1200, 600), (40, 60, 90))
ImageDraw.Draw(larga).rectangle([900, 100, 1060, 260], fill=(255, 0, 255))
conferir_anel(larga, [900, 100, 160, 160], "larga fora do centro")

# 2) foto alta (celular em pé), rosto no terço de cima do que aparece
alta = Image.new("RGB", (600, 1200), (40, 60, 90))
ImageDraw.Draw(alta).rectangle([60, 500, 200, 640], fill=(255, 0, 255))
conferir_anel(alta, [60, 500, 140, 140], "alta fora do centro")

# 2b) print de tela alto, rostinho perto do topo: o recorte central
# cortaria o rosto; o recorte tem que acompanhar e o anel aparecer
printt = Image.new("RGB", (1080, 1920), (240, 240, 240))
ImageDraw.Draw(printt).rectangle([105, 318, 195, 408], fill=(255, 0, 255))
d_print = conferir_anel(printt, [105, 318, 90, 90], "print rostinho no topo")
assert 0 <= d_print["top"] <= 100 and 0 <= d_print["left"] <= 100, d_print

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    fotos = tmp / "fotos"
    fotos.mkdir()

    # 3) foto girada por EXIF: guardada deitada, exibida em pé.
    # A caixa do índice vive na foto exibida (600x1200), rosto em cima
    # à direita; dimensões e anel têm que respeitar a gira.
    exibida = Image.new("RGB", (600, 1200), (40, 60, 90))
    ImageDraw.Draw(exibida).rectangle([420, 430, 540, 550], fill=(255, 0, 255))
    guardada = exibida.transpose(Image.ROTATE_90)  # inverso do EXIF 6
    ex = Image.Exif()
    ex[274] = 6
    caminho_girada = fotos / "girada.jpg"
    guardada.save(caminho_girada, quality=95, exif=ex)
    assert app.dimensoes_exibidas(str(caminho_girada)) == (600, 1200), \
        app.dimensoes_exibidas(str(caminho_girada))
    info = app.info_imagem(caminho_girada)
    assert (info["largura"], info["altura"]) == (600, 1200), info
    with Image.open(caminho_girada) as im:
        mostrada = ImageOps.exif_transpose(im).convert("RGB")
    # JPEG borra a borda: procura magenta aproximado
    d = app.caixa_no_recorte([420, 430, 120, 120], 600, 1200)
    mini = miniatura_da_grade(mostrada, d)
    cx = (d["left"] + d["width"] / 2) / 100 * mini.width
    cy = (d["top"] + d["height"] / 2) / 100 * mini.height
    rx = max(d["width"], 6) / 100 * mini.width / 2
    ry = max(d["height"], 8) / 100 * mini.height / 2
    pixels = mini.load()
    magenta = [(x, y) for y in range(mini.height) for x in range(mini.width)
               if pixels[x, y][0] > 200 and pixels[x, y][1] < 80 and pixels[x, y][2] > 200]
    assert magenta, "girada: marcador sumiu"
    dentro = [p for p in magenta if abs(p[0] - cx) <= rx + 3 and abs(p[1] - cy) <= ry + 3]
    assert len(dentro) >= len(magenta) * 0.8, "girada: anel fora do rosto"

    # 4) ordenação: rosto maior/nítido primeiro, print por último,
    #    data continua em cada foto; vídeo sem anel
    def foto(nome, tamanho, data):
        p = fotos / nome
        Image.new("RGB", tamanho, (80, 80, 80)).save(p, quality=90)
        return {"caminho": str(p), "relativo": nome, "nome": nome,
                "pasta": str(fotos), "bytes": p.stat().st_size,
                "modificado": "2026-01-01", "tipo": "foto",
                "largura": tamanho[0], "altura": tamanho[1], "data_foto": data}

    itens = [
        foto("print.jpg", (1080, 1920), "2025-03-21"),     # rostinho minúsculo
        foto("grupo.jpg", (1600, 1200), "2023-03-26"),     # rosto médio
        foto("selfie.jpg", (800, 800), "2024-06-01"),      # rosto grande
        {"caminho": str(fotos / "video.mp4"), "relativo": "video.mp4",
         "nome": "video.mp4", "pasta": str(fotos), "bytes": 10,
         "modificado": "2026-01-01", "tipo": "video",
         "largura": None, "altura": None, "data_foto": None},
    ]
    (fotos / "video.mp4").write_bytes(b"0" * 10)
    caixas = {"print.jpg": [500, 300, 42, 42], "grupo.jpg": [1200, 200, 150, 150],
              "selfie.jpg": [250, 200, 320, 320], "video.mp4": [100, 100, 200, 200]}

    dados = tmp / "dados"
    dados.mkdir()
    (dados / "indice.json").write_text(json.dumps({"itens": itens}), encoding="utf-8")
    motor = MotorRostos(RAIZ / "modelos", dados)
    import hashlib
    faces_ids = []
    for it in itens:
        base = hashlib.sha1(it["caminho"].encode()).hexdigest()[:12]
        # índice antigo: sem largura/altura guardadas (completa do cabeçalho)
        motor.dados["arquivos"][it["caminho"]] = {
            "bytes": it["bytes"], "modificado": it["modificado"],
            "faces": [{"caixa": caixas[it["nome"]], "nota": 0.95, "emb": [0.0] * 128}]}
        faces_ids.append(base + ":0")
    motor.dados["pessoas"] = [{"id": "p1", "nome": "", "nascimento": "",
                               "tipo": "pessoa", "faces": faces_ids,
                               "centroide": [0.0] * 128}]

    dados_real, motor_real = app.DADOS, app.MOTOR
    app.DADOS, app.MOTOR = dados, motor
    try:
        detalhadas = app.fotos_da_pessoa_detalhadas("p1")
        nomes = [f["nome"] for f in detalhadas]
        assert nomes[:3] == ["selfie.jpg", "grupo.jpg", "print.jpg"], nomes
        assert nomes[-1] == "video.mp4", nomes
        por_nome = {f["nome"]: f for f in detalhadas}
        assert por_nome["print.jpg"]["data_foto"] == "2025-03-21"
        for nome in ("selfie.jpg", "grupo.jpg", "print.jpg"):
            rosto = por_nome[nome]["rosto"]
            assert rosto["destaque"], nome
            assert rosto["largura"] and rosto["altura"], nome
        assert por_nome["video.mp4"]["rosto"]["destaque"] is None

        servidor = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        try:
            conexao = http.client.HTTPConnection("127.0.0.1", servidor.server_port)
            conexao.request("GET", "/api/pessoa/fotos?id=p1")
            resp = conexao.getresponse()
            corpo = json.loads(resp.read())
            assert resp.status == 200, corpo
            assert [f["nome"] for f in corpo["fotos"]] == nomes
            assert corpo["fotos"][0]["rosto"]["destaque"]["width"] > 0
        finally:
            servidor.shutdown()
    finally:
        app.DADOS, app.MOTOR = dados_real, motor_real

# 5) tela: anel, alternância e foto grande com aproximar
html = (RAIZ / "static" / "index.html").read_text(encoding="utf-8")
for trecho in ("Mostrar rostinho", "anelHTML", "sem-anel", "foto-grande",
               "Aproximar no rosto", "abrirFotoGrande", "alternarRostinho"):
    assert trecho in html, trecho

print("DESTAQUE DO ROSTINHO: TODOS OS TESTES PASSARAM")
