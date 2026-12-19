"""Detecção das linhas de texto (modelo DB do PP-OCR).

O modelo devolve um "mapa de probabilidade de texto". Aqui esse mapa vira
retângulos (um por linha ou trecho de linha), sem usar OpenCV:

1. limiar: pixels com probabilidade alta viram 1;
2. regiões ligadas: agrupamos os pixels vizinhos (por "corridas" de pixels);
3. retângulo mínimo de cada região (pode ficar levemente inclinado);
4. nota da região (média da probabilidade) e expansão da caixa, como no PP-OCR.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

MEDIA = np.array([0.485, 0.456, 0.406], np.float32)
DESVIO = np.array([0.229, 0.224, 0.225], np.float32)


@dataclass(frozen=True)
class ParametrosDeteccao:
    limiar: float = 0.2
    limiar_caixa: float = 0.45
    expansao: float = 1.4
    max_regioes: int = 3000
    lado_minimo: float = 3.0


def preparar_imagem(rgb: np.ndarray) -> np.ndarray:
    """Imagem RGB (H, W, 3) -> tensor (1, 3, H', W'), com H' e W' múltiplos de 32.

    A sobra é preenchida de branco. O modelo foi treinado com imagens BGR.
    """
    altura, largura = rgb.shape[:2]
    altura32 = max(32, int(math.ceil(altura / 32)) * 32)
    largura32 = max(32, int(math.ceil(largura / 32)) * 32)
    tela = np.full((altura32, largura32, 3), 255, np.uint8)
    tela[:altura, :largura] = rgb
    bgr = tela[..., ::-1].astype(np.float32) * (1.0 / 255.0)
    tensor = (bgr - MEDIA) / DESVIO
    return np.ascontiguousarray(tensor.transpose(2, 0, 1)[None])


# ----------------------------------------------------------------- regiões


def corridas(binario: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Trechos horizontais contínuos de pixels 1: (linha, coluna inicial, coluna final exclusiva)."""
    altura, largura = binario.shape
    borda = np.zeros((altura, largura + 2), np.int8)
    borda[:, 1:-1] = binario
    diferenca = np.diff(borda, axis=1)
    linhas, inicio = np.nonzero(diferenca == 1)
    _, fim = np.nonzero(diferenca == -1)
    return linhas, inicio, fim


def agrupar_corridas(linhas: np.ndarray, inicio: np.ndarray, fim: np.ndarray) -> np.ndarray:
    """Rótulo de região para cada corrida (vizinhança de 8 pixels)."""
    total = len(linhas)
    pai = list(range(total))

    def raiz(i: int) -> int:
        while pai[i] != i:
            pai[i] = pai[pai[i]]
            i = pai[i]
        return i

    if total == 0:
        return np.zeros(0, np.int64)
    valores, primeiros = np.unique(linhas, return_index=True)
    ultimos = np.append(primeiros[1:], total)
    faixa = {int(v): (int(a), int(b)) for v, a, b in zip(valores, primeiros, ultimos)}
    ini = inicio.tolist()
    fi = fim.tolist()
    for linha, (a, b) in faixa.items():
        anterior = faixa.get(linha - 1)
        if anterior is None:
            continue
        i, fim_i = anterior
        j = a
        while i < fim_i and j < b:
            if ini[j] <= fi[i] and ini[i] <= fi[j]:
                ri, rj = raiz(i), raiz(j)
                if ri != rj:
                    pai[max(ri, rj)] = min(ri, rj)
            if fi[i] < fi[j]:
                i += 1
            else:
                j += 1
    return np.fromiter((raiz(i) for i in range(total)), np.int64, total)


# ------------------------------------------------------------- geometria


def _envoltoria(pontos: np.ndarray) -> np.ndarray:
    """Envoltória convexa (cadeia monótona), no sentido anti-horário."""
    pts = np.unique(pontos, axis=0)
    if len(pts) <= 2:
        return pts
    lista = [tuple(p) for p in pts.tolist()]

    def cruz(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    baixo: list = []
    for p in lista:
        while len(baixo) >= 2 and cruz(baixo[-2], baixo[-1], p) <= 0:
            baixo.pop()
        baixo.append(p)
    cima: list = []
    for p in reversed(lista):
        while len(cima) >= 2 and cruz(cima[-2], cima[-1], p) <= 0:
            cima.pop()
        cima.append(p)
    return np.array(baixo[:-1] + cima[:-1], dtype=np.float64)


@dataclass
class Caixa:
    """Retângulo (talvez inclinado): centro, eixo do texto, largura e altura."""

    centro: np.ndarray
    eixo: np.ndarray  # vetor unitário na direção da escrita (mais próximo de +x)
    largura: float
    altura: float
    nota: float = 0.0

    @property
    def normal(self) -> np.ndarray:
        # perpendicular "para baixo" (coordenadas de imagem: y cresce para baixo)
        return np.array([-self.eixo[1], self.eixo[0]])

    def quad(self) -> np.ndarray:
        """Cantos na ordem: sup. esq., sup. dir., inf. dir., inf. esq."""
        meia_l = self.eixo * (self.largura / 2)
        meia_a = self.normal * (self.altura / 2)
        c = self.centro
        return np.array([c - meia_l - meia_a, c + meia_l - meia_a, c + meia_l + meia_a, c - meia_l + meia_a])

    @property
    def angulo(self) -> float:
        """Inclinação da escrita em graus (positivo = descendo para a direita)."""
        return math.degrees(math.atan2(self.eixo[1], self.eixo[0]))

    def escalada(self, fator: float) -> "Caixa":
        return Caixa(self.centro * fator, self.eixo.copy(), self.largura * fator, self.altura * fator, self.nota)


def retangulo_minimo(pontos: np.ndarray) -> Caixa:
    """Menor retângulo que contém os pontos (pinças rotativas sobre a envoltória)."""
    casca = _envoltoria(pontos)
    if len(casca) < 3:
        x0, y0 = pontos.min(axis=0)
        x1, y1 = pontos.max(axis=0)
        return Caixa(np.array([(x0 + x1) / 2, (y0 + y1) / 2]), np.array([1.0, 0.0]), float(x1 - x0), float(y1 - y0))
    melhor = None
    for i in range(len(casca)):
        aresta = casca[(i + 1) % len(casca)] - casca[i]
        comprimento = math.hypot(aresta[0], aresta[1])
        if comprimento < 1e-9:
            continue
        u = aresta / comprimento
        v = np.array([-u[1], u[0]])
        pu = casca @ u
        pv = casca @ v
        area = (pu.max() - pu.min()) * (pv.max() - pv.min())
        if melhor is None or area < melhor[0]:
            melhor = (area, u, v, pu.min(), pu.max(), pv.min(), pv.max())
    _, u, v, u0, u1, v0, v1 = melhor
    centro = u * (u0 + u1) / 2 + v * (v0 + v1) / 2
    lu, lv = u1 - u0, v1 - v0
    # escolhe, entre os 4 sentidos dos lados, o mais próximo da direita (+x)
    candidatos = [(u, lu, lv), (-u, lu, lv), (v, lv, lu), (-v, lv, lu)]
    eixo, largura, altura = max(candidatos, key=lambda c: c[0][0])
    return Caixa(centro, eixo.astype(np.float64), float(largura), float(altura))


def _nota_media(prob: np.ndarray, caixa: Caixa) -> float:
    """Média da probabilidade dentro do retângulo (como o box_score_fast do PP-OCR)."""
    quad = caixa.quad()
    altura, largura = prob.shape
    x0 = int(np.clip(np.floor(quad[:, 0].min()), 0, largura - 1))
    x1 = int(np.clip(np.ceil(quad[:, 0].max()), 0, largura - 1))
    y0 = int(np.clip(np.floor(quad[:, 1].min()), 0, altura - 1))
    y1 = int(np.clip(np.ceil(quad[:, 1].max()), 0, altura - 1))
    sub = prob[y0 : y1 + 1, x0 : x1 + 1]
    ys, xs = np.mgrid[y0 : y1 + 1, x0 : x1 + 1]
    px = xs + 0.5
    py = ys + 0.5
    dentro = np.ones(sub.shape, bool)
    for i in range(4):
        a = quad[i]
        b = quad[(i + 1) % 4]
        dentro &= (b[0] - a[0]) * (py - a[1]) - (b[1] - a[1]) * (px - a[0]) >= -0.5
    if not dentro.any():
        return float(sub.mean()) if sub.size else 0.0
    return float(sub[dentro].mean())


def caixas_do_mapa(prob: np.ndarray, parametros: ParametrosDeteccao = ParametrosDeteccao()) -> list[Caixa]:
    """Converte o mapa de probabilidade em caixas de texto (coordenadas do mapa)."""
    binario = prob > parametros.limiar
    linhas, inicio, fim = corridas(binario)
    if len(linhas) == 0:
        return []
    rotulos = agrupar_corridas(linhas, inicio, fim)
    ordem = np.argsort(rotulos, kind="stable")
    rotulos_ord = rotulos[ordem]
    cortes = np.flatnonzero(np.diff(rotulos_ord)) + 1
    grupos = np.split(ordem, cortes)
    # regiões maiores primeiro, limitadas ao máximo de candidatos
    tamanhos = [int((fim[g] - inicio[g]).sum()) for g in grupos]
    ordem_grupos = sorted(range(len(grupos)), key=lambda k: -tamanhos[k])[: parametros.max_regioes]
    caixas: list[Caixa] = []
    for k in ordem_grupos:
        g = grupos[k]
        if tamanhos[k] < 4:
            continue
        lin = linhas[g]
        ini = inicio[g]
        fi = fim[g]
        # extremos de cada linha bastam para a envoltória
        ordem_l = np.argsort(lin, kind="stable")
        lin, ini, fi = lin[ordem_l], ini[ordem_l], fi[ordem_l]
        trocas = np.flatnonzero(np.diff(lin)) + 1
        lin_u = lin[np.r_[0, trocas]]
        esq = np.minimum.reduceat(ini, np.r_[0, trocas])
        dir_ = np.maximum.reduceat(fi, np.r_[0, trocas])
        pontos = np.concatenate(
            [
                np.stack([esq, lin_u], 1),
                np.stack([dir_, lin_u], 1),
                np.stack([esq, lin_u + 1], 1),
                np.stack([dir_, lin_u + 1], 1),
            ]
        ).astype(np.float64)
        caixa = retangulo_minimo(pontos)
        if min(caixa.largura, caixa.altura) < parametros.lado_minimo:
            continue
        nota = _nota_media(prob, caixa)
        if nota < parametros.limiar_caixa:
            continue
        area = caixa.largura * caixa.altura
        perimetro = 2 * (caixa.largura + caixa.altura)
        d = area * parametros.expansao / perimetro
        caixa = Caixa(caixa.centro, caixa.eixo, caixa.largura + 2 * d, caixa.altura + 2 * d, nota)
        if min(caixa.largura, caixa.altura) < parametros.lado_minimo + 2:
            continue
        caixas.append(caixa)
    return caixas
