"""Regressão 18/12/2026: clique duplo abre a foto + cabeçalho do
Achar por foto + data/hora nas Duplicadas.

Pedidos da Su: "clicar 2x deve abri a foto" e "como saber a mais
antiga??" (A = IMG_20191229_175620626, B = IMG_20191229_175619885:
B é a mais antiga por 741 ms). Bug do print: o cabeçalho repetia
"sem nome ainda, sem nome ainda..." dezenas de vezes.
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

RAIZ = pathlib.Path(__file__).resolve().parent.parent
html = (RAIZ / "static" / "index.html").read_text(encoding="utf-8")

# --- clique duplo em todas as grades + candidatas, sem decidir ---
for trecho in ('document.addEventListener("dblclick"',
               ".foto[data-caminho]", ".candidata .img[data-caminho]",
               "fotosPorCaminho", "registrarFoto",
               "dois cliques abre a foto grande",
               # botão dentro da foto e setinha fora do clique duplo
               'closest("button, input, select, a, .secao-cab")',
               # juntando: clique simples espera, 2º clique abre em vez
               # de selecionar+desselecionar
               "clicarPessoaComEspera", "cliquePessoaTimer",
               # remover rosto não dispara 2x
               "removendoRostos"):
    assert trecho in html, trecho
# fotoHTML registra e carrega o caminho; map sem índice-como-comAcoes
assert 'data-caminho="${esc(it.caminho)}"' in html
assert ".map(fotoHTML)" not in html
# foto grande usa dimensão do item mesmo sem rosto (Biblioteca etc.)
assert "it.largura" in html and "it.altura" in html

# --- cabeçalho: sem repetição, com contagem, no máximo 3 nomes ---
assert 'join(", ")' not in html.split("porfoto-aviso")[1].split(";")[0]
assert "resumoGruposPorFoto(r.grupos)" in html

# --- Duplicadas: qualidade + sugerida, decisão dela ---
for trecho in ("compararQualidade", "melhor qualidade",
               "sugerida pra ficar", "selo-qualidade", "selo-sugerida",
               "/api/qualidade", "buscarNitidezDoPar",
               "A decisão é sua"):
    assert trecho in html, trecho

# --- Duplicadas: hora completa, selo e diferença ---
for trecho in ("fmtDataHora", "compararInstantes", "diferencaTexto",
               "mais antiga", "mais nova", "selo-antiga", "selo-nova",
               "fonte_data_hora", "hora do "):
    assert trecho in html, trecho


def extrair_funcao(nome):
    inicio = html.index(f"function {nome}(")
    profundidade = 0
    for i in range(html.index("{", inicio), len(html)):
        if html[i] == "{":
            profundidade += 1
        elif html[i] == "}":
            profundidade -= 1
            if profundidade == 0:
                return html[inicio:i + 1]
    raise AssertionError(nome)


node = shutil.which("node")
if node:
    # sintaxe do script inteiro: template quebrado não passa mais
    js = re.search(r"<script>(.*)</script>", html, re.S).group(1)
    arquivo_js = pathlib.Path(tempfile.mkdtemp()) / "fototeca.js"
    arquivo_js.write_text(js, encoding="utf-8")
    checagem = subprocess.run([node, "--check", str(arquivo_js)],
                              capture_output=True, text=True, timeout=60)
    assert checagem.returncode == 0, checagem.stderr
    script = """
const esc = s => String(s ?? "");
const fmtData = d => d ? d.split("-").reverse().join("/") : "sem data certa";
""" + "\n".join(extrair_funcao(n) for n in (
        "resumoGruposPorFoto", "fmtDataHora", "diferencaTexto",
        "compararInstantes", "compararQualidade")) + """
const assert = require("assert");
// bug do print: dezenas de grupos sem nome viram contagem única
let r = resumoGruposPorFoto(Array.from({length: 37}, () => ({nome: ""})));
assert.strictEqual(r, "<b>37 grupo(s) sem nome ainda</b>", r);
// nome repetido uma vez só + contagem dos sem nome
r = resumoGruposPorFoto([{nome: "Heitor"}, {nome: "heitor"},
                         {nome: ""}, {nome: ""}, {nome: "  "}]);
assert.strictEqual(r, "<b>Heitor</b> e <b>3 grupo(s) sem nome ainda</b>", r);
// no máximo 3 nomes escritos
r = resumoGruposPorFoto(["A","B","C","D","E"].map(nome => ({nome})));
assert.strictEqual(r, "<b>A</b> e <b>B</b> e <b>C</b> e <b>e mais 2 nome(s)</b>", r);
assert.strictEqual(resumoGruposPorFoto([]), "");
// caso real da Su: B mais antiga por 741 ms
const a = {data_hora_foto: "2019-12-29T17:56:20.626"};
const b = {data_hora_foto: "2019-12-29T17:56:19.885"};
const cmp = compararInstantes(a, b);
assert.strictEqual(cmp.antiga, "B", JSON.stringify(cmp));
assert.strictEqual(cmp.nova, "A");
assert.ok(cmp.texto.includes("741 milissegundo"), cmp.texto);
assert.ok(cmp.texto.includes("menos de 1 segundo"), cmp.texto);
assert.strictEqual(fmtDataHora(a.data_hora_foto), "29/12/2019 às 17:56:20,626");
assert.strictEqual(fmtDataHora(b.data_hora_foto), "29/12/2019 às 17:56:19,885");
assert.strictEqual(fmtDataHora("2019-12-29"), "29/12/2019");
assert.strictEqual(compararInstantes(a, a), null);
assert.strictEqual(compararInstantes({}, b), null);
assert.ok(diferencaTexto(90000).includes("minuto"));
// mais nova com qualidade melhor: sugerida é a nova (A), com motivo
const antiga = {largura: 800, altura: 600, bytes: 100000, nitidez: 120};
const nova = {largura: 1600, altura: 1200, bytes: 400000, nitidez: 900};
let q = compararQualidade(nova, antiga);
assert.strictEqual(q.melhor, "A", JSON.stringify(q));
assert.strictEqual(q.sugerida, "A");
assert.ok(q.texto.includes("maior resolução"), q.texto);
assert.ok(q.texto.includes("arquivo mais pesado"), q.texto);
assert.ok(q.texto.includes("mais nítida"), q.texto);
assert.ok(q.texto.includes("sugerida pra ficar"), q.texto);
// critérios divididos: quem ganha 2 de 3 é a sugerida
q = compararQualidade(
  {largura: 1600, altura: 1200, bytes: 100000, nitidez: 100},
  {largura: 800, altura: 600, bytes: 400000, nitidez: 900});
assert.strictEqual(q.sugerida, "B", JSON.stringify(q));
// empate prático não sugere ninguém
assert.strictEqual(compararQualidade(antiga, {...antiga}), null);
// sem nitidez ainda: resolução+peso decidem
q = compararQualidade({largura: 1600, altura: 1200, bytes: 400000}, antiga);
assert.strictEqual(q.sugerida, "A");
console.log("JS OK");
"""
    saida = subprocess.run([node, "-e", script], capture_output=True,
                           text=True, timeout=60)
    assert saida.returncode == 0, saida.stderr + saida.stdout

# foto inteira sem corte: retrato no card paisagem não corta
assert ".foto img{width:100%;height:100%;object-fit:contain" in html
assert ".candidata .img img{width:100%;height:100%;object-fit:contain" in html

# --- backend: hora do nome, EXIF com subsec, fonte rotulada ---
tmp = pathlib.Path(tempfile.mkdtemp())
os.environ["FOTOTECA_INSTALADO"] = "1"
os.environ["LOCALAPPDATA"] = str(tmp)
sys.path.insert(0, str(RAIZ))
import app  # noqa: E402

assert app.data_hora_do_nome(
    "IMG_20191229_175620626.jpg") == "2019-12-29T17:56:20.626"
assert app.data_hora_do_nome(
    "IMG_20191229_175619885.jpg") == "2019-12-29T17:56:19.885"
assert app.data_hora_do_nome("foto.jpg") is None
assert app.data_hora_do_nome("IMG_20191340_175620.jpg") is None

# varredura antiga (só o dia) completa pelo nome, sem reler a foto
antigo = {"nome": "IMG_20191229_175619885.jpg",
          "caminho": "/nao/existe/IMG_20191229_175619885.jpg",
          "data_foto": "2019-12-29"}
app.completar_data_hora(antigo)
assert antigo["data_hora_foto"] == "2019-12-29T17:56:19.885"
assert antigo["fonte_data_hora"] == "nome do arquivo"

# sem EXIF nem nome: hora do arquivo, rotulada como arquivo
foto = tmp / "foto.jpg"
from PIL import Image  # noqa: E402
Image.new("RGB", (40, 30), (200, 120, 60)).save(foto)
it = app.item(foto, tmp)
assert it["fonte_data_hora"] == "arquivo", it
assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}",
                    it["data_hora_foto"]), it

# EXIF DateTimeOriginal + SubSec vence o nome do arquivo
foto_exif = tmp / "IMG_20200101_000000000.jpg"
im = Image.new("RGB", (40, 30), (60, 120, 200))
exif = im.getexif()
exif[36867] = "2019:12:29 17:56:19"   # DateTimeOriginal
exif[37521] = "885"                    # SubSecTimeOriginal
im.save(foto_exif, exif=exif.tobytes())
it = app.item(foto_exif, tmp)
assert it["data_hora_foto"] == "2019-12-29T17:56:19.885", it
assert it["fonte_data_hora"] == "EXIF", it
assert it["data_foto"] == "2019-12-29", it

# resultado restaurado enriquece os grupos antigos
app.DADOS.mkdir(parents=True, exist_ok=True)
(app.DADOS / "varredura.json").write_text(json.dumps({
    "parecidas": [{"tipo": "parecida", "libera_bytes": 1, "itens": [
        {"nome": "IMG_20191229_175620626.jpg", "caminho": "/x/a.jpg",
         "data_foto": "2019-12-29"},
        {"nome": "IMG_20191229_175619885.jpg", "caminho": "/x/b.jpg",
         "data_foto": "2019-12-29"}]}],
    "exatas": []}), encoding="utf-8")
resultado = app.carregar_resultado_varredura()
itens = resultado["parecidas"][0]["itens"]
assert itens[0]["data_hora_foto"] == "2019-12-29T17:56:20.626"
assert itens[1]["data_hora_foto"] == "2019-12-29T17:56:19.885"
assert itens[1]["data_hora_foto"] < itens[0]["data_hora_foto"]  # B antiga

# nitidez medida: foto com bordas > foto borrada; fora do índice não mede
from PIL import ImageDraw, ImageFilter  # noqa: E402
nitida = tmp / "nitida.jpg"
im = Image.new("RGB", (400, 300), (255, 255, 255))
d = ImageDraw.Draw(im)
for x in range(0, 400, 20):
    d.rectangle([x, 0, x + 10, 300], fill=(0, 0, 0))
im.save(nitida, quality=95)
borrada = tmp / "borrada.jpg"
im.filter(ImageFilter.GaussianBlur(6)).save(borrada, quality=95)
assert app.medir_nitidez(str(nitida)) > app.medir_nitidez(str(borrada)) * 2
assert app.qualidade_foto("/fora/do/indice.jpg").get("erro")

print("CLIQUE DUPLO + CABEÇALHO + HORA: TODOS OS TESTES PASSARAM")
