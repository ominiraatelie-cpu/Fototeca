"""Regressão 17/12/2026: grupo do bebê misturado (print real da Su).

O anel caía no rosto certo, mas o grupo tinha bebê (maioria), senhora,
mulher adulta e até um umbigo detectado como rosto. "Não é ela" tira o
rosto do grupo para revisão (removidas parecidas agrupam entre si) e
nunca volta em reagrupamento/varredura; "não é rosto" some de tudo.
Decisão guardada por caminho+caixa, sobrevive a fechar/abrir.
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
html = (RAIZ / "static" / "index.html").read_text(encoding="utf-8")
for trecho in ("Não é ela", "Não é rosto", "Pra revisar", "grade-revisao",
               "remover-rosto", "desfazer-remocao"):
    assert trecho in html, trecho

rng = np.random.default_rng(11)
DIM = 128
media = rng.normal(size=DIM); media /= np.linalg.norm(media)
centros = {}
for nome in ("bebe", "senhora", "umbigo"):
    c = rng.normal(size=DIM); centros[nome] = c / np.linalg.norm(c)

def emb(nome):
    v = 0.55 * media + centros[nome] + 0.8 * rng.normal(size=DIM) / np.sqrt(DIM)
    return [round(float(x), 5) for x in v / np.linalg.norm(v)]

def fid(caminho, i=0):
    return f"{hashlib.sha1(caminho.encode()).hexdigest()[:12]}:{i}"

arquivos, verdade = {}, {}
for nome, qtd in (("bebe", 30), ("senhora", 3), ("umbigo", 1)):
    for k in range(qtd):
        caminho = f"/fotos/{nome}{k}.jpg"
        arquivos[caminho] = {"bytes": 1, "modificado": "2026-01-01",
                             "largura": 800, "altura": 600, "faces": [
                                 {"caixa": [100, 80, 200, 200], "nota": 0.95,
                                  "emb": emb(nome)}]}
        verdade[caminho] = nome

tmp = pathlib.Path(tempfile.mkdtemp())
dados = tmp / "dados"; dados.mkdir()
# grupo misturado, como no print: todo mundo numa pessoa só
grupo = {"id": "misturado", "nome": "", "nascimento": "", "tipo": "pessoa",
         "faces": [fid(c) for c in arquivos],
         "centroide": arquivos["/fotos/bebe0.jpg"]["faces"][0]["emb"]}
(dados / "rostos.json").write_text(json.dumps(
    {"arquivos": arquivos, "pessoas": [grupo], "versao_agrupamento": 2}),
    encoding="utf-8")

motor = MotorRostos(RAIZ / "modelos", dados)
# tira as 3 senhoras com "Não é ela" e o umbigo com "não é rosto"
for k in range(3):
    r = motor.remover_rosto("misturado", fid(f"/fotos/senhora{k}.jpg"), "nao_e_ela")
    assert r["ok"], r
r = motor.remover_rosto("misturado", fid("/fotos/umbigo0.jpg"), "nao_e_rosto")
assert r["ok"], r

pessoas = motor.pessoas()
assert len(pessoas) == 1 and pessoas[0]["fotos"] == 30, pessoas
revisao = motor.pessoas("revisao")
assert len(revisao) == 1 and revisao[0]["fotos"] == 3, revisao  # agruparam entre si
assert motor.status()["nao_e_rosto"] == 1
assert all("umbigo" not in c for c in motor.fotos_da_pessoa("misturado"))

# reagrupar não traz nada de volta
motor.reagrupar()
pessoas = motor.pessoas()
assert sum(p["fotos"] for p in pessoas) == 30, pessoas
assert all(verdade[c] == "bebe"
           for p in pessoas for c in motor.fotos_da_pessoa(p["id"]))
revisao = motor.pessoas("revisao")
assert len(revisao) == 1 and revisao[0]["fotos"] == 3, revisao

# varredura nova redetectando os mesmos rostos: trava continua valendo
face_senhora = {"id": fid("/fotos/senhora0.jpg"),
                "caminho": "/fotos/senhora0.jpg",
                "caixa": [104, 83, 196, 198],  # caixa levemente deslocada
                "nota": 0.95, "emb": arquivos["/fotos/senhora0.jpg"]["faces"][0]["emb"]}
destino = motor._atribuir(face_senhora)
assert destino is not None and destino.get("tipo") == "revisao", destino
face_umbigo = {"id": fid("/fotos/umbigo0.jpg"), "caminho": "/fotos/umbigo0.jpg",
               "caixa": [100, 80, 200, 200], "nota": 0.9,
               "emb": arquivos["/fotos/umbigo0.jpg"]["faces"][0]["emb"]}
assert motor._atribuir(face_umbigo) is None

# decisão sobrevive a fechar/abrir
motor2 = MotorRostos(RAIZ / "modelos", dados)
assert len(motor2.dados["decisoes_rosto"]) == 4
motor2.reagrupar()
assert sum(p["fotos"] for p in motor2.pessoas()) == 30
assert len(motor2.pessoas("revisao")) == 1

# juntar revisão com pessoa é decisão explícita: trava cai
bebe_id = motor2.pessoas()[0]["id"]
fotos_bebe = motor2.pessoas()[0]["fotos"]
revisao_id = motor2.pessoas("revisao")[0]["id"]
rj = motor2.juntar([bebe_id, revisao_id])
assert rj["ok"] and rj["fotos"] == fotos_bebe + 3, rj
assert motor2.pessoas("revisao") == []
assert len([d for d in motor2.dados["decisoes_rosto"]
            if d["acao"] == "nao_e_ela"]) == 0

# desfazer o "não é rosto" traz o rosto de volta ao agrupamento
rd = motor2.desfazer_remocao(fid("/fotos/umbigo0.jpg"))
assert rd["ok"], rd
assert motor2.status()["nao_e_rosto"] == 0
assert any("umbigo" in c for p in motor2.pessoas() + motor2.pessoas("revisao")
           for c in motor2.fotos_da_pessoa(p["id"]))

print("REMOVER ROSTO: TODOS OS TESTES PASSARAM")
