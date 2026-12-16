; Instalador da Fototeca — instalar e pronto, em qualquer PC Windows (64 bits),
; sem Python. Compilar com Inno Setup 6 depois de gerar dist\Fototeca.exe:
;   ISCC.exe /DAppVersao=1.0.3 pacote\Fototeca.iss
; Os modelos de rosto (YuNet/SFace) já vão dentro do Fototeca.exe (PyInstaller).
#define AppNome "Fototeca"
#ifndef AppVersao
  #define AppVersao "1.0.3"
#endif

[Setup]
; AppId fixo para sempre: é ele que faz o Windows reconhecer a atualização
; como o mesmo programa (não trocar depois de publicar a primeira versão).
AppId={{8F3A6C2E-4B1D-4E7A-9C5F-2D6B8A1E0F47}
AppName={#AppNome}
AppVersion={#AppVersao}
AppPublisher=Ateliê Òmìnira
VersionInfoVersion={#AppVersao}
VersionInfoProductName={#AppNome}
DefaultDirName={autopf}\{#AppNome}
DefaultGroupName={#AppNome}
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=Fototeca-Instalador-{#AppVersao}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; Instala só para o usuário atual, sem pedir senha de administrador.
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayName={#AppNome} {#AppVersao}
SetupIconFile=fototeca.ico
UninstallDisplayIcon={app}\fototeca.ico
CloseApplications=yes

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na área de trabalho"; GroupDescription: "Atalhos:"

[Files]
Source: "..\dist\Fototeca.exe"; DestDir: "{app}"; Flags: ignoreversion
; Ícone aprovado pela Su (duas fotinhas + coração): vai instalado junto para
; o atalho apontar para ele explicitamente — sem isso o Windows mostrava o
; disquete genérico no atalho herdado da instalação antiga.
Source: "fototeca.ico"; DestDir: "{app}"; Flags: ignoreversion
; Licenças dos modelos/bibliotecas, quando existirem na pasta licencas\
Source: "..\licencas\*"; DestDir: "{app}\licencas"; Flags: ignoreversion skipifsourcedoesntexist recursesubdirs

[Icons]
Name: "{group}\{#AppNome}"; Filename: "{app}\Fototeca.exe"; IconFilename: "{app}\fototeca.ico"
Name: "{autodesktop}\{#AppNome}"; Filename: "{app}\Fototeca.exe"; IconFilename: "{app}\fototeca.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\Fototeca.exe"; Description: "Abrir a Fototeca agora"; Flags: nowait postinstall skipifsilent
