#!/usr/bin/env python3
"""v1.0.14: hash rápido (reduz antes de converter) + cache que retoma.

- Foto grande e cópia reduzida/comprimida continuam parecidas de
  verdade pelo critério combinado (a8/a16/d16).
- Foto diferente não entra.
- Reagrupar grava hashes-parecidas.jsonl na hora; rodar de novo não
  relê foto nenhuma (cache por caminho+bytes+data).
- Leitura do reagrupamento é ordenada por caminho (localidade no HD).
"""
import json
import os
import random
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("FOTOTECA_INSTALADO", "0")
import app  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402


def foto_grande(caminho, semente, tamanho=(3000, 2000)):
    random.seed(semente)
    im = Image.new("RGB", tamanho, (210, 190, 200))
    dr = ImageDraw.Draw(im)
    for _ in range(800):
        x, y = random.randrange(tamanho[0]), random.randrange(tamanho[1])
        r = random.randrange(30, 400)
        dr.ellipse([x, y, x + r, y + r],
                   fill=tuple(random.randrange(255) for _ in range(3)))
    im.save(caminho)
    return caminho


def main():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        original = foto_grande(tmp / "original.png", 7)
        copia = tmp / "copia.jpg"
        with Image.open(original) as im:
            im.resize((800, 533)).save(copia, quality=70)
        outra = foto_grande(tmp / "outra.png", 99)

        h1, h2, h3 = (app.hash_parecida(original), app.hash_parecida(copia),
                      app.hash_parecida(outra))
        assert h1 and h2 and h3
        assert app.parecidas_de_verdade(h1, h2), \
            f"cópia reduzida tem que ser parecida: {h1} x {h2}"
        assert not app.parecidas_de_verdade(h1, h3), "foto diferente entrou"
        print("parecida de verdade: cópia sim, diferente não")

        # velocidade: PNG grande não pode levar segundos por foto
        inicio = time.time()
        for _ in range(3):
            app.hash_parecida(original)
        por_foto = (time.time() - inicio) / 3
        print(f"hash PNG 3000x2000: {por_foto:.2f}s/foto")
        assert por_foto < 1.5, por_foto

        # reagrupar: grava cache na hora e retoma sem reler
        dados_tmp = tmp / "dados"
        dados_tmp.mkdir()
        app.DADOS = dados_tmp
        itens = []
        for caminho in (original, copia, outra):
            st = caminho.stat()
            itens.append({"caminho": str(caminho), "nome": caminho.name,
                          "bytes": st.st_size,
                          "data_hora_arquivo": "2026-01-01T00:00:00.000"})
        resultado = {"parecidas": [{"tipo": "parecida", "itens": itens,
                                    "libera_bytes": 0}],
                     "exatas": [], "agrupamento": 1}
        app.salvar_resultado_varredura(resultado)
        ordem = []
        hash_real = app.hash_parecida
        app.hash_parecida = lambda c: (ordem.append(str(c)), hash_real(c))[1]
        try:
            saida = app.reagrupar_parecidas_guardadas()
        finally:
            app.hash_parecida = hash_real
        assert ordem == sorted(ordem, key=str.lower), ordem
        cache = dados_tmp / "hashes-parecidas.jsonl"
        linhas = [json.loads(l) for l in cache.read_text().splitlines()]
        assert len(linhas) == 3 and all(
            l["hash_v"] == app.HASH_VERSAO for l in linhas), linhas
        assert len(saida["parecidas"]) == 1, saida["parecidas"]
        print("reagrupou: 1 grupo (original+copia), cache gravado")

        # segunda vez: nenhuma foto relida
        app.hash_parecida = lambda c: (_ for _ in ()).throw(
            AssertionError(f"releu {c}"))
        try:
            # volta o agrupamento antigo pra forçar reagrupar de novo
            atual = app.carregar_resultado_varredura()
            atual["parecidas"] = resultado["parecidas"]
            app.salvar_resultado_varredura(atual)
            saida2 = app.reagrupar_parecidas_guardadas()
        finally:
            app.hash_parecida = hash_real
        assert len(saida2["parecidas"]) == 1
        print("retomada: zero foto relida, tudo do cache")
    print("OK velocidade/cache do hash")


if __name__ == "__main__":
    main()
