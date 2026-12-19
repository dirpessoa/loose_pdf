"""Arquivos dos modelos de OCR e conferência de integridade.

Os modelos vêm junto com o programa, na pasta "modelos". Antes de usar,
o programa confere a impressão digital (SHA-256) de cada arquivo. Se algum
arquivo foi trocado ou corrompido, o OCR não é carregado.

Origem: PP-OCRv6 (PaddleOCR, licença Apache 2.0), convertidos para ONNX
pelo projeto OnnxOCR (pacote "onnxocr" 4.0.0 do PyPI, licença Apache 2.0).
Os grafos foram inspecionados: só usam operações padrão do ONNX.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from leitor.idioma import tr  # noqa: E402

PASTA_PADRAO = Path(__file__).resolve().parent.parent.parent / "modelos"

ARQUIVOS = {
    "deteccao": ("ppocrv6_small_det.onnx", "d73e0058b7a8086bbd57f3d10b8bcd4ff95363f67e06e2762b5e814fe9c9410e"),
    "reconhecimento": ("ppocrv6_small_rec.onnx", "5435fd747c9e0efe15a96d0b378d5bd157e9492ed8fd80edf08f30d02fa24634"),
    "dicionario": ("ppocrv6_dict.txt", "769e7fa79bb297b5f18d8dbd149e364a45bc61f2b3f574e5ea836f0b261c23a6"),
}


class ErroModelo(Exception):
    """Problema com os arquivos dos modelos (falta ou alteração)."""


@dataclass
class ArquivosModelo:
    deteccao: bytes
    reconhecimento: bytes
    dicionario: str


def _ler_conferido(caminho: Path, esperado: str) -> bytes:
    if not caminho.is_file():
        raise ErroModelo(tr("Arquivo do modelo não encontrado: {name}").format(name=caminho.name))
    dados = caminho.read_bytes()
    obtido = hashlib.sha256(dados).hexdigest()
    if obtido != esperado:
        raise ErroModelo(
            tr("O arquivo {name} não confere com a versão esperada (pode estar corrompido ou ter sido trocado). Reinstale o programa.").format(name=caminho.name)
        )
    return dados


def carregar(pasta: Path | None = None) -> ArquivosModelo:
    """Lê os arquivos e confere o SHA-256 dos MESMOS bytes que serão usados."""
    pasta = Path(pasta) if pasta else PASTA_PADRAO
    det = _ler_conferido(pasta / ARQUIVOS["deteccao"][0], ARQUIVOS["deteccao"][1])
    rec = _ler_conferido(pasta / ARQUIVOS["reconhecimento"][0], ARQUIVOS["reconhecimento"][1])
    dic = _ler_conferido(pasta / ARQUIVOS["dicionario"][0], ARQUIVOS["dicionario"][1])
    return ArquivosModelo(det, rec, dic.decode("utf-8"))


def disponiveis(pasta: Path | None = None) -> bool:
    pasta = Path(pasta) if pasta else PASTA_PADRAO
    return all((pasta / nome).is_file() for nome, _ in ARQUIVOS.values())
