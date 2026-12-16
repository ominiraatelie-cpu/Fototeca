#!/usr/bin/env python3
"""Teste do motor: gera fotos de mentira e confere exatas, parecidas e idade."""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PIL import Image, ImageDraw
import app

PASTA = Path(__file__).parent / "amostras"
if PASTA.exists():
    shutil.rmtree(PASTA)
(PASTA / "familia").mkdir(parents=True)
(PASTA / "whatsapp").mkdir()
(PASTA / "OMINIRA").mkdir()

# Foto "original": degradê com círculo
im = Image.new("RGB", (800, 600))
d = ImageDraw.Draw(im)
for y in range(600):
    d.line([(0, y), (800, y)], fill=(y // 3, 80, 200 - y // 4))
d.ellipse([300, 180, 500, 380], fill=(255, 220, 120))
im.save(PASTA / "familia" / "foto1.jpg", quality=92)
# Cópia exata
shutil.copy(PASTA / "familia" / "foto1.jpg", PASTA / "familia" / "foto1-copia.jpg")
# Versão WhatsApp: menor e mais comprimida (parecida, não exata)
im.resize((320, 240)).save(PASTA / "whatsapp" / "foto1-wpp.jpg", quality=55)
# Foto diferente
outra = Image.new("RGB", (800, 600), (20, 140, 60))
ImageDraw.Draw(outra).rectangle([80, 80, 720, 520], fill=(240, 240, 240))
outra.save(PASTA / "familia" / "outra.jpg", quality=92)
# Dentro da OMINIRA: nunca pode entrar
shutil.copy(PASTA / "familia" / "foto1.jpg", PASTA / "OMINIRA" / "nao-varrer.jpg")

r = app.varrer(str(PASTA))
print("arquivos varridos:", r["total_arquivos"], "| pastas puladas:", r["pastas_puladas"])
print("grupos exatos:", len(r["exatas"]), "| libera:", r["libera_exatas_bytes"], "bytes")
print("grupos parecidos:", len(r["parecidas"]))
for g in r["parecidas"]:
    print("  parecidas:", [i["relativo"] for i in g["itens"]])

assert r["total_arquivos"] == 4, "OMINIRA tinha que ficar fora"
assert len(r["exatas"]) == 1 and len(r["exatas"][0]["itens"]) == 2
assert any(len(g["itens"]) >= 2 for g in r["parecidas"]), "versão WhatsApp tinha que agrupar"

idade = app.intervalo_idade("2020-01-15", 5)
print("5 meses de quem nasceu em 15/01/2020:", idade)
assert idade == {"inicio": "2020-06-15", "fim_exclusivo": "2020-07-15", "meses": 5}
# Virada de mês curto
assert app.intervalo_idade("2020-01-31", 1)["inicio"] == "2020-02-29"

print("TODOS OS TESTES PASSARAM")
