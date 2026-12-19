"""Comparar duas versões de um documento."""
import sys
import time
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from leitor import comparar  # noqa: E402
from leitor.comparar import MUDOU, SO_AQUI, SO_NO_OUTRO  # noqa: E402


def _doc(paginas: list[list[str]]) -> pymupdf.Document:
    doc = pymupdf.open()
    for linhas in paginas:
        pagina = doc.new_page(width=595, height=842)
        y = 72
        for linha in linhas:
            pagina.insert_text((60, y), linha, fontsize=11)
            y += 16
    return doc


def _comparar(a: pymupdf.Document, b: pymupdf.Document) -> comparar.Resultado:
    pa, sa = comparar.palavras(a)
    pb, sb = comparar.palavras(b)
    return comparar.comparar(pa, pb, sa, sb)


def test_mesmo_texto_com_outras_quebras_de_linha_nao_tem_diferenca():
    a = _doc([["O contratado deverá apresentar os documentos exigidos no", "prazo estabelecido pela fiscali-",
               "zação, com a firma reconhecida."]])
    b = _doc([["O contratado deverá apresentar os", "documentos exigidos no prazo estabelecido",
               "pela fiscalização, com a firma", "reconhecida."]])
    resultado = _comparar(a, b)
    assert resultado.diferencas == [] and resultado.parecenca == 1.0


def test_aspas_tracos_e_ligaduras_nao_contam():
    assert comparar.chave("“aspas”") == comparar.chave('"aspas"')
    assert comparar.chave("‘um’") == comparar.chave("'um'")
    assert comparar.chave("ﬁrma") == "firma" and comparar.chave("2020–2024") == "2020-2024"
    assert comparar.chave("sus\u00adtentável") == "sustentável"
    assert comparar.chave("Prazo") != comparar.chave("prazo")  # maiúscula conta


def test_acha_o_que_mudou_o_que_saiu_e_o_que_entrou():
    a = _doc([["O prazo de entrega é de 30 dias úteis.", "Texto igual no meio do contrato.",
               "A multa é de 2% ao mês.", "Os pagamentos serão mensais."]])
    b = _doc([["O prazo de entrega é de 45 dias corridos.", "Texto igual no meio do contrato.",
               "Os pagamentos serão mensais.", "Fica eleito o foro da capital."]])
    resultado = _comparar(a, b)
    tipos = [(d.tipo, d.texto_aqui, d.texto_outro) for d in resultado.diferencas]
    assert tipos == [
        (MUDOU, "30 dias úteis.", "45 dias corridos."),  # duas trocas separadas por uma palavra: um item só
        (SO_AQUI, "A multa é de 2% ao mês.", ""),
        (SO_NO_OUTRO, "", "Fica eleito o foro da capital."),
    ]
    assert resultado.contagem() == {MUDOU: 1, SO_AQUI: 1, SO_NO_OUTRO: 1}
    assert 0.5 < resultado.parecenca < 0.9
    # onde fica: a troca está na linha 1 deste documento; o que falta aqui, logo depois de "mensais."
    mudou, _so_aqui, so_outro = resultado.diferencas
    pagina, caixa = mudou.marcas[0]
    assert pagina == 0 and 60 < caixa.y1 < 80 and caixa.x0 > 150
    pagina, tracinho = so_outro.marcas[0]
    assert pagina == 0 and tracinho.width <= 2.5 and 110 < tracinho.y1 < 130
    assert so_outro.pagina_outro == 0 and so_outro.marcas_outro[0][1].width > 100


def test_visto_do_outro_lado():
    a = _doc([["Linha um.", "Só aqui."]])
    b = _doc([["Linha um.", "Só lá."]])
    resultado = _comparar(a, b)
    invertido = resultado.invertido()
    assert [(d.tipo, d.texto_aqui, d.texto_outro) for d in invertido.diferencas] == [(MUDOU, "lá.", "aqui.")]
    a = _doc([["Linha um.", "Linha dois."]])
    b = _doc([["Linha um."]])
    invertido = _comparar(a, b).invertido()
    assert [d.tipo for d in invertido.diferencas] == [SO_NO_OUTRO] and invertido.diferencas[0].texto_outro


def test_paginas_sem_texto():
    a = _doc([["Texto."], []])
    b = _doc([[], ["Texto."]])
    resultado = _comparar(a, b)
    assert resultado.sem_texto_aqui == [1] and resultado.sem_texto_outro == [0]
    assert resultado.diferencas == []


def test_relatorio_em_markdown():
    a = _doc([["O prazo é de 30 dias."], ["Cláusula final."]])
    b = _doc([["O prazo é de 45 dias."], ["Cláusula final.", "Cláusula nova."]])
    texto = comparar.relatorio(_comparar(a, b), "v1.pdf", "v2.pdf")
    assert texto.startswith("# Comparação: “v1.pdf” × “v2.pdf”")
    assert "## Página 1 de “v1.pdf”" in texto and "Em “v1.pdf”: “30”" in texto and "Em “v2.pdf” (pág. 1): “45”" in texto
    assert "**Só em “v2.pdf”** (pág. 2): “Cláusula nova.”" in texto


def test_documento_grande_e_rapido():
    linhas = [f"Linha {n} do documento, com o texto do parágrafo número {n // 5}." for n in range(40)]
    paginas = [[f"Pág. {p}: " + linha for linha in linhas] for p in range(150)]
    a = _doc(paginas)
    for p in (10, 70, 140):  # a versão nova tem três trocas espalhadas
        paginas[p][7] = paginas[p][7].replace("Linha 7 do", "Linha 7 da")
    b = _doc(paginas)
    inicio = time.time()
    resultado = _comparar(a, b)
    duracao = time.time() - inicio
    print(f"150 páginas comparadas em {duracao:.2f}s; {len(resultado.diferencas)} diferença(s)")
    assert duracao < 20
    assert [d.pagina for d in resultado.diferencas] == [10, 70, 140]
    assert all(d.tipo == MUDOU for d in resultado.diferencas)


def test_cancelar():
    a = _doc([["Texto."]] * 5)
    try:
        comparar.palavras(a, cancelado=lambda: True)
    except comparar.ComparacaoCancelada:
        return
    raise AssertionError("deveria ter cancelado")
