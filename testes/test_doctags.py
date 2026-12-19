"""DocTags (saída do Granite-Docling) para Markdown."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from leitor.ocr import doctags  # noqa: E402

PAGINA = (
    "<doctag><page_header><loc_20><loc_10><loc_300><loc_18>Revista X - 2026</page_header>"
    "<title><loc_40><loc_30><loc_460><loc_45>Contrato de Prestação de Serviços</title>"
    "<section_header_level_1><loc_40><loc_60><loc_300><loc_70>1. Objeto</section_header_level_1>"
    "<text><loc_40><loc_80><loc_460><loc_120>O contratado prestará os serviços\ndescritos no anexo.</text>"
    "<unordered_list><list_item><loc_50><loc_130><loc_400><loc_140>limpeza;</list_item>"
    "<list_item><loc_50><loc_142><loc_400><loc_152>manutenção.</list_item></unordered_list>"
    "<ordered_list><list_item><loc_50><loc_160><loc_400><loc_170>Primeiro</list_item>"
    "<list_item><loc_50><loc_172><loc_400><loc_182>Segundo</list_item></ordered_list>"
    "<otsl><loc_40><loc_200><loc_460><loc_260><ched>Item<ched>Valor (R$)<nl>"
    "<fcel>Limpeza<fcel>1.000,00<nl><fcel>Total | geral<lcel><nl><fcel>Obs.<ecel><nl></otsl>"
    "<formula><loc_40><loc_270><loc_200><loc_280>E = m c^2</formula>"
    "<code><loc_40><loc_290><loc_300><loc_320><_Python_>print('olá')\nx = 1</code>"
    "<picture><loc_300><loc_330><loc_460><loc_420><natural_image><caption><loc_300><loc_425><loc_460><loc_435>"
    "Figura 1: foto do local</caption></picture>"
    "<footnote><loc_40><loc_470><loc_460><loc_480>¹ Valores com impostos.</footnote>"
    "<page_footer><loc_240><loc_490><loc_260><loc_495>3</page_footer></doctag>"
)


def test_pagina_completa_vira_markdown():
    documento = doctags.converter(PAGINA)
    texto = documento.markdown()
    assert texto.startswith("# Contrato de Prestação de Serviços\n\n## 1. Objeto\n\n")
    assert "O contratado prestará os serviços descritos no anexo." in texto
    assert "- limpeza;\n- manutenção." in texto
    assert "1. Primeiro\n2. Segundo" in texto
    assert "| Item | Valor (R$) |\n|---|---|\n| Limpeza | 1.000,00 |\n| Total \\| geral |  |\n| Obs. |  |" in texto
    assert "$$\nE=mc^2\n$$" in texto  # o LaTeX sem os espaços que a IA põe entre as letras, sem escapar
    assert "```\nprint('olá')\nx = 1\n```" in texto
    assert "*[imagem: Figura 1: foto do local]*" in texto
    assert "*¹ Valores com impostos.*" in texto
    assert "Revista X" not in texto and documento.cabecalhos == ["Revista X - 2026", "3"]


def test_posicoes_das_partes():
    documento = doctags.converter(PAGINA)
    titulo = documento.partes[0]
    assert titulo.tipo == "titulo" and titulo.caixa == (0.08, 0.06, 0.92, 0.09)
    tabela = next(p for p in documento.partes if p.tipo == "tabela")
    assert tabela.caixa == (0.08, 0.4, 0.92, 0.52)


def test_tabela_sem_cabecalho_e_com_cabecalho_em_duas_linhas():
    sem = doctags.para_markdown("<otsl><fcel>a<fcel>b<nl><fcel>c<fcel>d<nl></otsl>")
    assert sem.strip() == "| a | b |\n|---|---|\n| c | d |"
    duas = doctags.para_markdown("<otsl><ched>Ano<ched>Receita<nl><ched><ched>R$ mil<nl><fcel>2025<fcel>10<nl></otsl>")
    assert duas.strip() == "| Ano | Receita / R$ mil |\n|---|---|\n| 2025 | 10 |"
    desigual = doctags.para_markdown("<otsl><fcel>a<fcel>b<fcel>c<nl><fcel>d<nl></otsl>")
    assert desigual.strip().splitlines()[-1] == "| d |  |  |"


def test_grafico_com_dados_e_saida_incompleta():
    grafico = doctags.para_markdown(
        "<chart><loc_1><loc_2><loc_3><loc_4><bar_chart><otsl><ched>Mês<ched>Total<nl><fcel>Jan<fcel>5<nl></otsl></chart>"
    )
    assert "| Mês | Total |" in grafico and "*[gráfico]*" in grafico
    # a IA parou no meio (limite de tamanho): o que veio até ali aparece
    cortado = doctags.para_markdown("<doctag><text><loc_1><loc_2><loc_3><loc_4>Parágrafo inteiro.</text><text><loc_5>Metade do")
    assert cortado.strip() == "Parágrafo inteiro.\n\nMetade do"


def test_titulos_por_nivel_e_caixas_de_marcar():
    texto = doctags.para_markdown(
        "<section_header_level_2>1.1 Escopo</section_header_level_2>"
        "<checkbox_selected>Aceito</checkbox_selected><checkbox_unselected>Recuso</checkbox_unselected>"
    )
    assert texto == "### 1.1 Escopo\n\n☑ Aceito\n\n☐ Recuso\n"


def test_texto_simples():
    documento = doctags.converter(PAGINA)
    texto = documento.texto()
    assert texto.startswith("Contrato de Prestação de Serviços\n\n1. Objeto\n\n")
    assert "• limpeza;\n• manutenção." in texto
    assert "1. Primeiro\n2. Segundo" in texto
    assert "Item\tValor (R$)\nLimpeza\t1.000,00\nTotal | geral\t\nObs.\t" in texto
    assert "E=mc²" in texto and "$$" not in texto  # a fórmula em texto legível
    assert "print('olá')\nx = 1" in texto and "```" not in texto
    assert "[imagem: Figura 1: foto do local]" in texto
    assert "¹ Valores com impostos." in texto and "*" not in texto


def test_texto_da_pagina_nunca_vira_html():
    """Um PDF com "<img ...>" escrito na página: no Markdown fica como texto (no painel o resto sumiria)."""
    documento = doctags.converter(
        "<text>Veja <img src='C:/x.png'> e a\\b</text>"
        "<otsl><fcel>x <y src=1> z<fcel>![foto](C:/y.png)<nl></otsl>"
        "<formula>a < b</formula><code><script>x</script></code>"
    )
    md = documento.markdown()
    assert "Veja \\<img src='C:/x.png'> e a\\\\b" in md
    assert "| x \\<y src=1> z | !\\[foto](C:/y.png) |" in md
    assert "$$\na\\lt b\n$$" in md  # "<" vira \lt: no Markdown, "<" poderia virar HTML
    assert "<script>" not in md and "```\nx\n```" in md  # <script> tem jeito de etiqueta: sai como as desconhecidas
    texto = documento.texto()  # no texto simples, tudo como está na página
    assert "Veja <img src='C:/x.png'> e a\\b" in texto and "x <y src=1> z\t![foto](C:/y.png)" in texto


def test_markdown_escapado_aparece_certo_na_tela():
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QTextBrowser

    app = QApplication.instance() or QApplication([])  # noqa: F841
    tela = QTextBrowser()
    tela.setMarkdown(doctags.para_markdown("<text>Veja <img src='C:/x.png'> antes</text><text>depois</text>"))
    assert tela.toPlainText().split() == ["Veja", "<img", "src='C:/x.png'>", "antes", "depois"]
