# Gera o Fototeca.exe para Windows — sem precisar de Python no PC de quem instala.
# Roda numa máquina Windows ou no GitHub Actions (windows-latest).
# Uso: .\pacote\build-windows.ps1 [-Versao 1.0.3] [-PularInstalacao]
param(
  [string]$Versao = "1.0.3",
  [switch]$PularInstalacao
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

# Falha cedo se faltar recurso que tem que ir dentro do .exe
foreach ($obrigatorio in @("app.py", "static\index.html",
    "modelos\face_detection_yunet_2023mar.onnx",
    "modelos\face_recognition_sface_2021dec.onnx")) {
  if (-not (Test-Path $obrigatorio)) {
    throw "Arquivo obrigatório não encontrado: $obrigatorio"
  }
}

# O .ico é binário e não sobe pelo push de texto: ele vai como .b64 e
# é reconstruído aqui (ícone do programa e do instalador).
# Sempre reconstruir do .b64: ícone velho em disco não pode vazar p/ o build.
$b64 = Get-Content "pacote\fototeca.ico.b64" -Raw
[IO.File]::WriteAllBytes("pacote\fototeca.ico",
  [Convert]::FromBase64String($b64))

if (-not $PularInstalacao) {
  python -m pip install --upgrade pip
  if ($LASTEXITCODE -ne 0) { throw "pip install --upgrade pip falhou ($LASTEXITCODE)" }
  python -m pip install -r requirements.txt pyinstaller
  if ($LASTEXITCODE -ne 0) { throw "pip install das dependências falhou ($LASTEXITCODE)" }
}

# --add-data usa ";" no Windows: "origem;destino dentro do .exe" (pasta _MEIPASS).
# modelos\ = YuNet (MIT) + SFace (Apache-2.0); licencas\ vai junto se existir.
$argumentos = @(
  "-m", "PyInstaller",
  "--noconfirm",
  "--clean",
  "--onefile",
  "--windowed",
  "--name", "Fototeca",
  "--add-data", "static;static",
  "--add-data", "modelos;modelos",
  "--add-data", "pacote\fototeca.ico;.",
  "--icon", "pacote\fototeca.ico",
  "--collect-all", "webview",
  "--collect-all", "pythonnet",
  "--hidden-import", "clr",
  "--hidden-import", "webview.platforms.edgechromium",
  "--collect-binaries", "cv2",
  "--hidden-import", "cv2",
  "--hidden-import", "tkinter.filedialog",
  "--hidden-import", "pillow_heif"
)
if (Test-Path "licencas\*.txt") {
  $argumentos += @("--add-data", "licencas;licencas")
}
$argumentos += "app.py"

python @argumentos
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falhou ($LASTEXITCODE)" }
if (-not (Test-Path "dist\Fototeca.exe")) { throw "dist\Fototeca.exe não foi gerado" }

$tamanhoMB = [math]::Round((Get-Item "dist\Fototeca.exe").Length / 1MB, 1)
Write-Host "Pronto: dist\Fototeca.exe (versão $Versao, $tamanhoMB MB)"
Write-Host "Instalador: ISCC.exe /DAppVersao=$Versao pacote\Fototeca.iss"
