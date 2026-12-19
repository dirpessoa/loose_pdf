"""Documentos de exemplo para os testes de marcadores e do índice automático.

criar_livro: capa, sumário impresso (com pontilhado e números das páginas,
contados a partir da primeira página de texto, como nos livros), capítulos e
seções com letras de tamanhos diferentes, cabeçalho e rodapé repetidos e uma
tabela com cabeçalho em negrito (que não deve virar título).

criar_pagina_de_site: imita o PDF que o Chrome/Edge gera ao salvar uma página
de site (o caso dos guias exportados do Perplexity): todas as fontes são
"Type3" sem nome e sem marca de negrito; o negrito só aparece no desenho das
letras (traço mais grosso), os títulos de seção são só 12% maiores que o texto
e os subtítulos têm o mesmo tamanho do texto.
"""
from __future__ import annotations

from pathlib import Path

import pymupdf

TEXTO = (
    "O contratado deverá apresentar os documentos exigidos no prazo estabelecido. A fiscalização "
    "acompanhará a execução dos serviços e registrará as ocorrências em livro próprio. Os pagamentos "
    "serão feitos mensalmente, mediante a apresentação da nota fiscal e dos comprovantes."
)

# (nível, título, página do conteúdo onde começa — 0 = primeira página de texto)
ESTRUTURA = [
    (1, "1 Introdução", 0),
    (2, "1.1 Objetivos do documento", 0),
    (2, "1.2 Definições", 1),
    (1, "2 Condições gerais", 2),
    (2, "2.1 Prazos de entrega", 2),
    (2, "2.2 Pagamentos", 3),
    (1, "3 Penalidades", 4),
    (2, "3.1 Multas por atraso", 4),
    (2, "3.2 Rescisão do contrato", 5),
]
PAGINAS_ANTES = 2  # capa e sumário
PAGINAS_TEXTO = 6


def _corpo(pagina: pymupdf.Page, y: float, linhas: int = 6) -> float:
    import textwrap

    for linha in textwrap.wrap(TEXTO * 2, 95)[:linhas]:
        pagina.insert_text((60, y), linha, fontname="helv", fontsize=10)
        y += 14
    return y + 10


def criar_livro(caminho: Path) -> Path:
    doc = pymupdf.open()
    capa = doc.new_page(width=595, height=842)
    capa.insert_text((60, 300), "Manual de Teste", fontname="hebo", fontsize=28)
    capa.insert_text((60, 340), "Equipe de Desenvolvimento", fontname="helv", fontsize=14)

    sumario = doc.new_page(width=595, height=842)
    sumario.insert_text((60, 90), "Sumário", fontname="hebo", fontsize=18)
    y = 130
    medida = pymupdf.Font("helv")
    for nivel, titulo, pagina in ESTRUTURA:
        x = 60 + 18 * (nivel - 1)
        fonte = "hebo" if nivel == 1 else "helv"
        sumario.insert_text((x, y), titulo, fontname=fonte, fontsize=11)
        fim = x + medida.text_length(titulo, 11) + 6
        pontos = int((500 - fim) / medida.text_length(". ", 11))
        sumario.insert_text((fim, y), ". " * pontos, fontname="helv", fontsize=11)
        sumario.insert_text((520, y), str(pagina + 1), fontname=fonte, fontsize=11)  # número impresso
        y += 20

    for k in range(PAGINAS_TEXTO):
        pagina = doc.new_page(width=595, height=842)
        pagina.insert_text((60, 40), "Manual de Teste - versão 1", fontname="helv", fontsize=8)  # cabeçalho
        pagina.insert_text((290, 815), str(k + 1), fontname="helv", fontsize=8)  # rodapé (número impresso)
        y = 90
        for nivel, titulo, inicio in ESTRUTURA:
            if inicio != k:
                continue
            tamanho = 18 if nivel == 1 else 13
            pagina.insert_text((60, y), titulo, fontname="hebo", fontsize=tamanho)
            y = _corpo(pagina, y + 30)
        if k == 3:  # tabela: cabeçalho em negrito, células lado a lado
            for x, texto in ((60, "Item"), (200, "Prazo"), (340, "Valor")):
                pagina.insert_text((x, y), texto, fontname="hebo", fontsize=10)
            y += 16
            for x, texto in ((60, "Projeto"), (200, "30 dias"), (340, "R$ 10.000,00")):
                pagina.insert_text((x, y), texto, fontname="helv", fontsize=10)
            y += 26
        _corpo(pagina, y, 10)
    doc.save(caminho)
    return caminho


def pagina_esperada(inicio_conteudo: int) -> int:
    """Índice (0 = primeira) da página do PDF onde começa o conteúdo número `inicio_conteudo`."""
    return PAGINAS_ANTES + inicio_conteudo


# ------------------------------------------------- página de site (fontes Type3)

# nomes das letras no PDF (fora as letras sem acento, que têm o próprio nome)
_NOMES_DAS_LETRAS = {
    " ": "space", ".": "period", ",": "comma", ":": "colon", "/": "slash", "-": "hyphen", "[": "bracketleft",
    "]": "bracketright", "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five",
    "6": "six", "7": "seven", "8": "eight", "9": "nine", "á": "aacute", "â": "acircumflex", "ã": "atilde",
    "ç": "ccedilla", "é": "eacute", "ê": "ecircumflex", "í": "iacute", "ó": "oacute", "ô": "ocircumflex",
    "õ": "otilde", "ú": "uacute", "É": "Eacute", "Á": "Aacute",
}
_AVANCO = 550  # largura de cada letra, em milésimos do tamanho

# Estrutura do "site": (tipo, texto). Os títulos esperados estão em TITULOS_DO_SITE.
_FRASE = ("Os pagamentos serão feitos mensalmente, mediante a apresentação da nota fiscal e dos "
          "comprovantes exigidos, conforme as regras definidas neste guia de contratações públicas.")
SITE = [
    ("h1", "Guia Completo de Contratações: Planejamento, Execução e Encerramento dos Contratos"),
    ("p", _FRASE + " [1] [2]"),
    ("h2", "Planejamento da Contratação"),
    ("h3", "Estudo Técnico Preliminar"),
    ("p", _FRASE),
    ("li", "Prazo de Entrega: " + _FRASE),
    ("li", "Garantia: " + _FRASE),
    ("h3", "Pesquisa de Preços"),
    ("p", _FRASE + " " + _FRASE),
    ("p_negrito", "Toda esta frase importante aparece em negrito no meio do texto."),
    ("h2", "Execução do Contrato"),
    ("p_maior", _FRASE + " " + _FRASE + " " + _FRASE),
    ("h3", "Fiscalização dos Serviços"),
    ("p", _FRASE),
    ("h2", "Encerramento"),
    ("p", _FRASE),
    ("ref", "1. https://www.exemplo.gov.br/contratacoes/guia-de-boas-praticas/"),
    ("ref", "2. https://www.exemplo.gov.br/contratacoes/pesquisa-de-precos/"),
]
TITULOS_DO_SITE = [
    (1, "Guia Completo de Contratações: Planejamento, Execução e Encerramento dos Contratos"),
    (1, "Planejamento da Contratação"),
    (2, "Estudo Técnico Preliminar"),
    (2, "Pesquisa de Preços"),
    (1, "Execução do Contrato"),
    (2, "Fiscalização dos Serviços"),
    (1, "Encerramento"),
]


def _fonte_tipo3(doc: pymupdf.Document, letras: str, haste: int) -> int:
    """Fonte Type3 sem nome: cada letra é desenhada com duas hastes da grossura dada (em milésimos)."""
    codigos = sorted({ord(c) for c in letras})
    desenhos = []
    for codigo in codigos:
        c = chr(codigo)
        xref = doc.get_new_xref()
        doc.update_object(xref, "<<>>")
        if c == " ":
            desenho = f"{_AVANCO} 0 d0"
        else:
            altura = 700 if (c.isupper() or c.isdigit()) else 500
            desenho = (f"{_AVANCO} 0 0 0 {_AVANCO} {altura} d1 "
                       f"60 0 {haste} {altura} re f {490 - haste} 0 {haste} {altura} re f")
        doc.update_stream(xref, desenho.encode())
        desenhos.append((codigo, _NOMES_DAS_LETRAS.get(c, c), xref))
    procs = " ".join(f"/{nome} {xref} 0 R" for _, nome, xref in desenhos)
    diferencas = " ".join(f"{codigo} /{nome}" for codigo, nome, _ in desenhos)
    larguras = " ".join(str(_AVANCO if codigo in codigos else 0) for codigo in range(codigos[0], codigos[-1] + 1))
    fonte = doc.get_new_xref()
    doc.update_object(fonte, (
        f"<< /Type /Font /Subtype /Type3 /FontBBox [0 -200 {_AVANCO} 800] /FontMatrix [0.001 0 0 0.001 0 0] "
        f"/CharProcs << {procs} >> /Encoding << /Type /Encoding /Differences [{diferencas}] >> "
        f"/FirstChar {codigos[0]} /LastChar {codigos[-1]} /Widths [{larguras}] /Resources << >> >>"
    ))
    return fonte


def _texto_pdf(texto: str) -> str:
    return "(" + texto.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ")"


def criar_pagina_de_site(caminho: Path) -> Path:
    import textwrap

    doc = pymupdf.open()
    todas = "".join(texto for _, texto in SITE)
    fontes = {"R": _fonte_tipo3(doc, todas, 70), "B": _fonte_tipo3(doc, todas, 130)}  # comum e negrito
    paginas: list[list[str]] = [[]]
    y = 60.0

    def escrever(partes: list[tuple[str, float, str]], altura: float) -> None:
        """Uma linha: partes (fonte, tamanho, texto) uma depois da outra."""
        nonlocal y
        if y + altura > 780:
            paginas.append([])
            y = 60.0
        comandos = [f"BT 1 0 0 1 60 {842 - y - altura * 0.8:.2f} Tm"]
        for fonte, tamanho, texto in partes:
            comandos.append(f"/{fonte} {tamanho} Tf {_texto_pdf(texto)} Tj")
        comandos.append("ET")
        paginas[-1].append(" ".join(comandos))
        y += altura * 1.5

    for tipo, texto in SITE:
        if tipo in ("h1", "h2"):
            y += 12
            for linha in textwrap.wrap(texto, 70):
                escrever([("B", 11.81, linha)], 11.81)
            y += 4
        elif tipo == "h3":
            y += 8
            escrever([("B", 10.5, texto)], 10.5)
            y += 4
        elif tipo == "li":  # item de lista que começa em negrito ("Prazo de Entrega: ...")
            rotulo = texto.split(": ", 1)[0]
            linhas = textwrap.wrap(texto, 80)
            escrever([("B", 10.5, rotulo + ":"), ("R", 10.5, linhas[0][len(rotulo) + 1:])], 10.5)
            for linha in linhas[1:]:
                escrever([("R", 10.5, linha)], 10.5)
            y += 6
        elif tipo == "ref":
            escrever([("R", 9.19, texto)], 9.19)
        else:
            fonte, tamanho = {"p": ("R", 10.5), "p_negrito": ("B", 10.5), "p_maior": ("R", 11.81)}[tipo]
            for linha in textwrap.wrap(texto, 80 if tamanho < 11 else 70):
                escrever([(fonte, tamanho, linha)], tamanho)
            y += 10
    recursos = "<< /Font << " + " ".join(f"/{n} {x} 0 R" for n, x in fontes.items()) + " >> >>"
    for comandos in paginas:
        pagina = doc.new_page(width=595, height=842)
        conteudo = doc.get_new_xref()
        doc.update_object(conteudo, "<<>>")
        doc.update_stream(conteudo, "\n".join(comandos).encode("latin-1"))
        doc.xref_set_key(pagina.xref, "Resources", recursos)
        doc.xref_set_key(pagina.xref, "Contents", f"{conteudo} 0 R")
    doc.save(caminho)
    return caminho


def _grupo_de_opcoes(doc: pymupdf.Document, pagina: pymupdf.Page, nome: str, rotulo: str,
                     opcoes: list[tuple[str, pymupdf.Rect]]) -> None:
    """Um grupo de botões de opção como os programas de verdade fazem: um campo pai com
    um filho por opção, cada filho com o seu valor (/Sim, /Nao...)."""
    altura = pagina.rect.height
    ligado = doc.get_new_xref()
    doc.update_object(ligado, "<< /Type /XObject /Subtype /Form /BBox [0 0 12 12] >>")
    doc.update_stream(ligado, b"0 g 3 3 6 6 re f")
    desligado = doc.get_new_xref()
    doc.update_object(desligado, "<< /Type /XObject /Subtype /Form /BBox [0 0 12 12] >>")
    doc.update_stream(desligado, b"")
    pai = doc.get_new_xref()
    filhos = []
    for valor, r in opcoes:
        filho = doc.get_new_xref()
        caixa = f"[{r.x0} {altura - r.y1} {r.x1} {altura - r.y0}]"
        doc.update_object(
            filho,
            f"<< /Type /Annot /Subtype /Widget /Parent {pai} 0 R /Rect {caixa} /P {pagina.xref} 0 R /F 4 "
            f"/AS /Off /AP << /N << /{valor} {ligado} 0 R /Off {desligado} 0 R >> >> >>",
        )
        filhos.append(filho)
    referencias = " ".join(f"{x} 0 R" for x in filhos)
    doc.update_object(pai, f"<< /FT /Btn /Ff 49152 /T ({nome}) /TU ({rotulo}) /V /Off /Kids [{referencias}] >>")
    tipo, atuais = doc.xref_get_key(pagina.xref, "Annots")
    atuais = atuais.strip("[]") if tipo == "array" else ""
    doc.xref_set_key(pagina.xref, "Annots", f"[{atuais} {referencias}]")
    tipo, campos = doc.xref_get_key(doc.pdf_catalog(), "AcroForm/Fields")
    campos = campos.strip("[]") if tipo == "array" else ""
    doc.xref_set_key(doc.pdf_catalog(), "AcroForm/Fields", f"[{campos} {pai} 0 R]")


def criar_formulario(caminho: Path, xfa: bool = False) -> Path:
    """Formulário com um campo de cada tipo: texto, várias linhas, senha, caixa de marcar,
    grupo de opções, caixa de escolha, lista, um campo bloqueado e uma assinatura.
    A segunda página é girada (os campos precisam aparecer no lugar certo)."""
    doc = pymupdf.open()
    pagina = doc.new_page(width=595, height=842)

    def campo(p, **dados):
        w = pymupdf.Widget()
        for chave, valor in dados.items():
            setattr(w, chave, valor)
        p.add_widget(w)

    pagina.insert_text((60, 75), "Nome:", fontsize=11)
    campo(pagina, field_type=pymupdf.PDF_WIDGET_TYPE_TEXT, field_name="nome", field_label="Nome completo",
          rect=pymupdf.Rect(140, 60, 450, 82), field_value="")
    pagina.insert_text((60, 115), "Observações:", fontsize=11)
    campo(pagina, field_type=pymupdf.PDF_WIDGET_TYPE_TEXT, field_name="obs", field_label="Observações",
          rect=pymupdf.Rect(140, 100, 450, 170), field_flags=pymupdf.PDF_TX_FIELD_IS_MULTILINE, field_value="")
    campo(pagina, field_type=pymupdf.PDF_WIDGET_TYPE_TEXT, field_name="cpf", field_label="CPF",
          rect=pymupdf.Rect(140, 180, 300, 200), text_maxlen=14, field_value="")
    pagina.insert_text((60, 228), "Li e aceito", fontsize=11)
    campo(pagina, field_type=pymupdf.PDF_WIDGET_TYPE_CHECKBOX, field_name="aceito", field_label="Li e aceito",
          rect=pymupdf.Rect(140, 216, 154, 230), field_value=False)
    pagina.insert_text((60, 265), "Concorda?  Sim        Não", fontsize=11)
    campo(pagina, field_type=pymupdf.PDF_WIDGET_TYPE_COMBOBOX, field_name="estado", field_label="Estado",
          rect=pymupdf.Rect(140, 290, 300, 310), choice_values=["PR", "SP", "RJ"], field_value="PR")
    campo(pagina, field_type=pymupdf.PDF_WIDGET_TYPE_LISTBOX, field_name="cor", field_label="Cor preferida",
          rect=pymupdf.Rect(140, 320, 300, 370), choice_values=["Azul", "Verde", "Vermelho"], field_value="Azul")
    campo(pagina, field_type=pymupdf.PDF_WIDGET_TYPE_TEXT, field_name="protocolo", field_label="Protocolo",
          rect=pymupdf.Rect(140, 380, 300, 400), field_value="2026-0042", field_flags=pymupdf.PDF_FIELD_IS_READ_ONLY)
    campo(pagina, field_type=pymupdf.PDF_WIDGET_TYPE_SIGNATURE, field_name="assinatura", field_label="Assinatura",
          rect=pymupdf.Rect(140, 420, 400, 470))
    _grupo_de_opcoes(doc, pagina, "concorda", "Você concorda?",
                     [("Sim", pymupdf.Rect(140, 254, 152, 266)), ("Nao", pymupdf.Rect(200, 254, 212, 266))])

    girada = doc.new_page(width=595, height=842)
    campo(girada, field_type=pymupdf.PDF_WIDGET_TYPE_TEXT, field_name="cidade", field_label="Cidade",
          rect=pymupdf.Rect(100, 100, 300, 122), field_value="")
    girada.set_rotation(90)
    if xfa:
        doc.xref_set_key(doc.pdf_catalog(), "AcroForm/XFA", "[(template) <<>>]")
    doc.save(caminho)
    return caminho
