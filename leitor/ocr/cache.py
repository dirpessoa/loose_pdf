"""Memória (cache) dos resultados do OCR, no próprio computador.

Ler uma página leva alguns segundos; ler de novo a mesma página é
instantâneo. A chave é a impressão digital da imagem da página (sem as
anotações), então a memória continua valendo mesmo se o arquivo mudar de
nome ou as páginas mudarem de ordem.

Fica em %LOCALAPPDATA%\\LoosePDF\\ocr_cache (arquivos .json.gz).
Contém o texto reconhecido: pode ser apagada pelo menu OCR.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import logging
import os
import sys
from pathlib import Path
from typing import Callable, Optional

import pymupdf

from leitor import IDENTIFICADOR
from leitor.ocr.resultado import ResultadoPagina
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

VERSAO = "ocr1"  # muda quando o motor muda de forma a invalidar resultados antigos
LIMITE_BYTES = 300 * 1024 * 1024


def _para_json(valor):
    """Rede de segurança: números e "verdadeiro/falso" do numpy viram tipos comuns do Python."""
    if hasattr(valor, "item"):
        return valor.item()
    if isinstance(valor, (set, tuple)):
        return list(valor)
    raise TypeError(tr("Tipo não suportado na memória do OCR: {name__}").format(name__=type(valor).__name__))


def pasta_padrao() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / IDENTIFICADOR / "ocr_cache"


def chaveador(pagina: pymupdf.Page) -> Callable[[Optional[tuple]], str]:
    """Desenha a página uma vez e devolve uma função que dá a chave da página inteira ou de uma área.

    Para páginas com várias áreas (as imagens de uma página, por exemplo), é bem mais rápido
    que chamar chave_pagina() para cada uma (o resultado é o mesmo)."""
    pix = pagina.get_pixmap(matrix=pagina.derotation_matrix, alpha=False, colorspace=pymupdf.csGRAY, annots=False)
    base = hashlib.sha256()
    base.update(VERSAO.encode())
    base.update(f"{pix.width}x{pix.height}".encode())
    base.update(pix.samples)

    def chave(area: Optional[tuple] = None) -> str:
        h = base.copy()
        h.update(repr(tuple(round(v, 1) for v in area) if area else None).encode())
        return h.hexdigest()

    return chave


def chave_pagina(pagina: pymupdf.Page, area: Optional[tuple] = None) -> str:
    """Impressão digital da aparência da página (sem anotações), mais a área lida (se for só uma parte)."""
    return chaveador(pagina)(area)


class CacheOCR:
    def __init__(self, pasta: Optional[Path] = None):
        self.pasta = Path(pasta) if pasta else pasta_padrao()

    def _arquivo(self, chave: str) -> Path:
        return self.pasta / chave[:2] / f"{chave}.json.gz"

    def ler(self, chave: str) -> Optional[ResultadoPagina]:
        arquivo = self._arquivo(chave)
        try:
            with gzip.open(arquivo, "rt", encoding="utf-8") as f:
                return ResultadoPagina.de_dict(json.load(f))
        except FileNotFoundError:
            return None
        except Exception:  # noqa: BLE001 - arquivo estragado: ignora e lê de novo
            log.warning("Memória do OCR ilegível, ignorando: %s", arquivo.name)
            return None

    def gravar(self, chave: str, resultado: ResultadoPagina) -> None:
        """Guarda o resultado. Nunca interrompe o OCR: se não der para gravar, só registra no log."""
        arquivo = self._arquivo(chave)
        temporario = arquivo.with_suffix(".tmp")
        try:
            texto = json.dumps(resultado.para_dict(), ensure_ascii=False, default=_para_json)
            arquivo.parent.mkdir(parents=True, exist_ok=True)
            with gzip.open(temporario, "wt", encoding="utf-8") as f:
                f.write(texto)
            os.replace(temporario, arquivo)
        except Exception:  # noqa: BLE001 - a memória é opcional
            log.exception("Não foi possível gravar a memória do OCR")
            try:
                temporario.unlink(missing_ok=True)
            except OSError:
                pass

    def tamanho(self) -> int:
        if not self.pasta.exists():
            return 0
        return sum(a.stat().st_size for a in self.pasta.rglob("*.json.gz"))

    def limpar(self) -> int:
        """Apaga tudo. Devolve quantos arquivos foram apagados."""
        total = 0
        if not self.pasta.exists():
            return 0
        for arquivo in self.pasta.rglob("*.json.gz"):
            try:
                arquivo.unlink()
                total += 1
            except OSError:
                pass
        for sobra in self.pasta.rglob("*.tmp"):  # restos de gravações interrompidas
            try:
                sobra.unlink()
            except OSError:
                pass
        return total

    def podar(self, limite: int = LIMITE_BYTES) -> None:
        """Se passou do limite, apaga os resultados mais antigos."""
        if not self.pasta.exists():
            return
        arquivos = [(a.stat().st_mtime, a.stat().st_size, a) for a in self.pasta.rglob("*.json.gz")]
        total = sum(t for _, t, _ in arquivos)
        if total <= limite:
            return
        for _, tamanho, arquivo in sorted(arquivos):
            try:
                arquivo.unlink()
                total -= tamanho
            except OSError:
                continue
            if total <= limite * 0.8:
                break
