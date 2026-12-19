"""Seleção de texto: acha as palavras entre dois pontos, na ordem de leitura.

Funciona como nos leitores de PDF comuns: clicar no começo e arrastar até o fim
seleciona tudo o que está entre os dois pontos, atravessando as linhas.
Todas as coordenadas aqui são da página sem rotação (as mesmas do PyMuPDF).
"""

from __future__ import annotations

from typing import Sequence

import pymupdf

Palavra = tuple  # (x0, y0, x1, y1, texto, bloco, linha, numero)


def _distancia(palavra: Palavra, ponto: pymupdf.Point) -> float:
    """Distância do ponto até a caixa da palavra. A distância vertical pesa mais,
    para preferir palavras da mesma linha."""
    x0, y0, x1, y1 = palavra[:4]
    dx = max(x0 - ponto.x, 0.0, ponto.x - x1)
    dy = max(y0 - ponto.y, 0.0, ponto.y - y1)
    return dx + 3.0 * dy


def indice_mais_proximo(palavras: Sequence[Palavra], ponto: pymupdf.Point) -> int | None:
    if not palavras:
        return None
    return min(range(len(palavras)), key=lambda i: _distancia(palavras[i], ponto))


def palavras_entre(palavras: Sequence[Palavra], inicio: pymupdf.Point, fim: pymupdf.Point) -> list[Palavra]:
    """Palavras desde a mais próxima de `inicio` até a mais próxima de `fim`."""
    a = indice_mais_proximo(palavras, inicio)
    b = indice_mais_proximo(palavras, fim)
    if a is None or b is None:
        return []
    if a > b:
        a, b = b, a
    return list(palavras[a : b + 1])


def retangulos_por_linha(palavras: Sequence[Palavra]) -> list[pymupdf.Rect]:
    """Junta as palavras de cada linha num retângulo só (bom para destacar e desenhar)."""
    linhas: dict[tuple, pymupdf.Rect] = {}
    for p in palavras:
        chave = (p[5], p[6])
        caixa = pymupdf.Rect(p[:4])
        if chave in linhas:
            linhas[chave] |= caixa
        else:
            linhas[chave] = caixa
    return list(linhas.values())


def texto(palavras: Sequence[Palavra]) -> str:
    """Texto das palavras: espaço entre palavras, quebra entre linhas."""
    partes: list[str] = []
    linha_anterior = None
    for p in palavras:
        chave = (p[5], p[6])
        if linha_anterior is not None:
            partes.append(" " if chave == linha_anterior else "\n")
        partes.append(p[4])
        linha_anterior = chave
    return "".join(partes)
