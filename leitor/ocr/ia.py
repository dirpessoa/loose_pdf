"""Conversão de páginas difíceis com IA (Granite-Docling): a parte leve.

Aqui fica o que a janela precisa sem carregar o modelo (nem numpy/onnxruntime):
onde ficam os arquivos do modelo e as impressões digitais esperadas, o resultado
de uma página convertida e a memória desses resultados no computador.
O modelo em si fica em leitor/ocr/docling.py.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import logging
import os
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Optional

import pymupdf

from leitor.ocr import doctags
from leitor.ocr.cache import chave_pagina, pasta_padrao
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

PASTA_PADRAO = Path(__file__).resolve().parent.parent.parent / "modelos" / "docling"
REPOSITORIO = "onnx-community/granite-docling-258M-ONNX"
REVISAO = ""  # versão (commit) do repositório de onde os arquivos vieram

# Arquivos do modelo e a impressão digital (SHA-256) de cada um. Só arquivos com a impressão
# digital certa são usados: um arquivo trocado ou estragado é recusado antes de ser carregado.
ARQUIVOS: dict[str, str] = {}

VERSAO_MEMORIA = "ia1"  # muda quando a conversão muda de forma a invalidar resultados antigos


class ErroIA(Exception):
    """Problema com os arquivos do modelo de IA (falta ou alteração) ou ao converter."""


def baixado(pasta: Optional[Path] = None) -> bool:
    """Os arquivos do modelo estão na pasta? (A impressão digital é conferida só ao carregar.)"""
    pasta = Path(pasta) if pasta else PASTA_PADRAO
    return bool(ARQUIVOS) and all((pasta / nome).is_file() for nome in ARQUIVOS)


def impressao_modelo() -> str:
    """Identifica a versão do modelo (muda se os arquivos mudarem)."""
    h = hashlib.sha256()
    for nome in sorted(ARQUIVOS):
        h.update(f"{nome}={ARQUIVOS[nome]};".encode())
    return h.hexdigest()[:16]


@dataclass
class ResultadoIA:
    """Uma página convertida pela IA. O texto fica no formato do modelo (DocTags);
    o Markdown e o texto simples são feitos a partir dele quando precisa."""

    indice: int
    doctags: str
    segundos: float = 0.0
    palavras: int = 0  # quantas "palavras" (tokens) a IA escreveu
    completo: bool = True  # False: parou no limite de tamanho ou porque começou a se repetir
    repetiu: bool = False  # a IA entrou num laço (o mesmo trecho várias vezes) e foi interrompida
    quadros: int = 0  # em quantos pedaços a imagem da página foi dividida
    dispositivo: str = ""
    da_memoria: bool = field(default=False, compare=False)  # veio da memória (não é gravado)

    @cached_property
    def documento(self) -> doctags.Documento:
        return doctags.converter(self.doctags)

    def markdown(self, titulo: Optional[str] = None) -> str:
        corpo = self.documento.markdown()
        return f"## {titulo}\n\n{corpo}" if titulo else corpo

    def texto(self) -> str:
        return self.documento.texto()

    @property
    def avisos(self) -> list[str]:
        avisos = []
        if self.repetiu:
            avisos.append(tr("A IA começou a repetir o mesmo trecho e foi interrompida: o fim da página pode ter ficado de fora."))
        elif not self.completo:
            avisos.append(tr("A página tem muito conteúdo: a IA chegou ao limite de tamanho e o fim pode ter ficado de fora."))
        return avisos

    def para_dict(self) -> dict:
        return {
            "versao": 1,
            "indice": int(self.indice),
            "doctags": str(self.doctags),
            "segundos": round(float(self.segundos), 2),
            "palavras": int(self.palavras),
            "completo": bool(self.completo),
            "repetiu": bool(self.repetiu),
            "quadros": int(self.quadros),
            "dispositivo": str(self.dispositivo),
        }

    @classmethod
    def de_dict(cls, d: dict) -> "ResultadoIA":
        return cls(
            indice=int(d.get("indice", 0)),
            doctags=str(d["doctags"]),
            segundos=float(d.get("segundos", 0.0)),
            palavras=int(d.get("palavras", 0)),
            completo=bool(d.get("completo", True)),
            repetiu=bool(d.get("repetiu", False)),
            quadros=int(d.get("quadros", 0)),
            dispositivo=str(d.get("dispositivo", "")),
        )


def chave_ia(pagina: pymupdf.Page) -> str:
    """Impressão digital da aparência da página + versão do modelo de IA."""
    h = hashlib.sha256()
    h.update(f"{VERSAO_MEMORIA}|{impressao_modelo()}|".encode())
    h.update(chave_pagina(pagina, None).encode())
    return h.hexdigest()


VERSAO_FORMULA = "f1"  # muda quando o jeito de ler fórmulas muda


def chave_formula(impressao_da_imagem: str) -> str:
    """Impressão digital da imagem da fórmula (já recortada) + versão do modelo de IA."""
    h = hashlib.sha256()
    h.update(f"{VERSAO_FORMULA}|{impressao_modelo()}|{impressao_da_imagem}".encode())
    return h.hexdigest()


class CacheIA:
    """Memória das páginas já convertidas, junto da memória do OCR (apagar uma apaga a outra).

    Fica em %LOCALAPPDATA%\\LoosePDF\\ocr_cache\\ia (arquivos .json.gz)."""

    def __init__(self, pasta: Optional[Path] = None):
        self.pasta = Path(pasta) if pasta else pasta_padrao() / "ia"

    def _arquivo(self, chave: str) -> Path:
        return self.pasta / chave[:2] / f"{chave}.json.gz"

    def ler(self, chave: str) -> Optional[ResultadoIA]:
        arquivo = self._arquivo(chave)
        try:
            with gzip.open(arquivo, "rt", encoding="utf-8") as f:
                resultado = ResultadoIA.de_dict(json.load(f))
        except FileNotFoundError:
            return None
        except Exception:  # noqa: BLE001 - arquivo estragado: ignora e converte de novo
            log.warning("Memória da IA ilegível, ignorando: %s", arquivo.name)
            return None
        resultado.da_memoria = True
        return resultado

    def gravar(self, chave: str, resultado: ResultadoIA) -> None:
        """Guarda o resultado. Nunca interrompe a conversão: se não der para gravar, só registra no log."""
        arquivo = self._arquivo(chave)
        temporario = arquivo.with_suffix(".tmp")
        try:
            texto = json.dumps(resultado.para_dict(), ensure_ascii=False)
            arquivo.parent.mkdir(parents=True, exist_ok=True)
            with gzip.open(temporario, "wt", encoding="utf-8") as f:
                f.write(texto)
            os.replace(temporario, arquivo)
        except Exception:  # noqa: BLE001 - a memória é opcional
            log.exception("Não foi possível gravar a memória da IA")
            try:
                temporario.unlink(missing_ok=True)
            except OSError:
                pass
