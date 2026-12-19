"""Camada de texto invisível ("tornar pesquisável").

O texto reconhecido é escrito de forma invisível (modo de pintura 3) exatamente
sobre as palavras da imagem. A página continua com a mesma aparência, mas o
texto passa a poder ser buscado, selecionado e copiado, aqui e em qualquer
outro leitor de PDF.

Como é escrito:
- cada linha vira UM objeto de texto do PDF, com um tamanho de letra só;
- o começo de cada palavra é posto no lugar exato com ajustes do operador TJ;
- entre as palavras vai um espaço de verdade.
Assim os leitores juntam a linha inteira e separam as palavras certo (testes
mostraram que escrever palavra por palavra, em objetos separados, faz alguns
leitores partirem a linha).

Usa a fonte Helvetica padrão do PDF, com a codificação WinAnsi (não precisa
embutir arquivo de fonte). Ela tem todas as letras do português e também
aspas curvas, travessões, euro etc.; símbolos fora dela viram equivalentes simples.
"""
from __future__ import annotations

import math
import unicodedata

import pymupdf

from leitor.ocr.resultado import ResultadoPagina

FONTE = "helv"
ALTURA_POR_PONTO = 1.374  # ascendente (1.075) + descendente (0.299) da Helvetica
DESCENDENTE = 0.299

TROCAS = {
    "‒": "-", "―": "-", "−": "-", "‐": "-", "‑": "-", "‟": '"', "‛": "'",
    "‣": "-", "◦": "-", "▪": "-", "●": "-", "■": "-", "→": "->", "←": "<-",
    "≤": "<=", "≥": ">=", "≠": "!=", "✓": "v", "✔": "v", "ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff",
}


def codificar(texto: str) -> bytes:
    """Texto -> bytes na codificação WinAnsi (cp1252) da fonte padrão."""
    saida = bytearray()
    for caractere in unicodedata.normalize("NFC", texto):
        try:
            codigo = caractere.encode("cp1252")
        except UnicodeEncodeError:
            troca = TROCAS.get(caractere)
            if troca is None:
                decomposto = unicodedata.normalize("NFKD", caractere)
                troca = "".join(c for c in decomposto if not unicodedata.combining(c)) or "?"
            codigo = troca.encode("cp1252", errors="replace")
        if codigo and codigo[0] < 32:
            codigo = b" "
        saida += codigo
    return bytes(saida)


def texto_latin1(texto: str) -> str:
    """Como o texto fica depois de passar pela codificação da fonte (para medir e conferir)."""
    return codificar(texto).decode("cp1252", errors="replace")


def pagina_tem_texto(pagina: pymupdf.Page, minimo: int = 20) -> bool:
    """A página já tem texto de verdade (não é só imagem)?"""
    return len(pagina.get_text("text").strip()) >= minimo


def _angulo_da_linha(quad) -> float:
    """Direção da escrita em graus; quase reto (menos de 1°) vira reto de vez."""
    (x0, y0), (x1, y1), _, _ = quad
    angulo = math.degrees(math.atan2(y1 - y0, x1 - x0))
    reto = round(angulo / 90.0) * 90.0
    return reto if abs(angulo - reto) < 1.0 else angulo


def _numero(valor: float) -> str:
    texto = f"{valor:.3f}".rstrip("0").rstrip(".")
    return texto if texto not in ("-0", "") else "0"


_METRICA = None


def _largura(texto: str, tamanho: float) -> float:
    """Largura do texto na Helvetica.

    Usa pymupdf.Font, que dá as mesmas larguras que o MuPDF usa ao desenhar.
    (pymupdf.get_text_length erra nas letras acentuadas: mede "ó" como estreito.)
    """
    global _METRICA
    if _METRICA is None:
        _METRICA = pymupdf.Font(FONTE)
    return _METRICA.text_length(texto, fontsize=tamanho)


def operadores_da_linha(linha, origem_x: float, origem_y: float, altura_pagina: float) -> tuple[str, int]:
    """Operadores PDF (dentro de BT/ET) que escrevem a linha. Devolve (texto, nº de palavras)."""
    if not linha.palavras:
        return "", 0
    angulo = _angulo_da_linha(linha.quad)
    rad = math.radians(angulo)
    direcao = (math.cos(rad), math.sin(rad))
    cima = (direcao[1], -direcao[0])  # perpendicular, para o alto das letras
    (sx0, sy0), (sx1, sy1), (ix1, iy1), (ix0, iy0) = linha.quad
    altura = (math.hypot(sx0 - ix0, sy0 - iy0) + math.hypot(sx1 - ix1, sy1 - iy1)) / 2
    if altura < 0.5:
        return "", 0
    base = ((ix0 + ix1) / 2, (iy0 + iy1) / 2)  # meio da borda de baixo da linha
    tamanho = altura / ALTURA_POR_PONTO
    subir = DESCENDENTE * tamanho

    def projetar(x: float, y: float) -> float:
        return (x - base[0]) * direcao[0] + (y - base[1]) * direcao[1]

    trechos = []
    for palavra in linha.palavras:
        codigo = codificar(palavra.texto.strip())
        if not codigo.strip():
            continue
        _, _, (dx, dy), (ex, ey) = palavra.quad
        inicio, fim = sorted((projetar(ex, ey), projetar(dx, dy)))
        if fim - inicio >= 0.5:
            trechos.append((inicio, fim, codigo))
    if not trechos:
        return "", 0
    trechos.sort(key=lambda t: t[0])
    naturais = [_largura(c.decode("cp1252", errors="replace"), tamanho) for _, _, c in trechos]
    ocupado = sum(fim - inicio for inicio, fim, _ in trechos)
    escala = ocupado / sum(naturais) if sum(naturais) > 0 else 1.0
    escala = min(3.0, max(0.3, escala))  # esticamento horizontal (Tz), um só para a linha

    # ponto de partida, em coordenadas do PDF (origem embaixo, y para cima)
    px = base[0] + trechos[0][0] * direcao[0] + subir * cima[0]
    py = base[1] + trechos[0][0] * direcao[1] + subir * cima[1]
    x_pdf = px + origem_x
    y_pdf = altura_pagina - py - origem_y
    c, s = math.cos(-rad), math.sin(-rad)  # no PDF o y cresce para cima: o giro inverte

    partes = []
    caneta = trechos[0][0]
    largura_espaco = _largura(" ", tamanho)
    for k, (inicio, _fim, codigo) in enumerate(trechos):
        if k > 0:
            deslocar = inicio - caneta
            partes.append(_numero(-deslocar * 1000.0 / (tamanho * escala)))
        ultimo = k == len(trechos) - 1
        conteudo = codigo if ultimo else codigo + b" "
        partes.append("<" + conteudo.hex() + ">")
        caneta = inicio + (naturais[k] + (0 if ultimo else largura_espaco)) * escala
    operadores = (
        f"/{FONTE} {_numero(tamanho)} Tf {_numero(escala * 100)} Tz\n"
        f"{_numero(c)} {_numero(s)} {_numero(-s)} {_numero(c)} {_numero(x_pdf)} {_numero(y_pdf)} Tm\n"
        f"[{' '.join(partes)}] TJ\n"
    )
    return operadores, len(trechos)


def inserir_camada(pagina: pymupdf.Page, resultado: ResultadoPagina) -> int:
    """Insere as palavras como texto invisível. Devolve quantas foram inseridas."""
    origem = pagina.cropbox_position
    altura_pagina = pagina.mediabox_size.y
    linhas = []
    total = 0
    for linha in resultado.linhas:
        operadores, n = operadores_da_linha(linha, origem.x, origem.y, altura_pagina)
        if n:
            linhas.append(operadores)
            total += n
    if not total:
        return 0
    pagina.insert_font(fontname=FONTE)  # registra /helv nos recursos da página
    conteudo = "q\nBT\n3 Tr 0 Tc 0 Tw 0 Ts\n" + "".join(linhas) + "ET\nQ\n"
    forma = pagina.new_shape()
    forma.totalcont = conteudo  # o Shape cuida de anexar o conteúdo à página com segurança
    forma.commit()
    return total
