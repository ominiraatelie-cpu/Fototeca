"""Regressão 17/12/2026: setinha de ocultar/mostrar seção.

Pedido da Su: "poe a seta de seletor pra ocultar, pq ta enorme as
abas ai rolar scroll ate embaixo e ruim". Blocos grandes (Pessoas,
Pra revisar, meses da Biblioteca, anos da Linha do tempo, Fotos da
pessoa, resultados, listas da varredura) ganham ▸/▾ com nome e
contagem no título; estado lembrado ao fechar/abrir (config);
ação principal nunca fica atrás do seletor.
"""
import json
import os
import pathlib
import sys
import tempfile

RAIZ = pathlib.Path(__file__).resolve().parent.parent
html = (RAIZ / "static" / "index.html").read_text(encoding="utf-8")

# setinha com nome escrito do que oculta + contagem no título
for trecho in ("data-ocultar=", "secao-cab", "secao-conta", "secao-acao",
               "▸", "▾", '"Ocultar"', '"Mostrar"', "aria-expanded",
               "Ocultar ou mostrar:"):
    assert trecho in html, trecho

# seções grandes presentes
for chave in ("pessoas-principais", "pessoas-revisao", "pessoa-fotos",
              "pets", "inicio-ultimas", "busca-resultados",
              "idade-resultados", "idade-sem-data", "porfoto-resultados",
              "varredura-etapas", "duplicadas-como-funciona",
              "quarentena-como-funciona"):
    assert f'data-secao="{chave}"' in html, chave
# seções dinâmicas: mês, ano e listas da varredura
for trecho in ('secaoHTML("biblioteca-" + m.mes',
               'secaoHTML("linha-" + ano',
               'secaoHTML("varredura-exatas"',
               'secaoHTML("varredura-parecidas"',
               'data-ocultar-todos="biblioteca-"',
               'data-mostrar-todos="biblioteca-"',
               'data-ocultar-todos="linha-"',
               'data-mostrar-todos="linha-"'):
    assert trecho in html, trecho

# contagens atualizadas junto do título (visíveis mesmo oculto)
for trecho in ("pessoas-conta", "revisao-conta", "pessoa-fotos-conta",
               "pets-conta", "inicio-ultimas-conta", "busca-resultados-conta",
               "idade-conta", "idade-semdata-conta", "porfoto-conta"):
    assert trecho in html, trecho

# estado lembrado: salva no config e restaura ao abrir
assert "secoes_ocultas" in html
assert "cfg.secoes_ocultas" in html
assert "salvarSecoesOcultas" in html
assert ".secao.oculta .secao-corpo{display:none}" in html

# ação principal fora do corpo ocultável
def fora_do_corpo(acao, chave):
    corpo = html.index(f'id="secao-corpo-{chave}"')
    assert html.index(acao) < corpo, (acao, chave)

fora_do_corpo('id="juntar-fases"', "pessoas-principais")
fora_do_corpo('id="mostrar-rostinho"', "pessoa-fotos")
# palco das Duplicadas e ações da quarentena não estão em seção nenhuma
assert 'data-secao="tinder' not in html
assert html.index('id="tinder-palco"') < html.index(
    'data-secao="duplicadas-como-funciona"')
assert html.index('id="quarentena-apagar"') < html.index(
    'data-secao="quarentena-como-funciona"')
assert html.index('id="rostos-iniciar"') > html.index(
    'data-secao="varredura-etapas"')  # botões depois da lista ocultável

# backend: estado sobrevive a fechar/abrir, com validação
tmp = pathlib.Path(tempfile.mkdtemp())
os.environ["FOTOTECA_INSTALADO"] = "1"
os.environ["LOCALAPPDATA"] = str(tmp)
sys.path.insert(0, str(RAIZ))
import app  # noqa: E402

app.salvar_config({"pasta_fotos": "/fotos",
                   "secoes_ocultas": {"biblioteca-2020-10": True,
                                      "pessoas-revisao": True,
                                      "aberta": False, 7: True}})
config = app.ler_config()
assert config["secoes_ocultas"] == {"biblioteca-2020-10": True,
                                    "pessoas-revisao": True, "7": True}, config
assert config["pasta_fotos"] == "/fotos"  # não apaga o resto
# mostrar de novo: chave some e o resto do config fica
app.salvar_config({"secoes_ocultas": {"pessoas-revisao": True}})
config = app.ler_config()
assert config["secoes_ocultas"] == {"pessoas-revisao": True}
assert config["pasta_fotos"] == "/fotos"
# lixo não entra: não-dict vira vazio, teto de 500 chaves
app.salvar_config({"secoes_ocultas": "lixo"})
assert app.ler_config()["secoes_ocultas"] == {}
app.salvar_config({"secoes_ocultas": {f"s{i}": True for i in range(900)}})
assert len(app.ler_config()["secoes_ocultas"]) == 500
# arquivo em disco é o que volta ao reabrir
em_disco = json.loads((app.DADOS / "config.json").read_text(encoding="utf-8"))
assert len(em_disco["secoes_ocultas"]) == 500

print("OCULTAR SEÇÕES: TODOS OS TESTES PASSARAM")
