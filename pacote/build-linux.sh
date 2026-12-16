#!/bin/bash
# Gera o Fototeca-Instalador-1.0.3.exe a partir do Linux, sem GitHub e sem
# máquina Windows: Python embutido oficial (win-amd64) + rodas Windows das
# dependências + código/modelos, num autoextraível 7-Zip (7zSD.sfx do
# LZMA SDK oficial) que roda instalar.bat.
# Pré-requisitos na pasta build-instalador/: python-embed.zip (3.12.10
# embed-amd64), wheels/*.whl (win_amd64 cp312), sete-zip/7zz, sfx/bin/7zSD.sfx
set -euo pipefail
cd "$(dirname "$0")/../.."          # raiz do projeto tinder-duplicadas
B=build-instalador
rm -rf "$B/payload" "$B/payload.7z"
mkdir -p "$B/payload/programa/python/Lib/site-packages" \
         "$B/payload/programa/static" "$B/payload/programa/modelos" \
         "$B/payload/programa/licencas"
cp programa/app.py programa/rostos.py programa/pacote/iniciar.pyw \
   programa/pacote/desinstalar.bat programa/pacote/fototeca.ico "$B/payload/programa/"
cp programa/static/index.html "$B/payload/programa/static/"
cp programa/modelos/*.onnx "$B/payload/programa/modelos/"
cp programa/licencas/*.txt "$B/payload/programa/licencas/"
cp programa/pacote/instalar.bat "$B/payload/"
python3 - <<'PY'
import zipfile, pathlib
b = pathlib.Path("build-instalador")
zipfile.ZipFile(b/"python-embed.zip").extractall(b/"payload/programa/python")
for whl in sorted((b/"wheels").glob("*.whl")):
    zipfile.ZipFile(whl).extractall(b/"payload/programa/python/Lib/site-packages")
# DLLs do pillow-heif vêm em *.data/platlib: o pip as poria na raiz do
# site-packages, ao lado do _pillow_heif.pyd — fazemos o mesmo na mão.
sp = b/"payload/programa/python/Lib/site-packages"
for data in sp.glob("*.data"):
    for dll in (data/"platlib").glob("*.dll"):
        dll.rename(sp/dll.name)
    import shutil; shutil.rmtree(data)
# .bat precisa de CRLF no Windows
for bat in [b/"payload/instalar.bat", b/"payload/programa/desinstalar.bat"]:
    bat.write_bytes(bat.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
PY
printf 'python312.zip\n.\nLib\\site-packages\n..\n\nimport site\n' \
  > "$B/payload/programa/python/python312._pth"
cat > "$B/sfx-config.txt" <<'EOF'
;!@Install@!UTF-8!
Title="Fototeca 1.0.3"
BeginPrompt="Instalar a Fototeca neste PC?\n\nEla fica na sua pasta de usuário (sem pedir senha de administrador), com atalho na área de trabalho e no menu Iniciar.\nSuas fotos não saem daqui: tudo roda neste PC."
Progress="yes"
ExecuteFile="instalar.bat"
;!@InstallEnd@!
EOF
(cd "$B/payload" && ../sete-zip/7zz a -t7z -mx=9 -m0=BCJ2 -m1=LZMA2:d=64m:fb=273 \
  -ms=on -mmt=on ../payload.7z instalar.bat programa)
cat "$B/sfx/bin/7zSD.sfx" "$B/sfx-config.txt" "$B/payload.7z" \
  > Fototeca-Instalador-1.0.3.exe
"$B/sete-zip/7zz" t Fototeca-Instalador-1.0.3.exe
sha256sum Fototeca-Instalador-1.0.3.exe
ls -la Fototeca-Instalador-1.0.3.exe
