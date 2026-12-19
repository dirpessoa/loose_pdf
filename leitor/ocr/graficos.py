"""Elementos gráficos da imagem que ajudam a interpretar a página.

- linhas retas (bordas de tabela, sublinhados, separadores);
- molduras e marcações coloridas (ex.: retângulo vermelho destacando um
  campo num print de tela, marca-texto amarelo).

Tudo com numpy, sem OpenCV. As coordenadas saem em pixels da imagem; o
motor converte para a página.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from leitor.ocr.deteccao import agrupar_corridas, corridas


@dataclass
class Segmento:
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def horizontal(self) -> bool:
        return (self.x1 - self.x0) >= (self.y1 - self.y0)


@dataclass
class Marca:
    """Moldura (só a borda) ou preenchimento colorido."""

    cor: str
    x0: float
    y0: float
    x1: float
    y1: float
    moldura: bool
    clara: bool = True  # preenchimento claro (marca-texto) ou escuro (barra, botão)


NOMES_CORES = (
    (15, "vermelho"),
    (40, "laranja"),
    (70, "amarelo"),
    (165, "verde"),
    (200, "ciano"),
    (255, "azul"),
    (290, "roxo"),
    (335, "rosa"),
    (360, "vermelho"),
)


def nome_da_cor(matiz_graus: float) -> str:
    for limite, nome in NOMES_CORES:
        if matiz_graus < limite:
            return nome
    return "vermelho"


def _segmentos_horizontais(escuro: np.ndarray, comprimento_min: int) -> list[Segmento]:
    linhas, inicio, fim = corridas(escuro)
    longas = (fim - inicio) >= comprimento_min
    linhas, inicio, fim = linhas[longas], inicio[longas], fim[longas]
    if len(linhas) == 0:
        return []
    rotulos = agrupar_corridas(linhas, inicio, fim)
    segmentos = []
    for rotulo in np.unique(rotulos):
        sel = rotulos == rotulo
        y0, y1 = linhas[sel].min(), linhas[sel].max() + 1
        if y1 - y0 > 6:  # grosso demais: é bloco cheio, não linha
            continue
        segmentos.append(Segmento(float(inicio[sel].min()), float(y0), float(fim[sel].max()), float(y1)))
    return segmentos


def _tem_contraste(escuro: np.ndarray, s: Segmento, horizontal: bool) -> bool:
    """Linha de verdade tem fundo claro de pelo menos um lado.

    Evita confundir com faixas entre letras dentro de barras escuras
    (ex.: barra de título azul com texto branco).
    """
    altura, largura = escuro.shape
    x0, x1 = int(s.x0), int(max(s.x0 + 1, s.x1))
    y0, y1 = int(s.y0), int(max(s.y0 + 1, s.y1))
    lados = []
    if horizontal:
        for y in (y0 - 3, y1 + 2):
            if 0 <= y < altura:
                lados.append(escuro[y, x0:x1].mean())
    else:
        for x in (x0 - 3, x1 + 2):
            if 0 <= x < largura:
                lados.append(escuro[y0:y1, x].mean())
    return not lados or min(lados) < 0.5


def segmentos_retos(rgb: np.ndarray) -> list[Segmento]:
    """Linhas horizontais e verticais escuras e compridas."""
    cinza = rgb.mean(axis=2)
    escuro = cinza < 150
    altura, largura = escuro.shape
    minimo_h = max(40, int(largura * 0.04))
    minimo_v = max(30, int(altura * 0.02))
    horizontais = [s for s in _segmentos_horizontais(escuro, minimo_h) if _tem_contraste(escuro, s, True)]
    verticais_t = _segmentos_horizontais(np.ascontiguousarray(escuro.T), minimo_v)
    verticais = [Segmento(s.y0, s.x0, s.y1, s.x1) for s in verticais_t]
    verticais = [s for s in verticais if _tem_contraste(escuro, s, False)]
    return horizontais + verticais


def marcas_coloridas(rgb: np.ndarray) -> list[Marca]:
    """Molduras e preenchimentos de cor forte (fora o preto, branco e cinza)."""
    cor = rgb.astype(np.float32) / 255.0
    maximo = cor.max(axis=2)
    minimo = cor.min(axis=2)
    croma = maximo - minimo
    saturacao = np.where(maximo > 0, croma / np.maximum(maximo, 1e-6), 0)
    colorido = (saturacao > 0.45) & (maximo > 0.35) & (croma > 0.25)
    if colorido.sum() < 50:
        return []
    linhas, inicio, fim = corridas(colorido)
    rotulos = agrupar_corridas(linhas, inicio, fim)
    ordem = np.argsort(rotulos, kind="stable")
    cortes = np.flatnonzero(np.diff(rotulos[ordem])) + 1
    marcas = []
    altura_img, largura_img = colorido.shape
    for grupo in np.split(ordem, cortes):
        pixels = int((fim[grupo] - inicio[grupo]).sum())
        if pixels < 60:
            continue
        y0, y1 = int(linhas[grupo].min()), int(linhas[grupo].max()) + 1
        x0, x1 = int(inicio[grupo].min()), int(fim[grupo].max())
        largura, altura = x1 - x0, y1 - y0
        if largura < 12 or altura < 8:
            continue
        if largura > 0.98 * largura_img and altura > 0.98 * altura_img:
            continue
        ocupacao = pixels / float(largura * altura)
        # bool(...): comparações com números do numpy dão um 'bool do numpy', que o JSON não aceita
        moldura = bool(ocupacao < 0.35 and largura > 20 and altura > 12)
        if moldura:
            # moldura de verdade tem os quatro lados pintados (um link sublinhado não tem)
            regiao = colorido[y0:y1, x0:x1]
            faixa = 4
            lados = (
                regiao[:faixa].any(axis=0).mean(),
                regiao[-faixa:].any(axis=0).mean(),
                regiao[:, :faixa].any(axis=1).mean(),
                regiao[:, -faixa:].any(axis=1).mean(),
            )
            moldura = bool(min(lados) > 0.6)
            if not moldura:
                continue
        elif ocupacao < 0.5:
            continue  # texto colorido ou desenho solto: não é marca
        # matiz médio dos pixels da região
        bloco = cor[y0:y1, x0:x1][colorido[y0:y1, x0:x1]]
        r, g, b = bloco[:, 0].mean(), bloco[:, 1].mean(), bloco[:, 2].mean()
        mx, mn = max(r, g, b), min(r, g, b)
        if mx - mn < 1e-6:
            continue
        if mx == r:
            matiz = (60 * ((g - b) / (mx - mn)) + 360) % 360
        elif mx == g:
            matiz = 60 * ((b - r) / (mx - mn)) + 120
        else:
            matiz = 60 * ((r - g) / (mx - mn)) + 240
        clara = bool((r + g + b) / 3 > 0.62)
        marcas.append(Marca(nome_da_cor(matiz), float(x0), float(y0), float(x1), float(y1), moldura, clara))
    return marcas
