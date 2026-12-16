"""Testes do motor de rostos com retratos sintéticos (pessoas fictícias geradas)."""
import pathlib, shutil, sys, tempfile, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from PIL import Image
from rostos import MotorRostos

RAIZ = pathlib.Path(__file__).resolve().parent.parent
AMOSTRAS = RAIZ / "testes" / "amostras-rosto"
tmp = pathlib.Path(tempfile.mkdtemp())
fotos = tmp / "fotos"; fotos.mkdir()
def abrir_amostra(nome):
    # No repositório as amostras vão como texto .b64 (push só UTF-8);
    # localmente o .jpg existe e é usado direto.
    jpg = AMOSTRAS / nome
    if jpg.is_file():
        return Image.open(jpg).convert("RGB")
    import base64, io
    dados = base64.b64decode((AMOSTRAS / (nome + ".b64")).read_text())
    return Image.open(io.BytesIO(dados)).convert("RGB")
a = abrir_amostra("pessoa-a.jpg")
b = abrir_amostra("pessoa-b.jpg")
def salvar(img, nome, data=None):
    caminho = fotos / nome
    if data:
        ex = Image.Exif(); ex[36867] = data
        img.save(caminho, quality=90, exif=ex)
    else:
        img.save(caminho, quality=90)
    return caminho
salvar(a, "a-1.jpg", "2020:06:20 10:00:00")
salvar(a.transpose(Image.FLIP_LEFT_RIGHT), "a-2.jpg", "2024:03:01 10:00:00")
salvar(a.resize((256, 256)), "a-wpp.jpg")          # sem data certa
salvar(b, "b-1.jpg", "2023:05:01 10:00:00")
salvar(Image.linear_gradient("L").convert("RGB").resize((640, 480)), "praia.jpg")

motor = MotorRostos(RAIZ / "modelos", tmp / "dados")
assert motor.disponivel(), "modelos/OpenCV indisponíveis"
itens = [{"caminho": str(p), "bytes": p.stat().st_size, "modificado": "2026-01-01"}
         for p in sorted(fotos.iterdir())]
r = motor.iniciar(itens); assert r["pendentes"] == 5, r
while motor.estado["rodando"]:
    time.sleep(0.1)
st = motor.status()
assert st["total_rostos"] == 4 and st["pessoas"] == 2, st
pessoas = motor.pessoas()
assert pessoas[0]["fotos"] == 3 and pessoas[1]["fotos"] == 1, pessoas
# incremental: nada pendente na segunda vez
r = motor.iniciar(itens); assert r["pendentes"] == 0, r
# nomear + nascimento
pid = pessoas[0]["id"]
assert motor.nomear(pid, "Pessoa A", "2020-01-15")["ok"]
# juntar fases (força dois grupos e junta)
outra = pessoas[1]["id"]
assert motor.juntar([pid, outra])["ok"]
assert len(motor.pessoas()) == 1 and motor.pessoas()[0]["fotos"] == 4
assert motor.pessoas()[0]["nome"] == "Pessoa A"
# pet / não é pessoa
assert motor.definir_tipo(pid, "pet")["ok"]
assert len(motor.pessoas()) == 0 and len(motor.pessoas("pet")) == 1
assert motor.definir_tipo(pid, "pessoa")["ok"]
# achar por foto: referência transformada acha as fotos da A
ref = tmp / "ref.jpg"; a.resize((300, 300)).save(ref, quality=70)
faces = motor.detectar(motor._imagem(ref)); assert faces
achado = motor.achar_por_embedding(faces[0]["emb"])
nomes = {pathlib.Path(f["caminho"]).name for f in achado["fotos"]}
assert {"a-1.jpg", "a-2.jpg", "a-wpp.jpg"} <= nomes, nomes
print("ROSTOS: TODOS OS TESTES PASSARAM")
