"""Página de sumário feita a partir dos marcadores.

Cada marcador vira uma linha (com recuo conforme o nível), pontilhado e o
número da página. A linha inteira é um link: clicar nela, aqui ou em outro
leitor de PDF, leva ao ponto marcado. O texto da página é texto de verdade
(dá para buscar e copiar).

As páginas de sumário levam uma marca própria (uma chave a mais na página,
que os outros leitores ignoram), para o programa achá-las depois e poder
excluí-las ou trocá-las por um sumário novo. As feitas pelas versões 0.4.0 e
0.4.1, que ainda não tinham a marca, são reconhecidas pelo jeito delas.
"""
from __future__ import annotations

from typing import Sequence

import pymupdf

from leitor.marcadores import Marcador
from leitor.idioma import tr  # noqa: E402

MARGEM_ESQ = 60.0
MARGEM_DIR = 60.0
MARGEM_TOPO = 72.0
MARGEM_PE = 60.0
RECUO = 16.0
COLUNA_NUMERO = 34.0  # espaço do número da página, à direita
MAX_LINHAS_POR_ITEM = 3

# chave gravada em cada página de sumário feita pelo programa (o nome antigo fica: ela já está em PDFs salvos)
MARCA = "SuperPDFReaderSumario"

_FONTE = {False: "helv", True: "hebo"}
_MEDIDA = {False: pymupdf.Font("helv"), True: pymupdf.Font("hebo")}
_FONTES_DO_SUMARIO = {"Helvetica", "Helvetica-Bold"}


def _tamanho(nivel: int) -> float:
    return 11.0 if nivel == 1 else 10.0


def _texto_seguro(texto: str) -> str:
    """As fontes padrão do PDF só têm o alfabeto latino comum: o resto vira '?'."""
    return texto.encode("cp1252", "replace").decode("cp1252")


def _quebrar(texto: str, largura: float, negrito: bool, tamanho: float) -> list[str]:
    fonte = _MEDIDA[negrito]
    linhas: list[str] = []
    atual = ""
    for palavra in texto.split():
        tentativa = f"{atual} {palavra}".strip()
        if fonte.text_length(tentativa, tamanho) <= largura or not atual:
            atual = tentativa
        else:
            linhas.append(atual)
            atual = palavra
    if atual:
        linhas.append(atual)
    if len(linhas) > MAX_LINHAS_POR_ITEM:
        linhas = linhas[:MAX_LINHAS_POR_ITEM]
        ultima = linhas[-1]
        while ultima and fonte.text_length(ultima + "…", tamanho) > largura:
            ultima = ultima[:-1]
        linhas[-1] = ultima.rstrip() + "…"
    return linhas


def _layout(itens: Sequence[Marcador], largura: float, altura: float, titulo: str):
    """Distribui os itens pelas páginas: [(página, item, linhas, y da primeira linha)]."""
    distribuicao = []
    pagina = 0
    y = MARGEM_TOPO + 40  # espaço do título na primeira página
    for item in itens:
        nivel = max(1, item.nivel)
        tamanho = _tamanho(nivel)
        recuo = RECUO * (min(nivel, 6) - 1)
        largura_texto = largura - MARGEM_ESQ - MARGEM_DIR - recuo - COLUNA_NUMERO - 12
        linhas = _quebrar(_texto_seguro(item.titulo), largura_texto, nivel == 1, tamanho)
        entrelinha = tamanho * 1.45
        espaco_antes = 6.0 if nivel == 1 else 0.0
        altura_item = espaco_antes + entrelinha * len(linhas)
        if y + altura_item > altura - MARGEM_PE:
            pagina += 1
            y = MARGEM_TOPO
        y += espaco_antes
        distribuicao.append((pagina, item, linhas, y))
        y += entrelinha * len(linhas)
    return distribuicao, pagina + 1


def inserir(doc: pymupdf.Document, marcadores: Sequence[Marcador], posicao: int, titulo: str = tr("Sumário")) -> int:
    """Insere as páginas de sumário antes da página `posicao`. Devolve quantas páginas criou."""
    itens = [m for m in marcadores if m.tem_destino and m.pagina < doc.page_count]
    if not itens:
        raise ValueError(tr("Não há marcadores com destino para montar o sumário."))
    posicao = max(0, min(posicao, doc.page_count))
    referencia = doc[min(posicao, doc.page_count - 1)].rect
    largura, altura = max(referencia.width, 420.0), max(referencia.height, 560.0)
    if largura > altura:  # página deitada: o sumário sai em pé, do mesmo tamanho
        largura, altura = altura, largura
    distribuicao, quantas = _layout(itens, largura, altura, titulo)

    for k in range(quantas):
        doc.new_page(pno=posicao + k, width=largura, height=altura)
    # páginas pegas depois de criar todas (criar uma página invalida as anteriores no PyMuPDF)
    paginas = [doc[posicao + k] for k in range(quantas)]
    for pagina in paginas:
        doc.xref_set_key(pagina.xref, MARCA, "true")
    primeira = paginas[0]
    primeira.insert_text((MARGEM_ESQ, MARGEM_TOPO), _texto_seguro(titulo), fontname="hebo", fontsize=18)

    ponto_final = _MEDIDA[False].text_length(". ", 10)
    for numero_pagina, item, linhas, y in distribuicao:
        pagina = paginas[numero_pagina]
        nivel = max(1, item.nivel)
        negrito = nivel == 1
        tamanho = _tamanho(nivel)
        entrelinha = tamanho * 1.45
        x = MARGEM_ESQ + RECUO * (min(nivel, 6) - 1)
        destino = item.pagina + quantas if item.pagina >= posicao else item.pagina
        for k, linha in enumerate(linhas):
            base = y + entrelinha * k + tamanho
            pagina.insert_text((x, base), linha, fontname=_FONTE[negrito], fontsize=tamanho)
        # pontilhado e número na última linha
        base = y + entrelinha * (len(linhas) - 1) + tamanho
        fim_texto = x + _MEDIDA[negrito].text_length(linhas[-1], tamanho) + 4
        numero = str(destino + 1)
        largura_numero = _MEDIDA[negrito].text_length(numero, tamanho)
        x_numero = largura - MARGEM_DIR - largura_numero
        pontos = int((x_numero - 4 - fim_texto) / ponto_final)
        if pontos > 1:
            pagina.insert_text((fim_texto, base), ". " * pontos, fontname="helv", fontsize=10, color=(0.45, 0.45, 0.45))
        pagina.insert_text((x_numero, base), numero, fontname=_FONTE[negrito], fontsize=tamanho)
        # a linha inteira é um link para o ponto marcado
        area = pymupdf.Rect(x, y, largura - MARGEM_DIR, y + entrelinha * len(linhas))
        link = {"kind": pymupdf.LINK_GOTO, "from": area, "page": destino, "zoom": 0}
        if item.ponto is not None:
            link["to"] = pymupdf.Point(item.ponto)  # nos links, o ponto vai sem giro
        pagina.insert_link(link)
    return quantas


# ------------------------------------------------- achar as páginas de sumário


def _parece_sumario_antigo(pagina: pymupdf.Page) -> bool:
    """Página de sumário das versões 0.4.0 e 0.4.1 (sem a marca).

    Só links internos criados pelo PyMuPDF, nenhuma imagem, só as fontes padrão
    Helvetica e todas as linhas de texto dentro dos links (menos o título).
    """
    links = pagina.get_links()
    if not links or any(l.get("kind") != pymupdf.LINK_GOTO or not str(l.get("id", "")).startswith("fitz-") for l in links):
        return False
    areas = [pymupdf.Rect(l["from"]) * pagina.derotation_matrix for l in links]  # o texto vem sem giro
    linhas = dentro = 0
    for bloco in pagina.get_text("dict")["blocks"]:
        if bloco.get("type", 0) != 0:
            return False  # imagem
        for linha in bloco.get("lines", []):
            spans = [s for s in linha.get("spans", []) if s.get("text", "").strip()]
            if not spans:
                continue
            if any(s.get("font", "") not in _FONTES_DO_SUMARIO for s in spans):
                return False
            linhas += 1
            x0, y0, x1, y1 = linha["bbox"]
            centro = pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2)
            if any(area.contains(centro) for area in areas):
                dentro += 1
    return linhas > 0 and dentro >= linhas - 1


def e_pagina_de_sumario(doc: pymupdf.Document, indice: int) -> bool:
    """A página é de sumário feito pelo programa?"""
    xref = doc.page_xref(indice)
    if doc.xref_get_key(xref, MARCA)[0] != "null":
        return True
    # sem a marca: só abre a página se ela tiver links (ou outras anotações)
    return doc.xref_get_key(xref, "Annots")[0] != "null" and _parece_sumario_antigo(doc[indice])


def paginas(doc: pymupdf.Document) -> list[int]:
    """Páginas de sumário feitas pelo programa (0 = primeira)."""
    return [i for i in range(doc.page_count) if e_pagina_de_sumario(doc, i)]
