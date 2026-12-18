"""Escala e critério das parecidas: dezenas de milhares de hashes
sem custo quadrático e sem encadear milhares num grupo só.

Print da Su (18/12/2026): "Grupo com 20361 parecidas" — o
agrupamento antigo (union-find, só hash médio 8x8) encadeava
A~B, B~C, C~D... até juntar mockups diferentes. Agora é líder +
critério combinado (a8 + a16 + d16), medido numa amostra do
índice dela.
"""
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app

rng = random.Random(42)


def mutar(h, bits, largura=64):
    for pos in rng.sample(range(largura), bits):
        h ^= 1 << pos
    return h


def hash_aleatorio():
    return (rng.getrandbits(64), rng.getrandbits(256), rng.getrandbits(256))


def mutar_hash(h, a8=2, a16=10, d16=16):
    return (mutar(h[0], a8, 64), mutar(h[1], a16, 256),
            mutar(h[2], d16, 256))


# 1) Cadeia não encadeia: cada passo parece com o vizinho, mas as
#    pontas não se parecem — não pode virar um grupo só.
base = hash_aleatorio()
cadeia = {"c0": base}
atual = base
for i in range(1, 40):
    # passo dentro do limiar do vizinho, longe da líder original
    atual = mutar_hash(atual, a8=2, a16=12, d16=18)
    cadeia[f"c{i}"] = atual
grupos = app.agrupar_parecidas(cadeia)
maior = max((len(g) for g in grupos), default=0)
assert maior < 10, f"cadeia encadeou: grupo de {maior}"
print(f"cadeia de 40 sem encadear: maior grupo {maior}")

# 2) Fundo parecido, desenho diferente (mockup rosa x amarelo):
#    a8 igual, a16/d16 longe -> não agrupa.
fundo = hash_aleatorio()
mockups = {
    "rosa": fundo,
    "amarelo": (fundo[0], mutar(fundo[1], 90, 256), mutar(fundo[2], 110, 256)),
    "rosa-menor": mutar_hash(fundo, a8=1, a16=6, d16=10),
}
grupos = {frozenset(g) for g in app.agrupar_parecidas(mockups)}
assert grupos == {frozenset({"rosa", "rosa-menor"})}, grupos
print("mockup de fundo igual e desenho diferente não agrupou")

# 3) Escala real: 65 mil hashes + 2 mil pares parecidos plantados.
hashes = {f"f{i}": hash_aleatorio() for i in range(65000)}
for i in range(2000):
    hashes[f"par{i}"] = mutar_hash(hashes[f"f{i}"],
                                   a8=rng.randint(0, 3),
                                   a16=rng.randint(0, 20),
                                   d16=rng.randint(0, 30))
inicio = time.time()
grupos = app.agrupar_parecidas(hashes)
segundos = time.time() - inicio
achados = sum(1 for g in grupos if any(k.startswith("par") for k in g))
maior = max(len(g) for g in grupos)
print(f"65 mil hashes agrupados em {segundos:.2f}s; "
      f"{len(grupos)} grupos, maior {maior}, "
      f"{achados}/2000 pares plantados achados")
assert achados == 2000
assert maior <= 4, f"grupo gigante em hash aleatório: {maior}"
assert segundos < 30, f"lento demais: {segundos:.1f}s"
print("ESCALA: TODOS OS TESTES PASSARAM")
