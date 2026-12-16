"""Escala das parecidas: dezenas de milhares de hashes sem custo quadrático.

Confere (1) equivalência com o par a par antigo num conjunto menor com
mutações plantadas e (2) tempo aceitável com 65 mil hashes sintéticos.
"""
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app

rng = random.Random(42)


def mutar(h, bits):
    for pos in rng.sample(range(64), bits):
        h ^= 1 << pos
    return h


def grupos_forca_bruta(hashes):
    chaves = list(hashes)
    pai = {k: k for k in chaves}

    def acha(x):
        while pai[x] != x:
            pai[x] = pai[pai[x]]
            x = pai[x]
        return x

    for i in range(len(chaves)):
        for j in range(i + 1, len(chaves)):
            if app.distancia(hashes[chaves[i]], hashes[chaves[j]]) <= 5:
                pai[acha(chaves[i])] = acha(chaves[j])
    grupos = {}
    for k in chaves:
        grupos.setdefault(acha(k), set()).add(k)
    return {frozenset(g) for g in grupos.values() if len(g) >= 2}


# 1) Equivalência: 800 hashes + famílias com 0–5 bits diferentes (dentro)
#    e primos com 6–10 bits (fora, salvo ponte por transitividade).
hashes = {f"f{i}": rng.getrandbits(64) for i in range(800)}
for familia in range(60):
    base = rng.getrandbits(64)
    hashes[f"fam{familia}-a"] = base
    hashes[f"fam{familia}-b"] = mutar(base, rng.randint(0, 5))
    hashes[f"fam{familia}-c"] = mutar(base, rng.randint(6, 10))
esperado = grupos_forca_bruta(hashes)
obtido = {frozenset(g) for g in app.agrupar_parecidas(hashes)}
assert obtido == esperado, (
    f"bandas divergiram do par a par: {len(obtido)} vs {len(esperado)} grupos")
print(f"equivalência ok: {len(obtido)} grupos idênticos ao par a par")

# 2) Escala real: 65 mil hashes + 2 mil pares parecidos plantados.
hashes = {f"f{i}": rng.getrandbits(64) for i in range(65000)}
for i in range(2000):
    hashes[f"par{i}"] = mutar(hashes[f"f{i}"], rng.randint(1, 5))
inicio = time.time()
grupos = app.agrupar_parecidas(hashes)
segundos = time.time() - inicio
achados = sum(1 for g in grupos if any(k.startswith("par") for k in g))
print(f"65 mil hashes agrupados em {segundos:.2f}s; "
      f"{len(grupos)} grupos, {achados}/2000 pares plantados achados")
assert achados == 2000
assert segundos < 30, f"lento demais: {segundos:.1f}s"
print("ESCALA: TODOS OS TESTES PASSARAM")
