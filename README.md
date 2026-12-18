# Fototeca — v1.0.15

Programa de PC (Windows) que organiza a fototeca da família **sem mandar
nenhuma foto para a internet**: tudo roda local, em `127.0.0.1`, no PC de
quem usa, em **janela própria de programa**
(pywebview/WebView2 no Windows — sem abas nem barra de endereço; se a
janela nativa falhar num PC, abre no navegador como reserva). Junção do Memora (cara simples, tela Pessoas) + ideias do Immich
+ ideias da Su (Duplicadas estilo Tinder, busca por idade, quarentena
reversível).

## O que faz

- **Varredura somente-leitura** da pasta de fotos escolhida: índice com
  data (EXIF), tamanho e resolução; duplicadas exatas (SHA-256) e fotos
  parecidas (hash perceptual — pega versão de WhatsApp, recorte, sequência).
  Pasta `OMINIRA` e a pasta de duplicadas ficam fora, sempre.
- **Rostos locais** (YuNet MIT + SFace Apache-2.0, modelos em `modelos/`,
  licenças em `licencas/`): detecta e agrupa por pessoa, índice incremental
  com progresso, pausa e retomada — foto já processada não é refeita.
- **Pessoas**: nomear, cadastrar nascimento, juntar fases da mesma pessoa,
  "É um pet" e "Não é pessoa". **Pets** e **Linha do tempo** reais.
  Na página da pessoa, um **anel rosa marca o rosto dela** em cada foto
  (foto de grupo/print não esconde mais quem é quem), com botão
  **Mostrar rostinho** liga/desliga, foto grande ao clicar e
  **Aproximar no rosto**; as fotos vêm com rosto maior/nítido primeiro
  e print com rostinho minúsculo por último.
- **Biblioteca** por mês; **Buscar por idade** (pessoa + meses, foto sem
  data certa separada); **Achar por foto** a partir de uma foto de
  referência; busca no topo por nome, pasta ou pessoa nomeada.
- **Duplicadas**: parecidas lado a lado (Fica a A / Ficam as duas /
  Fica a B, desfazer, setas do teclado); exatas em lote. **Decisão
  guardada não volta**: "ficam as duas", par decidido e perdedora já
  aplicada nunca reaparecem na fila — nem fechando/abrir, nem
  atualizando, nem varrendo de novo; contador do menu e progresso só
  mostram o que falta decidir. O agrupamento de parecidas é por
  líder com critério combinado (média 8x8 + 16x16 + gradiente
  16x16), sem encadear milhares de fotos de fundo parecido num grupo
  só; resultado antigo é reagrupado ao abrir, com barrinha, lendo só
  as fotos dos grupos. Cada foto
  mostra data e hora completas com a fonte rotulada (EXIF, nome do
  arquivo ou arquivo), selos **mais antiga/mais nova** com a diferença
  escrita e **melhor qualidade / sugerida pra ficar** (resolução, peso
  do arquivo e nitidez medida) com o motivo — sugestão só, a decisão
  é da pessoa. Foto em modo retrato aparece inteira, sem corte, nas
  Duplicadas e nas grades. **Dois cliques** numa foto abre ela grande
  em qualquer grade, sem decidir nada nas Duplicadas. Perdedora vai
  para a **quarentena** na pasta que a pessoa escolheu
  (ex.: `G:\FOTOTECA - DUPLICADAS` ou `C:\Users\...\Pictures\FOTOTECA - DUPLICADAS`),
  com manifesto de origem/destino, **Restaurar tudo** e
  **Apagar tudo de uma vez** só do que o programa moveu e registrou.
  Nada é apagado sem a revisão final da usuária.
- **Caminho da foto em toda foto**: botão escrito **📂 Abrir pasta
  da foto** (abre a pasta no Explorer com o arquivo selecionado) e
  **Copiar caminho** (caminho completo) nas grades (Biblioteca,
  página da pessoa, Linha do tempo, Buscar por idade, Achar por
  foto, Início, busca), nas candidatas das Duplicadas (com o
  caminho completo escrito embaixo da foto), na lista de grupos da
  varredura e na foto grande, que mostra o caminho completo na
  legenda. O programa só abre caminho que está no índice dele —
  caminho arbitrário vindo da tela é recusado; foto que sumiu da
  pasta abre a pasta e avisa, sem fingir que selecionou.
- **Setinha de ocultar/mostrar** em cada bloco grande (Pessoas, Pra
  revisar, Fotos da pessoa, cada mês da Biblioteca, cada ano da Linha
  do tempo, resultados): título com nome e contagem continua visível
  quando oculto, e o estado é lembrado ao fechar/abrir. Biblioteca e
  Linha do tempo ocultam/mostram todos os meses/anos de uma vez.
- **Botão Atualizar**: consulta as Releases do GitHub
  (`ominiraatelie-cpu/fototeca`), baixa o instalador novo, fecha o
  programa, instala por cima e **reabre sozinho** (ajudante fora do
  programa espera instalar terminar, relança com janela normal,
  confere se subiu e registra em `dados/atualizacao/atualizar.log`;
  se não conseguir reabrir, avisa na tela), sem perder índice, nomes
  nem decisões.

Fora desta versão, de propósito: busca por conteúdo ("praia", "bolo") —
exigiria um modelo de imagem/texto pesado; a busca atual cobre nome,
pasta, pessoa e idade. Vídeo entra no índice e na busca de rostos por um
quadro do meio; miniatura de vídeo é um ícone 🎬.

## Como rodar

- **Usuária final:** instalador `Fototeca-Instalador-1.0.15.exe`
  (próximo, próximo, concluir) — sem Python, sem conta. Primeira abertura
  pergunta a pasta das fotos e a das duplicadas e já começa a varredura.
  Dados de cada pessoa em `%LOCALAPPDATA%\Fototeca`.
  Versões novas saem nas Releases do repositório e chegam pelo botão Atualizar.
- **Desenvolvimento:** `pip install -r requirements.txt` e `python app.py --abrir`
  (janela própria; sem `--abrir`, só o servidor local em `http://127.0.0.1:8765`).

## Gerar o instalador

A raiz deste repositório é o conteúdo de `programa/`. No GitHub Actions
(`.github/workflows/build-windows.yml`): push na `main` roda os testes,
gera `Fototeca.exe` (PyInstaller, modelos dentro), testa o executável,
compila o instalador com Inno Setup e publica os artefatos; tag `v*`
cria a Release que alimenta o botão Atualizar. Local, numa máquina
Windows: `pacote\build-windows.ps1` + Inno Setup em `pacote\Fototeca.iss`.

## Testes

```
python testes/testar.py             # varredura, exatas, parecidas, idade
python testes/testar_quarentena.py  # mover, restaurar, apagar, OMINIRA fora
python testes/testar_rostos.py      # detectar, agrupar, juntar, pet, achar
python testes/testar_icone.py       # ícone aprovado, atalho sem disquete
python testes/testar_decisoes_duplicadas.py  # decisão guardada não volta
python testes/testar_atualizacao.py # atualizar fecha, instala e reabre
python testes/testar_abrir_pasta.py # abrir pasta/copiar caminho, só do índice
```

Os testes usam só imagens sintéticas/fictícias — nunca fotos reais.

Ícone (v1.0.3+, barra de tarefas na v1.0.6): duas fotinhas sobrepostas com coração, fundo escuro
(aprovado pela Su); o atalho aponta para ele explicitamente.
