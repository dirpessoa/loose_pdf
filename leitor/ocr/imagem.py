"""Operações de imagem feitas só com numpy (sem OpenCV).

Convenção de coordenadas: o pixel (linha i, coluna j) ocupa o quadrado
[j, j+1) x [i, i+1); o centro dele fica em (j + 0.5, i + 0.5).
"""
from __future__ import annotations

import numpy as np


def _pesos_eixo(n_origem: int, n_destino: int) -> tuple[np.ndarray, np.ndarray]:
    """Índices e pesos para redimensionar um eixo.

    Ampliar usa interpolação linear; reduzir usa a média da área coberta,
    que evita serrilhado em letras pequenas.
    """
    escala = n_origem / n_destino
    if escala <= 1.0:
        x = (np.arange(n_destino) + 0.5) * escala - 0.5
        x = np.clip(x, 0, n_origem - 1)
        x0 = np.floor(x).astype(np.int64)
        x1 = np.minimum(x0 + 1, n_origem - 1)
        p = (x - x0).astype(np.float32)
        return np.stack([x0, x1], 1), np.stack([1 - p, p], 1)
    inicio = np.arange(n_destino) * escala
    fim = inicio + escala
    base = np.floor(inicio).astype(np.int64)
    k = int(np.ceil(escala)) + 1
    indices = base[:, None] + np.arange(k)[None, :]
    cobertura = np.minimum(fim[:, None], indices + 1) - np.maximum(inicio[:, None], indices)
    cobertura = np.clip(cobertura, 0, None)
    indices = np.minimum(indices, n_origem - 1)
    return indices, (cobertura / escala).astype(np.float32)


def redimensionar(img: np.ndarray, altura: int, largura: int) -> np.ndarray:
    """Redimensiona uma imagem (H, W) ou (H, W, C). Devolve float32."""
    img = np.asarray(img, dtype=np.float32)
    altura = max(1, int(altura))
    largura = max(1, int(largura))
    if img.shape[0] != altura:
        iy, py = _pesos_eixo(img.shape[0], altura)
        img = (img[iy] * py.reshape(py.shape + (1,) * (img.ndim - 1))).sum(axis=1)
    if img.shape[1] != largura:
        ix, px = _pesos_eixo(img.shape[1], largura)
        img = (img[:, ix] * px.reshape((1,) + px.shape + (1,) * (img.ndim - 2))).sum(axis=2)
    return img


def amostrar_bilinear(img: np.ndarray, x: np.ndarray, y: np.ndarray, fundo: float = 255.0) -> np.ndarray:
    """Lê a imagem nas posições (x, y) em índices de pixel, com interpolação.

    Posições fora da imagem recebem a cor de fundo (branco).
    """
    img = np.asarray(img, dtype=np.float32)
    altura, largura = img.shape[:2]
    x0 = np.floor(x).astype(np.int64)
    y0 = np.floor(y).astype(np.int64)
    px = (x - x0).astype(np.float32)
    py = (y - y0).astype(np.float32)
    resultado = 0.0
    for dy, wy in ((0, 1 - py), (1, py)):
        for dx, wx in ((0, 1 - px), (1, px)):
            xx = x0 + dx
            yy = y0 + dy
            dentro = (xx >= 0) & (xx < largura) & (yy >= 0) & (yy < altura)
            valor = img[np.clip(yy, 0, altura - 1), np.clip(xx, 0, largura - 1)]
            peso = wx * wy
            if img.ndim == 3:
                valor = np.where(dentro[..., None], valor, fundo)
                peso = peso[..., None]
            else:
                valor = np.where(dentro, valor, fundo)
            resultado = resultado + valor * peso
    return resultado


def recortar_quadrilatero(img: np.ndarray, quad: np.ndarray, largura: int, altura: int) -> np.ndarray:
    """Recorta e endireita o quadrilátero (sup. esq., sup. dir., inf. dir., inf. esq.).

    O resultado tem `largura` x `altura` pixels, com a linha de texto na horizontal.
    """
    quad = np.asarray(quad, dtype=np.float64)
    sup_esq, sup_dir, _, inf_esq = quad
    eixo_x = sup_dir - sup_esq
    eixo_y = inf_esq - sup_esq
    u = (np.arange(largura) + 0.5) / largura
    v = (np.arange(altura) + 0.5) / altura
    x = sup_esq[0] + u[None, :] * eixo_x[0] + v[:, None] * eixo_y[0] - 0.5
    y = sup_esq[1] + u[None, :] * eixo_x[1] + v[:, None] * eixo_y[1] - 0.5
    return amostrar_bilinear(img, x, y)
