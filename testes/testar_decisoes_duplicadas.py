"""Decisão guardada não volta + grupo gigante não encadeia.

Pedido da Su (18/12/2026): "quando clicar em fica as duas nao
aparece mais em duplicadas". Ela tinha clicado 3 vezes no mesmo
grupo de 20.361 parecidas e ele voltava sempre, porque a decisão
só ia para um arquivo que ninguém lia de volta.
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent


def foto(caminho, cor_fundo, cor_desenho, tamanho=(320, 240), forma="retangulo"):
    im = Image.new("RGB", (320, 240), cor_fundo)
    d = ImageDraw.Draw(im)
    if forma == "retangulo":
        d.rectangle([90, 40, 230, 200], fill=cor_desenho)
        d.ellipse([130, 80, 190, 140], fill=(255, 255, 255))
    elif forma == "listras":
        for x in range(0, 320, 40):
            d.rectangle([x, 0, x + 20, 240], fill=cor_desenho)
    else:  # diagonal
        d.polygon([(0, 240), (320, 0), (320, 240)], fill=cor_desenho)
    if tamanho != (320, 240):
        im = im.resize(tamanho)
    im.save(caminho)


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    fotos = tmp / "fotos"
    fotos.mkdir()
    # Par parecido de verdade: mesma foto, outro tamanho (WhatsApp)
    foto(fotos / "praia.jpg", (135, 200, 235), (240, 200, 90))
    foto(fotos / "praia-menor.jpg", (135, 200, 235), (240, 200, 90),
         tamanho=(160, 120))
    # Fundo igual, desenho diferente (mockup rosa x amarelo)
    foto(fotos / "mockup-rosa.png", (240, 225, 240), (245, 160, 190), forma="diagonal")
    foto(fotos / "mockup-amarelo.png", (240, 225, 240), (245, 220, 120))
    # Outro par parecido
    foto(fotos / "bolo.jpg", (60, 40, 90), (255, 120, 160), forma="listras")
    foto(fotos / "bolo-menor.jpg", (60, 40, 90), (255, 120, 160),
         tamanho=(160, 120), forma="listras")

    dados_real = app.DADOS
    app.DADOS = tmp / "dados"
    app.DADOS.mkdir()
    try:
        # Migração: decisões antigas do jsonl, com clique repetido
        antiga = {"quando": "2026-12-18T10:31:00", "escolha": "duas",
                  "caminhos": [str(fotos / "mockup-rosa.png"),
                               str(fotos / "mockup-amarelo.png")]}
        with open(app.DADOS / "decisoes.jsonl", "w", encoding="utf-8") as f:
            for _ in range(3):  # ela clicou 3 vezes no mesmo par
                f.write(json.dumps(antiga) + "\n")
        decisoes = app.carregar_decisoes()
        assert len(decisoes) == 1, decisoes

        resultado = app.varrer(str(fotos))
        nomes = [{it["nome"] for it in g["itens"]}
                 for g in resultado["parecidas"]]
        assert {"praia.jpg", "praia-menor.jpg"} in nomes, nomes
        assert {"bolo.jpg", "bolo-menor.jpg"} in nomes, nomes
        assert not any({"mockup-rosa.png", "mockup-amarelo.png"} <= n
                       for n in nomes), nomes
        assert resultado["agrupamento"] == 2
        assert not resultado["reagrupar_necessario"]

        # "Ficam as duas" no par da praia: não volta nem reabrindo
        praia = [str(fotos / "praia.jpg"), str(fotos / "praia-menor.jpg")]
        app.registrar_decisao({"escolha": "duas", "a": praia[0], "b": praia[1],
                               "grupo": praia})
        app.VARREDURA["resultado"] = None  # simula fechar e abrir
        restaurado = app.filtrar_resultado_decidido(
            app.carregar_resultado_varredura())
        nomes = [{it["nome"] for it in g["itens"]}
                 for g in restaurado["parecidas"]]
        assert {"praia.jpg", "praia-menor.jpg"} not in nomes, nomes
        assert {"bolo.jpg", "bolo-menor.jpg"} in nomes, nomes
        # Contador do resumo: só o que falta decidir
        assert app.resumo()["grupos_parecidos"] == len(nomes)

        # Varrendo de novo, o par decidido continua fora
        resultado2 = app.varrer(str(fotos))
        nomes2 = [{it["nome"] for it in g["itens"]}
                  for g in resultado2["parecidas"]]
        assert {"praia.jpg", "praia-menor.jpg"} not in nomes2, nomes2

        # Desfazer devolve o par à fila
        app.desfazer_decisao({"a": praia[0], "b": praia[1]})
        restaurado = app.filtrar_resultado_decidido(
            app.carregar_resultado_varredura())
        nomes = [{it["nome"] for it in g["itens"]}
                 for g in restaurado["parecidas"]]
        assert {"praia.jpg", "praia-menor.jpg"} in nomes, nomes
        app.registrar_decisao({"escolha": "duas", "a": praia[0],
                               "b": praia[1], "grupo": praia})

        # Fica a A no bolo: perdedora pendente, depois aplicada some
        bolo = [str(fotos / "bolo.jpg"), str(fotos / "bolo-menor.jpg")]
        app.registrar_decisao({"escolha": "a", "a": bolo[0], "b": bolo[1]})
        restaurado = app.filtrar_resultado_decidido(
            app.carregar_resultado_varredura())
        assert restaurado["decisoes_pendentes"] == [bolo[1]], restaurado
        app.salvar_config({"pasta_duplicadas": str(tmp / "duplicadas")})
        r = app.aplicar_decisoes([bolo[1]])
        assert len(r["movidos"]) == 1, r
        restaurado = app.filtrar_resultado_decidido(
            app.carregar_resultado_varredura())
        nomes = [{it["nome"] for it in g["itens"]}
                 for g in restaurado["parecidas"]]
        assert not any("bolo" in n for grupo in nomes for n in grupo), nomes
        assert restaurado["decisoes_pendentes"] == []

        # Restaurar da quarentena = "ficam as duas", não volta à fila
        app.restaurar_tudo()
        assert Path(bolo[1]).is_file()
        restaurado = app.filtrar_resultado_decidido(
            app.carregar_resultado_varredura())
        nomes = [{it["nome"] for it in g["itens"]}
                 for g in restaurado["parecidas"]]
        assert {"bolo.jpg", "bolo-menor.jpg"} not in nomes, nomes

        # Reagrupar resultado antigo encadeado, sem varrer tudo:
        # grupo gigante falso com tudo dentro vira grupos de verdade
        bruto = app.carregar_resultado_varredura()
        todos = [it for g in bruto["parecidas"] for it in g["itens"]]
        # devolve os mockups ao grupo falso (não estavam em grupo)
        for nome in ("mockup-rosa.png", "mockup-amarelo.png"):
            todos.append({"caminho": str(fotos / nome), "nome": nome,
                          "relativo": nome, "pasta": str(fotos),
                          "bytes": (fotos / nome).stat().st_size,
                          "tipo": "foto", "largura": 320, "altura": 240})
        antigo = {**bruto, "agrupamento": 1,
                  "parecidas": [{"tipo": "parecida", "itens": todos,
                                 "libera_bytes": 0}]}
        app.salvar_resultado_varredura(antigo)
        filtrado = app.filtrar_resultado_decidido(
            app.carregar_resultado_varredura())
        assert filtrado["reagrupar_necessario"]
        reagrupado = app.reagrupar_parecidas_guardadas()
        assert not reagrupado["reagrupar_necessario"]
        maior = max((len(g["itens"]) for g in reagrupado["parecidas"]),
                    default=0)
        assert maior <= 2, reagrupado["parecidas"]
        # Decisões guardadas continuam valendo depois de reagrupar
        nomes = [{it["nome"] for it in g["itens"]}
                 for g in reagrupado["parecidas"]]
        assert {"praia.jpg", "praia-menor.jpg"} not in nomes, nomes
        assert {"bolo.jpg", "bolo-menor.jpg"} not in nomes, nomes
    finally:
        app.DADOS = dados_real
        app.VARREDURA["resultado"] = None

# Tela: contador só do que falta, decisão guardada, reagrupar
html = (RAIZ / "static" / "index.html").read_text(encoding="utf-8")
assert "Faltam ${restam} grupo(s)" in html
assert "paresDecididos" in html and "/api/decisao/desfazer" in html
assert "reagruparDuplicadas" in html and "reagrupar_necessario" in html
assert "não aparece mais nas Duplicadas" in html

print("DECISÕES DUPLICADAS: TODOS OS TESTES PASSARAM")
