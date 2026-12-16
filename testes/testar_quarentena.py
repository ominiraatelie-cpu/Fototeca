import sys, tempfile, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import app
tmp = pathlib.Path(tempfile.mkdtemp())
app.DADOS = tmp / "dados"; app.DADOS.mkdir()
fotos = tmp / "fotos"; fotos.mkdir()
dup = tmp / "FOTOTECA - DUPLICADAS"
a = fotos / "foto.jpg"; a.write_bytes(b"A" * 100)
b = fotos / "sub" / "foto.jpg"; b.parent.mkdir(); b.write_bytes(b"B" * 50)
c = fotos / "fica.jpg"; c.write_bytes(b"C" * 10)
app.salvar_config({"pasta_duplicadas": str(dup)})
r = app.aplicar_decisoes([str(a), str(b)])
assert len(r["movidos"]) == 2 and not r["erros"], r
assert not a.exists() and not b.exists() and c.exists()
assert (dup / "foto.jpg").exists() and (dup / "foto (1).jpg").exists(), "colisão de nome"
manual = dup / "meu-arquivo.txt"; manual.write_text("não toca")
st = app.quarentena_status(); assert st["quantidade"] == 2 and st["bytes"] == 150, st
r = app.restaurar_tudo(); assert len(r["restaurados"]) == 2, r
assert a.exists() and b.exists(), "restaurar devolve ao lugar exato"
r = app.aplicar_decisoes([str(a), str(b)]); assert len(r["movidos"]) == 2
r = app.apagar_tudo(); assert len(r["apagados"]) == 2 and r["bytes_liberados"] == 150, r
assert manual.exists(), "arquivo manual intocado"
assert c.exists()
# OMINIRA nunca
om = tmp / "OMINIRA" / "x.jpg"; om.parent.mkdir(); om.write_bytes(b"X")
r = app.aplicar_decisoes([str(om)]); assert r["erros"] and om.exists()
print("QUARENTENA: TODOS OS TESTES PASSARAM")
