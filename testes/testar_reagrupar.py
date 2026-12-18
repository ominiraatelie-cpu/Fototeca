"""Regressão 17/12/2026: juntar fases que não juntava + agrupamento explodido.

- Frontend: o clique no 2º rostinho reusava o handler do 1º (closure com o
  id errado) e desmarcava a seleção — nada acontecia.
- Agrupamento: face x centroide cru gerou 4.154 grupos na biblioteca real.
  O reagrupar v2 (centrado + cannot-link + fusão) tem que recuperar as
  pessoas sintéticas, sem juntar dois rostos da mesma foto, preservando
  nome/pet e com backup do índice.
"""
import hashlib
import json
import pathlib
import sys
import tempfile

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from rostos import MotorRostos

RAIZ = pathlib.Path(__file__).resolve().parent.parent

# ---- regressão do frontend (o bug do clique) ----
html = (RAIZ / "static" / "index.html").read_text(encoding="utf-8")
assert "e2.onclick=el.onclick" not in html, "handler reusado voltou!"
# clique passa pela espera do clique duplo, que chama clicarPessoa
assert "clicarPessoaComEspera(el.dataset.pessoa)" in html
assert "clicarPessoa(id)" in html
assert "Juntado! Agora é uma pessoa só" in html
assert "pessoas-todos" in html  # grupinhos atrás do mostrar todos

# ---- biblioteca sintética: 60 pessoas, média global forte (cara média) ----
rng = np.random.default_rng(7)
N_PESSOAS, FACES_POR_PESSOA, DIM = 60, 120, 128
media_global = rng.normal(size=DIM); media_global /= np.linalg.norm(media_global)
centros = rng.normal(size=(N_PESSOAS, DIM))
centros /= np.linalg.norm(centros, axis=1, keepdims=True)

tmp = pathlib.Path(tempfile.mkdtemp())
dados = tmp / "dados"; dados.mkdir()
arquivos, verdade = {}, {}
foto = 0
for pessoa in range(N_PESSOAS):
    for _ in range(FACES_POR_PESSOA):
        emb = 0.55 * media_global + centros[pessoa] + 0.8 * rng.normal(size=DIM) / np.sqrt(DIM)
        emb /= np.linalg.norm(emb)
        caminho = f"/fotos/f{foto}.jpg"; foto += 1
        arquivos[caminho] = {"bytes": 1, "modificado": "2026-01-01", "faces": [
            {"caixa": [0, 0, 120, 120], "nota": 0.95,
             "emb": [round(float(x), 5) for x in emb]}]}
        verdade[caminho] = pessoa
# fotos de grupo: duas pessoas diferentes na mesma foto (cannot-link)
for k in range(300):
    a, b = rng.choice(N_PESSOAS, size=2, replace=False)
    faces = []
    for pessoa in (a, b):
        emb = 0.55 * media_global + centros[pessoa] + 0.8 * rng.normal(size=DIM) / np.sqrt(DIM)
        emb /= np.linalg.norm(emb)
        faces.append({"caixa": [0, 0, 120, 120], "nota": 0.95,
                      "emb": [round(float(x), 5) for x in emb]})
    caminho = f"/fotos/grupo{k}.jpg"
    arquivos[caminho] = {"bytes": 1, "modificado": "2026-01-01", "faces": faces}
    verdade[caminho] = (int(a), int(b))

def fid(caminho, i=0):
    return f"{hashlib.sha1(caminho.encode()).hexdigest()[:12]}:{i}"

# índice "antigo": cada pessoa fragmentada em vários grupos, um nomeado, um pet
pessoas_antigas = []
todos = [(c, 0) for c in arquivos if isinstance(verdade[c], int)]
for n in range(0, len(todos), 7):  # fragmentos de 7 faces misturando ordem
    frag = todos[n:n + 7]
    pessoas_antigas.append({"id": f"velho{n}", "nome": "", "nascimento": "",
                            "tipo": "pessoa", "faces": [fid(c, i) for c, i in frag],
                            "centroide": arquivos[frag[0][0]]["faces"][0]["emb"]})
# nomeia o fragmento que contém a primeira foto da pessoa 0; pet idem pessoa 1
c0 = next(c for c, v in verdade.items() if v == 0)
c1 = next(c for c, v in verdade.items() if v == 1)
for p in pessoas_antigas:
    if fid(c0) in p["faces"]:
        p["nome"], p["nascimento"] = "Pessoa Zero", "2020-01-15"
    if fid(c1) in p["faces"]:
        p["tipo"] = "pet"
(dados / "rostos.json").write_text(json.dumps(
    {"arquivos": arquivos, "pessoas": pessoas_antigas}), encoding="utf-8")

motor = MotorRostos(RAIZ / "modelos", dados)
assert motor.precisa_reagrupar()
r = motor.reagrupar()
assert r["ok"], r
grupos = motor.dados["pessoas"]
print(f"reagrupar: {len(pessoas_antigas)} fragmentos -> {len(grupos)} grupos "
      f"(verdade: {N_PESSOAS} pessoas)")
assert N_PESSOAS * 0.7 <= len(grupos) <= N_PESSOAS * 2.2, len(grupos)
assert (dados / "rostos-antes-reagrupar-v2.json").is_file(), "backup do índice"
assert not motor.precisa_reagrupar()

# pureza: grupo grande é (quase) uma pessoa só; mesma foto nunca no mesmo grupo
dono = {}
for gi, p in enumerate(grupos):
    for f in p["faces"]:
        dono[f] = gi
for caminho, reg in arquivos.items():
    if len(reg["faces"]) == 2:
        assert dono[fid(caminho, 0)] != dono[fid(caminho, 1)], caminho
from collections import Counter
for p in grupos:
    if len(p["faces"]) >= 30:
        pessoas_do_grupo = Counter(
            verdade[c] for c in arquivos
            if isinstance(verdade[c], int) and dono.get(fid(c)) == dono[p["faces"][0]])
        maior = pessoas_do_grupo.most_common(1)[0][1]
        assert maior / sum(pessoas_do_grupo.values()) >= 0.85, pessoas_do_grupo

# metadados preservados
assert any(p["nome"] == "Pessoa Zero" and p["nascimento"] == "2020-01-15"
           for p in grupos), [p["nome"] for p in grupos]
assert any(p["tipo"] == "pet" for p in grupos)

# juntar fases persiste (fecha e abre de novo)
ordenados = sorted(grupos, key=lambda p: -len(p["faces"]))
a, b = ordenados[0]["id"], ordenados[1]["id"]
antes = len(motor.pessoas()) + len(motor.pessoas("pet"))
rj = motor.juntar([a, b])
assert rj["ok"] and rj["fotos"] > 0, rj
motor2 = MotorRostos(RAIZ / "modelos", dados)
depois = len(motor2.pessoas()) + len(motor2.pessoas("pet"))
assert depois == antes - 1, (antes, depois)
assert any(p["id"] == rj["id"] for p in motor2.pessoas() + motor2.pessoas("pet"))

print("REAGRUPAR+JUNTAR: TODOS OS TESTES PASSARAM")
