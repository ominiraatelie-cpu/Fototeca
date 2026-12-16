"""Ícone aprovado pela Su (duas fotinhas + coração, fundo escuro).

O .ico é binário e sobe para o repo como .b64; este teste garante que ele
decodifica, tem todos os tamanhos que o Windows pede e que o instalador
aponta o atalho para ele explicitamente (era o disquete genérico).
"""
import base64
import io
from pathlib import Path

from PIL import Image

RAIZ = Path(__file__).resolve().parent.parent
b64 = (RAIZ / "pacote" / "fototeca.ico.b64").read_text().strip()
dados = base64.b64decode(b64)
assert dados[:4] == b"\x00\x00\x01\x00", "não é um .ico válido"

icone = Image.open(io.BytesIO(dados))
tamanhos = set(icone.info["sizes"])
esperados = {(16, 16), (24, 24), (32, 32), (48, 48), (64, 64),
             (128, 128), (256, 256)}
assert esperados <= tamanhos, f"faltam tamanhos: {esperados - tamanhos}"

# O coração rosa tem que estar lá (não é o ícone antigo azul de montanha)
icone.size = (256, 256)
rosa = sum(1 for r, g, b, a in icone.convert("RGBA").getdata()
           if a > 200 and r > 220 and g < 130 and 90 < b < 170)
assert rosa > 500, f"coração rosa não encontrado ({rosa} pixels)"

iss = (RAIZ / "pacote" / "Fototeca.iss").read_text(encoding="utf-8")
assert 'IconFilename: "{app}\\fototeca.ico"' in iss, "atalho sem ícone explícito"
assert 'Source: "fototeca.ico"' in iss, "instalador não leva o .ico junto"
assert "SetupIconFile=fototeca.ico" in iss

build = (RAIZ / "pacote" / "build-windows.ps1").read_text(encoding="utf-8")
assert '"--icon", "pacote\\fototeca.ico"' in build, "exe sem ícone"
assert "Sempre reconstruir" in build, "build pode reaproveitar ícone velho"

print("ÍCONE: TODOS OS TESTES PASSARAM")
