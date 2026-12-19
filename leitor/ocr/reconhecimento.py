"""Reconhecimento do texto de cada linha (modelo CTC do PP-OCR).

Cada recorte de linha é redimensionado para 48 pixels de altura. O modelo
devolve, para cada fatia vertical da imagem, a chance de cada caractere.
A decodificação "CTC" junta as fatias: remove repetições e o símbolo vazio.
A posição de cada fatia também diz onde cada letra está, o que permite
calcular a caixa de cada palavra.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np

from leitor.ocr.imagem import redimensionar

ALTURA = 48
LARGURA_MIN = 320
LARGURA_MAX = 3200


def carregar_dicionario(caminho: Path) -> list[str]:
    """Lista de símbolos: [vazio] + caracteres do arquivo + [espaço]."""
    return dicionario_de_texto(Path(caminho).read_text(encoding="utf-8"))


def dicionario_de_texto(texto: str) -> list[str]:
    """Lista de símbolos a partir do conteúdo do arquivo de dicionário."""
    caracteres = texto.split("\n")
    if caracteres and caracteres[-1] == "":
        caracteres.pop()
    caracteres = [c.rstrip("\r") for c in caracteres]
    return ["\0"] + caracteres + [" "]


@dataclass
class Letra:
    caractere: str
    confianca: float
    x: float  # centro aproximado, em pixels do recorte original


@dataclass
class TextoLinha:
    texto: str
    confianca: float
    letras: list[Letra] = field(default_factory=list)
    largura_recorte: float = 0.0


def ajustar_altura(recorte: np.ndarray) -> np.ndarray:
    """Redimensiona o recorte (H, W, 3) para 48 px de altura, mantendo a proporção."""
    altura, largura = recorte.shape[:2]
    nova_largura = int(np.ceil(ALTURA * largura / max(1, altura)))
    nova_largura = int(np.clip(nova_largura, 8, LARGURA_MAX))
    return redimensionar(recorte, ALTURA, nova_largura)


MULTIPLO_LARGURA = 64  # larguras arredondadas: poucas formas diferentes (a placa de vídeo agradece)


def preparar_lote(imagens: list[np.ndarray]) -> tuple[np.ndarray, list[int]]:
    """Monta o tensor (N, 3, 48, L). As imagens já devem ter 48 px de altura.

    L é a maior largura do lote, arredondada para cima em múltiplos de 64.
    """
    larguras = [img.shape[1] for img in imagens]
    largura_lote = int(min(LARGURA_MAX, max(LARGURA_MIN, max(larguras))))
    largura_lote = min(LARGURA_MAX, -(-largura_lote // MULTIPLO_LARGURA) * MULTIPLO_LARGURA)
    tensor = np.zeros((len(imagens), 3, ALTURA, largura_lote), np.float32)
    for i, img in enumerate(imagens):
        bgr = img[:, : largura_lote, ::-1] * (1.0 / 255.0)
        normal = (bgr - 0.5) / 0.5
        tensor[i, :, :, : normal.shape[1]] = normal.transpose(2, 0, 1)
    return tensor, larguras


def decodificar(
    probabilidades: np.ndarray,
    larguras: list[int],
    larguras_originais: list[float],
    caracteres: list[str],
    largura_lote: Optional[int] = None,
) -> list[TextoLinha]:
    """Decodificação CTC gulosa, com a posição de cada letra no recorte original.

    `largura_lote` é a largura do tensor que entrou no modelo (com o preenchimento).
    """
    n, passos, _ = probabilidades.shape
    indices = probabilidades.argmax(axis=2)
    confiancas = probabilidades.max(axis=2)
    if largura_lote is None:
        largura_lote = max(LARGURA_MIN, max(larguras)) if larguras else LARGURA_MIN
        largura_lote = min(largura_lote, LARGURA_MAX)
    passo = largura_lote / passos
    resultados = []
    for i in range(n):
        idx = indices[i]
        manter = idx != 0
        manter[1:] &= idx[1:] != idx[:-1]
        posicoes = np.flatnonzero(manter)
        escala = larguras_originais[i] / max(1, larguras[i])
        letras = [
            Letra(caracteres[int(idx[t])] if int(idx[t]) < len(caracteres) else "", float(confiancas[i, t]), (t + 0.5) * passo * escala)
            for t in posicoes
        ]
        texto = "".join(letra.caractere for letra in letras)
        confianca = float(np.mean([letra.confianca for letra in letras])) if letras else 0.0
        resultados.append(TextoLinha(texto, confianca, letras, float(larguras_originais[i])))
    return resultados


def palavras_da_linha(linha: TextoLinha) -> list[tuple[str, float, float, float]]:
    """Divide a linha em palavras: (texto, confiança, x inicial, x final) no recorte.

    O início e o fim de cada palavra são estimados pela distância média
    entre letras vizinhas (o modelo só indica o centro de cada letra).
    """
    letras = linha.letras
    if not letras:
        return []
    centros = np.array([letra.x for letra in letras])
    if len(centros) >= 2:
        avanco = float(np.median(np.diff(centros)))
    else:
        avanco = linha.largura_recorte / 2
    avanco = max(avanco, 1.0)
    palavras = []
    atual: list[Letra] = []

    def fechar():
        if not atual:
            return
        texto = "".join(letra.caractere for letra in atual)
        conf = float(np.mean([letra.confianca for letra in atual]))
        # fatores medidos em páginas de teste (o pico do CTC fica um pouco à direita do centro)
        inicio = max(0.0, atual[0].x - avanco * 0.7)
        fim = min(linha.largura_recorte, atual[-1].x + avanco * 0.5)
        palavras.append((texto, conf, inicio, fim))

    for letra in letras:
        if letra.caractere.isspace():
            fechar()
            atual = []
        else:
            atual.append(letra)
    fechar()
    return palavras
