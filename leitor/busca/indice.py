"""Índice de busca de um documento.

Para cada página guarda as palavras (com o retângulo de cada uma na página),
os termos sem acento (para comparar) e os trechos de ~60 palavras usados na
busca por significado. Páginas que são só imagem entram com o texto lido pelo
OCR, se ele estiver na memória do OCR.

Os vetores de significado de cada página ficam guardados em
%LOCALAPPDATA%\\LoosePDF\\busca_cache: abrir o mesmo PDF de novo (ou
mudar as páginas de ordem) não exige calcular tudo outra vez.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional

import pymupdf

from leitor import IDENTIFICADOR
from leitor.busca.radical import radical
from leitor.busca.texto import HIFENS, limpar, singular, termos_com_posicao

if TYPE_CHECKING:
    import numpy as np

log = logging.getLogger(__name__)

# Trechos da busca por significado: frases inteiras, juntando as curtas (até ter
# pelo menos MIN_PALAVRAS) e partindo as muito longas (mais de MAX_PALAVRAS).
MIN_PALAVRAS = 12
MAX_PALAVRAS = 45
PASSO_FRASE_LONGA = 30
MIN_CARACTERES = 20  # menos que isso: a página é tratada como "só imagem"
VERSAO_TRECHOS = "frases-12-45-30-v1"
_FIM_DE_FRASE = re.compile(r"[.!?;:]['\")\]»”]*$")
LIMITE_CACHE = 300 * 1024 * 1024

Ret = tuple[float, float, float, float]


class Cancelado(Exception):
    """O usuário cancelou a preparação da busca."""


# ---------------------------------------------------------------- páginas


@dataclass
class PalavraPagina:
    texto: str
    rets: list[Ret]  # um retângulo (dois, se a palavra foi partida com hífen no fim da linha)
    linhas: list[int]  # número da linha de cada retângulo, para juntar os destaques

    @property
    def linha(self) -> int:
        return self.linhas[0]


@dataclass
class PaginaIndice:
    indice: int
    origem: str = ""  # "texto", "ocr" ou "" (página sem texto)
    palavras: list[PalavraPagina] = field(default_factory=list)
    termos: list[str] = field(default_factory=list)
    termo_palavra: list[int] = field(default_factory=list)
    termo_inicio: list[int] = field(default_factory=list)  # posição do termo dentro da palavra
    termo_fim: list[int] = field(default_factory=list)
    trechos: list[tuple[int, int]] = field(default_factory=list)  # (primeira palavra, depois da última)

    def texto_palavras(self, a: int, b: int) -> str:
        return " ".join(p.texto for p in self.palavras[a:b])

    def _ret_termo(self, k: int) -> list[Ret]:
        palavra = self.palavras[self.termo_palavra[k]]
        if len(palavra.rets) != 1:
            return list(palavra.rets)
        x0, y0, x1, y1 = palavra.rets[0]
        n = max(1, len(palavra.texto))
        inicio, fim = self.termo_inicio[k], self.termo_fim[k]
        if (inicio == 0 and fim >= n) or (y1 - y0) > (x1 - x0) * 1.5:
            return [palavra.rets[0]]  # palavra inteira (ou texto na vertical: não dá para medir)
        largura = x1 - x0
        return [(x0 + largura * inicio / n, y0, x0 + largura * fim / n, y1)]

    def _juntar_por_linha(self, itens: list[tuple[int, Ret]]) -> list[Ret]:
        """Junta retângulos vizinhos da mesma linha num só (destaque contínuo)."""
        saida: list[Ret] = []
        linha_atual = None
        for linha, (x0, y0, x1, y1) in itens:
            if saida and linha == linha_atual:
                a0, b0, a1, b1 = saida[-1]
                saida[-1] = (min(a0, x0), min(b0, y0), max(a1, x1), max(b1, y1))
            else:
                saida.append((x0, y0, x1, y1))
                linha_atual = linha
        return saida

    def rets_termos(self, inicio: int, fim: int) -> list[Ret]:
        """Retângulos dos termos [inicio, fim), um por linha."""
        itens = []
        for k in range(inicio, fim):
            palavra = self.palavras[self.termo_palavra[k]]
            rets = self._ret_termo(k)
            linhas = palavra.linhas if len(rets) == len(palavra.linhas) else [palavra.linha] * len(rets)
            itens.extend(zip(linhas, rets))
        return self._juntar_por_linha(itens)

    def rets_palavras(self, a: int, b: int) -> list[Ret]:
        """Retângulos das palavras [a, b), um por linha."""
        itens = [(linha, r) for p in self.palavras[a:b] for linha, r in zip(p.linhas, p.rets)]
        return self._juntar_por_linha(itens)


def _juntar_hifenizadas(palavras: list[PalavraPagina]) -> list[PalavraPagina]:
    """Junta "contra-" (fim de linha) + "tação" (começo da seguinte) em "contratação"."""
    saida: list[PalavraPagina] = []
    i = 0
    while i < len(palavras):
        atual = palavras[i]
        if (
            i + 1 < len(palavras)
            and len(atual.texto) > 1
            and atual.texto[-1] in HIFENS
            and atual.texto[-2].isalpha()
            and palavras[i + 1].linha != atual.linha
            and palavras[i + 1].texto[:1].islower()
        ):
            seguinte = palavras[i + 1]
            saida.append(
                PalavraPagina(atual.texto[:-1] + seguinte.texto, atual.rets + seguinte.rets, atual.linhas + seguinte.linhas)
            )
            i += 2
            continue
        saida.append(atual)
        i += 1
    return saida


def _palavras_do_texto(pagina: pymupdf.Page) -> list[PalavraPagina]:
    brutas = pagina.get_text("words")
    brutas.sort(key=lambda p: (p[5], p[6], p[7]))  # ordem de leitura: bloco, linha, palavra
    linhas: dict[tuple[int, int], int] = {}
    palavras = []
    for x0, y0, x1, y1, texto, bloco, linha, _n in brutas:
        texto = limpar(texto) if texto[-1:] != "­" else limpar(texto[:-1]) + "-"
        if not texto.strip():
            continue
        numero = linhas.setdefault((bloco, linha), len(linhas))
        palavras.append(PalavraPagina(texto, [(x0, y0, x1, y1)], [numero]))
    return palavras


def _palavras_do_ocr(resultado) -> list[PalavraPagina]:
    from leitor.ocr.resultado import retangulo_do_quad

    palavras = []
    for numero, linha in enumerate(resultado.linhas):
        for palavra in linha.palavras:
            texto = limpar(palavra.texto)
            if texto.strip():
                palavras.append(PalavraPagina(texto, [retangulo_do_quad(palavra.quad)], [numero]))
    return palavras


def _ler_ocr(pagina: pymupdf.Page):
    """Texto da página lido antes pelo OCR (memória do OCR), ou None."""
    try:
        from leitor.ocr.cache import CacheOCR, chave_pagina
    except ImportError:
        return None
    try:
        return CacheOCR().ler(chave_pagina(pagina, None))
    except Exception:  # noqa: BLE001 - a memória do OCR é opcional
        log.exception("Não foi possível consultar a memória do OCR")
        return None


def indexar_pagina(pagina: pymupdf.Page, indice: int, usar_ocr: bool = True) -> PaginaIndice:
    palavras = _palavras_do_texto(pagina)
    origem = "texto"
    if sum(len(p.texto) for p in palavras) < MIN_CARACTERES:
        resultado = _ler_ocr(pagina) if usar_ocr else None
        if resultado is not None and resultado.linhas:
            palavras, origem = _palavras_do_ocr(resultado), "ocr"
        elif not palavras:
            origem = ""
    palavras = _juntar_hifenizadas(palavras)
    pag = PaginaIndice(indice, origem, palavras)
    for n, palavra in enumerate(palavras):
        for termo, inicio, fim in termos_com_posicao(palavra.texto):
            pag.termos.append(termo)
            pag.termo_palavra.append(n)
            pag.termo_inicio.append(inicio)
            pag.termo_fim.append(fim)
    pag.trechos = dividir_em_trechos(palavras)
    return pag


def _frases(palavras: list[PalavraPagina]) -> list[tuple[int, int]]:
    frases = []
    inicio = 0
    for i, palavra in enumerate(palavras):
        if _FIM_DE_FRASE.search(palavra.texto):
            frases.append((inicio, i + 1))
            inicio = i + 1
    if inicio < len(palavras):
        frases.append((inicio, len(palavras)))
    return frases


def dividir_em_trechos(palavras: list[PalavraPagina]) -> list[tuple[int, int]]:
    """Trechos para a busca por significado: [(primeira palavra, depois da última)]."""
    trechos: list[tuple[int, int]] = []
    atual: Optional[tuple[int, int]] = None
    for a, b in _frases(palavras):
        if b - a > MAX_PALAVRAS:  # frase longa: em pedaços que se sobrepõem um pouco
            if atual:
                trechos.append(atual)
                atual = None
            inicio = a
            while True:
                fim = min(b, inicio + MAX_PALAVRAS)
                trechos.append((inicio, fim))
                if fim >= b:
                    break
                inicio += PASSO_FRASE_LONGA
            continue
        if atual is None:
            atual = (a, b)
        elif b - atual[0] <= MAX_PALAVRAS and atual[1] - atual[0] < MIN_PALAVRAS:
            atual = (atual[0], b)  # frase curta: junta com a seguinte
        else:
            trechos.append(atual)
            atual = (a, b)
    if atual:
        if trechos and atual[1] - atual[0] < MIN_PALAVRAS and atual[1] - trechos[-1][0] <= MAX_PALAVRAS:
            trechos[-1] = (trechos[-1][0], atual[1])  # sobra curta no fim: junta com o anterior
        else:
            trechos.append(atual)
    return trechos


# --------------------------------------------------------------- documento


class IndiceDocumento:
    """Termos de todas as páginas, com acesso rápido por termo, radical e singular."""

    def __init__(self, paginas: list[PaginaIndice]):
        self.paginas = paginas
        self.posicoes: dict[str, list[tuple[int, int]]] = {}  # termo -> [(página, posição do termo)]
        for pag in paginas:
            for k, termo in enumerate(pag.termos):
                self.posicoes.setdefault(termo, []).append((pag.indice, k))
        self.por_radical: dict[str, set[str]] = {}
        self.por_singular: dict[str, set[str]] = {}
        for termo in self.posicoes:
            self.por_radical.setdefault(radical(termo), set()).add(termo)
            self.por_singular.setdefault(singular(termo), set()).add(termo)
        self._por_indice = {pag.indice: pag for pag in paginas}
        # busca por significado (preenchidos depois, quando os vetores ficam prontos)
        self.vetores: Optional["np.ndarray"] = None
        self.trechos: list[tuple[int, int, int]] = []  # (página, primeira palavra, depois da última)

    def pagina(self, indice: int) -> PaginaIndice:
        return self._por_indice[indice]

    @property
    def sem_texto(self) -> list[int]:
        """Páginas que são só imagem e ainda não foram lidas pelo OCR."""
        return [p.indice for p in self.paginas if not p.origem]

    @property
    def com_ocr(self) -> list[int]:
        return [p.indice for p in self.paginas if p.origem == "ocr"]

    @property
    def total_trechos(self) -> int:
        return sum(len(p.trechos) for p in self.paginas)


def construir(
    doc: pymupdf.Document,
    usar_ocr: bool = True,
    progresso: Optional[Callable[[int, int], None]] = None,
    cancelado: Optional[Callable[[], bool]] = None,
) -> IndiceDocumento:
    paginas = []
    total = doc.page_count
    for i in range(total):
        if cancelado and cancelado():
            raise Cancelado()
        try:
            paginas.append(indexar_pagina(doc[i], i, usar_ocr))
        except Exception:  # noqa: BLE001 - uma página estragada não impede a busca nas outras
            log.exception("Não foi possível ler o texto da página %d para a busca", i + 1)
            paginas.append(PaginaIndice(i))
        if progresso:
            progresso(i + 1, total)
    return IndiceDocumento(paginas)


# ------------------------------------------------------- vetores (memória)


def pasta_cache_padrao() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / IDENTIFICADOR / "busca_cache"


class CacheVetores:
    """Vetores de significado por página (arquivos .npy, sem código: abertos com allow_pickle=False)."""

    def __init__(self, pasta: Optional[Path] = None, dimensoes: int = 384):
        self.pasta = Path(pasta) if pasta else pasta_cache_padrao()
        self.dimensoes = dimensoes

    def _arquivo(self, chave: str) -> Path:
        return self.pasta / chave[:2] / f"{chave}.npy"

    def ler(self, chave: str, linhas: int):
        import numpy as np

        arquivo = self._arquivo(chave)
        try:
            matriz = np.load(arquivo, allow_pickle=False)
        except FileNotFoundError:
            return None
        except Exception:  # noqa: BLE001 - arquivo estragado: calcula de novo
            log.warning("Memória da busca ilegível, ignorando: %s", arquivo.name)
            return None
        if matriz.dtype != np.float16 or matriz.shape != (linhas, self.dimensoes):
            return None
        return matriz

    def gravar(self, chave: str, matriz) -> None:
        import numpy as np

        arquivo = self._arquivo(chave)
        temporario = arquivo.with_suffix(".tmp")
        try:
            arquivo.parent.mkdir(parents=True, exist_ok=True)
            with open(temporario, "wb") as f:
                np.save(f, np.ascontiguousarray(matriz, dtype=np.float16), allow_pickle=False)
            os.replace(temporario, arquivo)
        except Exception:  # noqa: BLE001 - a memória é opcional
            log.exception("Não foi possível gravar a memória da busca")
            try:
                temporario.unlink(missing_ok=True)
            except OSError:
                pass

    def tamanho(self) -> int:
        if not self.pasta.exists():
            return 0
        return sum(a.stat().st_size for a in self.pasta.rglob("*.npy"))

    def limpar(self) -> int:
        total = 0
        if not self.pasta.exists():
            return 0
        for padrao in ("*.npy", "*.tmp"):
            for arquivo in self.pasta.rglob(padrao):
                try:
                    arquivo.unlink()
                    total += padrao == "*.npy"
                except OSError:
                    pass
        return total

    def podar(self, limite: int = LIMITE_CACHE) -> None:
        if not self.pasta.exists():
            return
        arquivos = []
        for a in self.pasta.rglob("*.npy"):
            try:
                info = a.stat()
            except OSError:
                continue
            arquivos.append((info.st_mtime, info.st_size, a))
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


def chave_trechos(identidade_modelo: str, textos: list[str]) -> str:
    h = hashlib.sha256()
    h.update(f"{identidade_modelo}|{VERSAO_TRECHOS}".encode())
    for texto in textos:
        h.update(b"\x1f")
        h.update(texto.encode("utf-8", "surrogatepass"))
    return h.hexdigest()


def calcular_vetores(
    indice: IndiceDocumento,
    modelo,
    cache: Optional[CacheVetores] = None,
    progresso: Optional[Callable[[int, int], None]] = None,
    cancelado: Optional[Callable[[], bool]] = None,
    lote_paginas: int = 32,
):
    """Vetores de todos os trechos do documento: (matriz float32 (N, 384), lista (página, a, b)).

    Usa a memória quando o trecho já foi calculado antes. Não altera o índice:
    quem chamou guarda o resultado (o índice pode estar sendo lido em outra linha de execução).
    """
    import numpy as np

    cache = cache or CacheVetores()
    dimensoes = modelo.dimensoes
    blocos: list[Optional[np.ndarray]] = [None] * len(indice.paginas)
    pendentes: list[tuple[int, list[str], str]] = []
    for n, pag in enumerate(indice.paginas):
        if not pag.trechos:
            blocos[n] = np.zeros((0, dimensoes), np.float32)
            continue
        textos = [pag.texto_palavras(a, b) for a, b in pag.trechos]
        chave = chave_trechos(modelo.identidade, textos)
        guardado = cache.ler(chave, len(textos))
        if guardado is not None:
            blocos[n] = guardado.astype(np.float32)
        else:
            pendentes.append((n, textos, chave))

    total = sum(len(t) for _, t, _ in pendentes)
    feitos = 0
    if progresso:
        progresso(0, total)

    def processar(grupo):
        nonlocal feitos
        textos = [t for _, ts, _ in grupo for t in ts]
        try:
            vetores = modelo.vetores(textos, tipo="passage", cancelado=cancelado)
        except InterruptedError as erro:
            raise Cancelado() from erro
        k = 0
        for n, ts, chave in grupo:
            bloco = vetores[k : k + len(ts)].astype(np.float16)
            k += len(ts)
            cache.gravar(chave, bloco)
            blocos[n] = bloco.astype(np.float32)  # igual ao que volta da memória
        feitos += len(textos)
        if progresso:
            progresso(feitos, total)

    grupo: list[tuple[int, list[str], str]] = []
    quantidade = 0
    for item in pendentes:
        if cancelado and cancelado():
            raise Cancelado()
        grupo.append(item)
        quantidade += len(item[1])
        if quantidade >= lote_paginas:
            processar(grupo)
            grupo, quantidade = [], 0
    if grupo:
        processar(grupo)
    if pendentes:
        cache.podar()

    trechos = [(pag.indice, a, b) for pag in indice.paginas for a, b in pag.trechos]
    matriz = np.concatenate([b for b in blocos if b is not None], axis=0) if blocos else np.zeros((0, dimensoes))
    return matriz.astype(np.float32, copy=False), trechos
