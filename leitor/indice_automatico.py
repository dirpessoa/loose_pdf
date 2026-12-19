"""Índice automático: cria marcadores a partir do próprio documento.

Duas fontes, nesta ordem de confiança:

1. Sumário impresso ("Sumário", "Índice", linhas com pontilhado e número da
   página). Cada linha vira um marcador; o número impresso é convertido para a
   página do PDF (a capa e as páginas iniciais costumam não ser contadas) e o
   título é procurado no texto, para conferir e marcar a posição exata.
2. Títulos reconhecidos pelo jeito da letra: maior que o texto comum, em
   negrito, em maiúsculas, com numeração ("1.2 Objetivos", "Capítulo 3").
   Cabeçalhos e rodapés que se repetem em várias páginas ficam de fora. O
   nível de cada título vem do tamanho da letra e da numeração.

O negrito vem do nome da fonte ("Arial-Bold") ou, quando a fonte não tem nome
que diga o estilo (PDFs do Chrome/Edge e de sites costumam ter fontes sem
nome), da grossura do traço das letras: um pedaço de cada fonte é desenhado e
medido, e a fonte com traço bem mais grosso que o do texto comum conta como
negrito.

Páginas que são só imagem entram com o texto lido pelo OCR (se ele estiver na
memória do OCR).
"""
from __future__ import annotations

import logging
import math
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np
import pymupdf

from leitor.marcadores import Marcador
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

MAX_NIVEIS = 4
MAX_PAGINAS_SUMARIO = 30  # o sumário impresso é procurado só no começo do documento
MARGEM_DESTINO = 6.0  # o marcador aponta um pouco acima do título

_PALAVRAS_SUMARIO = re.compile(r"^(sum[aá]rio|[íi]ndice( geral)?|conte[úu]do|table of contents|contents)$", re.I)
_PONTILHADO = re.compile(r"(?:\s*[.·•∙…_]\s*){3,}")
_ROMANO = re.compile(r"^(?=[ivxlcdm]+$)m{0,3}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$", re.I)
_NUM_DECIMAL = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,4})\.?\s+(?=\S)")
_NUM_PALAVRA = re.compile(
    r"^(cap[íi]tulo|parte|livro|t[íi]tulo|se[çc][ãa]o|subse[çc][ãa]o|anexo|ap[êe]ndice|unidade|m[óo]dulo)\b",
    re.I,
)
_NUM_ROMANO = re.compile(r"^([IVXLC]{1,6})\s*[.)\-–—]\s+(?=\S)")
_NUMERO_DE_PAGINA = re.compile(r"^(p[áa]g(ina)?\.?\s*)?[-–—(\[]?\s*\d{1,4}\s*[-–—)\]]?(\s*(de|/)\s*\d{1,4})?$", re.I)
_ROTULO = re.compile(
    r"^(cap[íi]tulo|parte|livro|t[íi]tulo|se[çc][ãa]o|anexo|ap[êe]ndice|unidade|m[óo]dulo)\s+"
    r"([0-9]{1,3}|[IVXLC]{1,6}|[A-Z])[.:]?$",
    re.I,
)
_LIGADURAS = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"})
_FONTE_NEGRITO = re.compile(r"bold|black|heavy|semibold|demibold|extrabold|ultrabold|\.b$|-b$", re.I)
# o nome já diz que não é negrito: não precisa medir
_FONTE_SEM_NEGRITO = re.compile(r"regular|roman|book|light|thin|hairline|italic|oblique|slanted|medium|normal|plain",
                                re.I)
_ENDERECO = re.compile(r"https?://|www\.|\w@\w[\w-]*\.\w|\.(?:com|org|net|gov|edu|br)(?:\.\w{2})?/", re.I)
# palavra de texto corrido: só letras (com hífen ou apóstrofo no meio) e pontuação em volta
_PALAVRA = re.compile(r"^[(\[«“\"'‘]*[^\W\d_]{1,25}(?:[-'’][^\W\d_]{1,25})*[)\]»”\"'’.,;:!?…]*$")

GROSSURA_NEGRITO = 1.3  # traço ao menos 30% mais grosso que o do texto comum conta como negrito
MAX_FONTES_MEDIDAS = 40
AMOSTRAS_POR_FONTE = 3


@dataclass
class LinhaTexto:
    texto: str
    pagina: int
    x0: float  # posição na página como ela aparece (já girada)
    y0: float
    x1: float
    y1: float
    destino: tuple[float, float]  # ponto (sem giro) para o marcador
    tamanho: float  # tamanho da letra em pontos (no OCR, estimado)
    negrito: bool
    bloco: int
    fileira: int  # linhas na mesma altura da página têm a mesma fileira
    sozinha: bool = True  # nada mais na mesma altura (tabelas têm várias células lado a lado)
    origem: str = "texto"
    repetida: bool = False  # cabeçalho, rodapé ou número de página
    letras: int = 0  # caracteres visíveis
    letras_negrito: int = 0  # caracteres em negrito pelo nome ou pelas marcas da fonte
    fontes: dict = field(default_factory=dict, repr=False)  # demais caracteres, por fonte
    _norm: Optional[str] = field(default=None, repr=False)
    _prosa: Optional[int] = field(default=None, repr=False)

    @property
    def norm(self) -> str:
        if self._norm is None:
            self._norm = _normalizar(self.texto)
        return self._norm

    @property
    def prosa(self) -> int:
        """Palavras de texto corrido na linha (0 se não parece texto corrido)."""
        if self._prosa is None:
            self._prosa = _palavras_de_prosa(self.texto)
        return self._prosa


@dataclass
class Proposta:
    metodo: str  # "sumario" ou "titulos"
    descricao: str
    marcadores: list[Marcador]
    avisos: list[str] = field(default_factory=list)


class Cancelado(Exception):
    pass


# ------------------------------------------------------------------ texto


def _normalizar(texto: str) -> str:
    """Minúsculas, sem acentos, só letras, números e espaços simples."""
    decomposto = unicodedata.normalize("NFKD", texto)
    sem = "".join(c for c in decomposto if not unicodedata.combining(c)).casefold()
    return " ".join(re.sub(r"[^\w]+", " ", sem).split())


def _sem_numeracao(texto: str) -> str:
    t = texto.strip()
    t = _NUM_DECIMAL.sub("", t)
    t = _NUM_ROMANO.sub("", t)
    return t.strip()


def _profundidade_numeracao(texto: str) -> int:
    m = _NUM_DECIMAL.match(texto.strip())
    return m.group(1).count(".") + 1 if m else 0


def _numerado(texto: str) -> bool:
    t = texto.strip()
    return bool(_NUM_DECIMAL.match(t) or _NUM_PALAVRA.match(t) or _NUM_ROMANO.match(t))


def _caixa_alta(texto: str) -> bool:
    letras = [c for c in texto if c.isalpha()]
    return len(letras) >= 4 and sum(c.isupper() for c in letras) >= 0.9 * len(letras)


def _valor_romano(texto: str) -> Optional[int]:
    t = texto.lower()
    if not t or not _ROMANO.match(t):
        return None
    valores = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}
    total = 0
    for i, c in enumerate(t):
        v = valores[c]
        if i + 1 < len(t) and valores[t[i + 1]] > v:
            total -= v
        else:
            total += v
    return total


# ---------------------------------------------------------- leitura das páginas


# As contas de geometria são feitas com tuplas (bem mais rápido que criar objetos
# Rect e Point para cada linha de cada página).


def _matriz(m: pymupdf.Matrix) -> tuple[float, float, float, float, float, float]:
    return (m.a, m.b, m.c, m.d, m.e, m.f)


def _girar(caixa, m: tuple) -> tuple[float, float, float, float]:
    """Caixa (x0, y0, x1, y1) transformada pela matriz, já normalizada."""
    a, b, c, d, e, f = m
    x0, y0, x1, y1 = caixa
    xs = (a * x0 + c * y0, a * x1 + c * y0, a * x0 + c * y1, a * x1 + c * y1)
    ys = (b * x0 + d * y0, b * x1 + d * y0, b * x0 + d * y1, b * x1 + d * y1)
    return (min(xs) + e, min(ys) + f, max(xs) + e, max(ys) + f)


def _vetor_horizontal(direcao, m: tuple) -> bool:
    """A linha corre da esquerda para a direita na página como ela aparece."""
    dx, dy = direcao
    return dx * m[0] + dy * m[2] > 0.9 and abs(dx * m[1] + dy * m[3]) < 0.2


class _Amostras:
    """Os trechos mais longos de cada fonte, para medir depois a grossura do traço."""

    def __init__(self) -> None:
        self.trechos: dict[str, list[tuple[int, int, tuple, float]]] = defaultdict(list)
        self.letras: Counter = Counter()
        self.sem_negrito: set[str] = set()  # fontes que se sabe não serem negrito (itálico, monoespaçada)

    def anotar(self, fonte: str, letras: int, pagina: int, bbox, giro: tuple, tamanho: float,
               marcas: int = 0, linha_de_base: Optional[float] = None) -> None:
        self.letras[fonte] += letras
        if marcas & (2 | 8):  # itálico ou monoespaçada
            self.sem_negrito.add(fonte)
        if letras < 3 or tamanho < 4:
            return
        lista = self.trechos[fonte]
        if len(lista) >= AMOSTRAS_POR_FONTE and letras <= lista[-1][0]:
            return
        x0, y0, x1, y1 = bbox
        if linha_de_base is not None:
            # só a faixa das letras: algumas fontes (Type3) declaram caixas bem maiores que o desenho
            y0, y1 = max(y0, linha_de_base - tamanho), min(y1, linha_de_base + 0.3 * tamanho)
            if y1 - y0 < 0.4 * tamanho:
                return
        caixa = _girar((x0, y0, x1, y1), giro)  # como a página aparece
        if caixa[2] <= caixa[0] or caixa[3] <= caixa[1]:
            return
        lista.append((letras, pagina, caixa, tamanho))
        lista.sort(key=lambda t: -t[0])
        del lista[AMOSTRAS_POR_FONTE:]


def _linhas_do_texto(pagina: pymupdf.Page, indice: int, amostras: Optional[_Amostras] = None) -> list[dict]:
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    dados = pagina.get_text("dict", flags=flags)
    giro = _matriz(pagina.rotation_matrix)
    brutas = []
    for numero_bloco, bloco in enumerate(dados.get("blocks", [])):
        if bloco.get("type", 0) != 0:
            continue
        for linha in bloco.get("lines", []):
            direcao = linha.get("dir", (1, 0))
            if not _vetor_horizontal(direcao, giro):
                continue
            reta = direcao[0] > 0.99 and abs(direcao[1]) < 0.01  # deitada também na página sem giro
            spans = [s for s in linha.get("spans", []) if s.get("text", "").strip()]
            if not spans:
                continue
            texto = "".join(s["text"] for s in linha["spans"])
            pesos: Counter = Counter()
            fontes: Counter = Counter()
            negrito = 0
            total = 0
            for s in spans:
                n = len(s["text"].strip())
                pesos[round(s["size"] * 2) / 2] += n
                total += n
                fonte = s.get("font", "") or ""
                if s.get("flags", 0) & 16 or _FONTE_NEGRITO.search(fonte):
                    negrito += n
                else:
                    fontes[fonte] += n  # o nome não diz que é negrito: a grossura do traço pode dizer depois
                    if amostras is not None:
                        base = s["origin"][1] if reta and "origin" in s else None
                        amostras.anotar(fonte, n, indice, s["bbox"], giro, s["size"], s.get("flags", 0), base)
            brutas.append({
                "texto": texto, "caixa": _girar(linha["bbox"], giro), "tamanho": pesos.most_common(1)[0][0],
                "letras": total, "letras_negrito": negrito, "fontes": fontes, "bloco": numero_bloco,
            })
    return brutas


def _linhas_do_ocr(pagina: pymupdf.Page) -> list[dict]:
    from leitor.busca.indice import _ler_ocr
    from leitor.ocr.resultado import retangulo_do_quad

    resultado = _ler_ocr(pagina)
    if resultado is None:
        return []
    giro = _matriz(pagina.rotation_matrix)
    brutas = []
    for numero, linha in enumerate(resultado.linhas):
        texto = linha.texto.strip()
        if not texto:
            continue
        caixa = _girar(retangulo_do_quad(linha.quad), giro)
        largura, altura = caixa[2] - caixa[0], caixa[3] - caixa[1]
        if largura < altura:  # texto na vertical, na página como aparece
            continue
        # tamanho estimado pela largura média das letras (a altura da caixa varia com acentos)
        tamanho = round((largura / max(1, len(texto))) / 0.5 * 2) / 2
        brutas.append({"texto": texto, "caixa": caixa, "tamanho": tamanho, "letras": len(texto),
                       "letras_negrito": 0, "fontes": Counter(), "bloco": numero})
    return brutas


def _montar_linhas(brutas: list[dict], pagina: pymupdf.Page, indice: int, origem: str) -> list[LinhaTexto]:
    """Junta pedaços na mesma altura e perto um do outro; marca o que divide a altura com outros."""
    brutas.sort(key=lambda b: (b["caixa"][1], b["caixa"][0]))
    fileiras: list[list[dict]] = []
    for b in brutas:
        c = b["caixa"]
        for fileira in reversed(fileiras[-3:]):
            r = fileira[0]["caixa"]
            sobra = min(c[3], r[3]) - max(c[1], r[1])
            if sobra >= 0.5 * min(c[3] - c[1], r[3] - r[1]):
                fileira.append(b)
                break
        else:
            fileiras.append([b])
    _, _, dc, dd, de, df = _matriz(pagina.derotation_matrix)
    saida: list[LinhaTexto] = []
    for numero_fileira, fileira in enumerate(fileiras):
        fileira.sort(key=lambda b: b["caixa"][0])
        grupos: list[list[dict]] = []
        for b in fileira:
            if grupos:
                anterior = grupos[-1][-1]
                vao = b["caixa"][0] - anterior["caixa"][2]
                if vao <= max(1.5 * b["tamanho"], 8):
                    grupos[-1].append(b)
                    continue
            grupos.append([b])
        for grupo in grupos:
            x0, y0, x1, y1 = grupo[0]["caixa"]
            fontes: Counter = Counter(grupo[0]["fontes"])
            for b in grupo[1:]:
                c = b["caixa"]
                x0, y0, x1, y1 = min(x0, c[0]), min(y0, c[1]), max(x1, c[2]), max(y1, c[3])
                fontes.update(b["fontes"])
            texto = " ".join(" ".join(b["texto"].split()) for b in grupo)
            maior = max(grupo, key=lambda b: len(b["texto"].strip()))
            letras = sum(b["letras"] for b in grupo)
            letras_negrito = sum(b["letras_negrito"] for b in grupo)
            topo = max(0.0, y0 - MARGEM_DESTINO)  # ponto (0, topo) levado para a página sem giro
            destino = (round(dc * topo + de, 2), round(dd * topo + df, 2))
            saida.append(LinhaTexto(
                texto=texto, pagina=indice, x0=x0, y0=y0, x1=x1, y1=y1,
                destino=destino, tamanho=maior["tamanho"],
                negrito=letras > 0 and letras_negrito >= 0.6 * letras, bloco=grupo[0]["bloco"],
                fileira=numero_fileira, sozinha=len(grupos) == 1, origem=origem,
                letras=letras, letras_negrito=letras_negrito, fontes=dict(fontes),
            ))
    return saida


def ler_paginas(
    doc: pymupdf.Document,
    progresso: Optional[Callable[[int, int], None]] = None,
    cancelado: Optional[Callable[[], bool]] = None,
) -> tuple[list[list[LinhaTexto]], list[int], list[tuple[float, float]]]:
    """Linhas de cada página, páginas sem texto (nem OCR) e o tamanho (largura, altura) de cada página."""
    paginas: list[list[LinhaTexto]] = []
    sem_texto: list[int] = []
    tamanhos = []
    amostras = _Amostras()
    total = doc.page_count
    for i in range(total):
        if cancelado and cancelado():
            raise Cancelado()
        pagina = doc[i]
        tamanhos.append((pagina.rect.width, pagina.rect.height))
        try:
            brutas = _linhas_do_texto(pagina, i, amostras)
            origem = "texto"
            if sum(len(b["texto"].strip()) for b in brutas) < 20:
                ocr = _linhas_do_ocr(pagina)
                if ocr:
                    brutas, origem = ocr, "ocr"
            linhas = _montar_linhas(brutas, pagina, i, origem) if brutas else []
        except Exception:  # noqa: BLE001 - uma página estragada não impede as outras
            log.exception("Falha ao ler a página %d para o índice", i + 1)
            linhas = []
        if not linhas:
            sem_texto.append(i)
        paginas.append(linhas)
        if progresso:
            progresso(i + 1, total)
    _marcar_repetidas(paginas, tamanhos)
    try:
        fonte_corpo = _fonte_do_corpo(paginas, _tamanho_do_corpo(paginas))
        grossas = _fontes_grossas(doc, amostras, fonte_corpo, cancelado)
    except Cancelado:
        raise
    except Exception:  # noqa: BLE001 - sem a medida, fica só o negrito pelo nome da fonte
        log.exception("Falha ao medir a grossura das fontes")
        grossas = set()
    if grossas and not _negrito_demais(paginas, grossas):
        _marcar_negrito(paginas, grossas)
    return paginas, sem_texto, tamanhos


# ------------------------------------------- negrito pela grossura do traço


def _espessura(pagina: pymupdf.Page, caixa: pymupdf.Rect, tamanho: float) -> Optional[float]:
    """Grossura típica do traço das letras no trecho, como fração do tamanho da letra.

    O trecho é desenhado em tons de cinza e, em cada fileira de pixels, medem-se
    os pedaços seguidos de tinta (contando a parte suavizada das bordas): a
    mediana desses comprimentos é a largura das hastes das letras. No negrito, o
    traço fica de 1,4 a 2 vezes mais grosso; entre fontes comuns de famílias
    diferentes, a diferença não passa de uns 20%.
    """
    zoom = min(16.0, max(1.0, 96.0 / max(tamanho, 1.0)))  # cerca de 96 pixels por altura de letra
    caixa = pymupdf.Rect(caixa) & pagina.rect
    if caixa.is_empty or caixa.width < 2 or caixa.height < 2:
        return None
    if caixa.width > 12 * tamanho:  # um pedaço basta (umas 20 letras)
        caixa.x1 = caixa.x0 + 12 * tamanho
    pix = pagina.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=caixa, colorspace=pymupdf.csGRAY,
                            alpha=False, annots=False)
    if pix.width < 4 or pix.height < 4:
        return None
    cinza = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, : pix.width]
    cinza = cinza.astype(np.float32)
    escuro, claro = np.percentile(cinza, 1), np.percentile(cinza, 99)
    if claro - escuro < 64:  # sem contraste: nada para medir
        return None
    # quanto de tinta cada pixel tem (0 a 1); a tinta é a cor que não é a do fundo (o fundo é a maior parte)
    if np.median(cinza) >= (escuro + claro) / 2:
        tinta = np.clip((claro - cinza) / (claro - escuro), 0.0, 1.0)
    else:
        tinta = np.clip((cinza - escuro) / (claro - escuro), 0.0, 1.0)
    bordas = np.diff(np.pad((tinta >= 0.5).astype(np.int8), ((0, 0), (1, 1))), axis=1)
    fileiras, inicios = np.nonzero(bordas == 1)
    fins = np.nonzero(bordas == -1)[1]
    if len(inicios) < 15:
        return None
    # largura de cada pedaço com a parte dos pixels da borda (suavizados), para medir menos que 1 pixel
    acumulada = np.concatenate([np.zeros((tinta.shape[0], 1), np.float32), np.cumsum(tinta, axis=1)], axis=1)
    larguras = (acumulada[fileiras, np.minimum(fins + 1, tinta.shape[1])]
                - acumulada[fileiras, np.maximum(inicios - 1, 0)])
    return float(np.median(larguras)) / (tamanho * zoom)


def _espessura_da_fonte(pagina_de: Callable[[int], pymupdf.Page], trechos: list) -> Optional[float]:
    medidas = []
    for _, indice, caixa, tamanho in trechos:
        medida = _espessura(pagina_de(indice), caixa, tamanho)
        if medida is not None:
            medidas.append(medida)
    if not medidas:
        return None
    medidas.sort()
    return medidas[len(medidas) // 2]


def _fonte_do_corpo(paginas: list[list[LinhaTexto]], corpo: float) -> Optional[str]:
    """A fonte do texto comum (entre as que o nome não diz que são negrito), ou None."""
    letras: Counter = Counter()
    total = 0
    for linhas in paginas:
        for linha in linhas:
            if (linha.origem == "texto" and not linha.repetida and linha.tamanho == corpo
                    and linha.prosa):
                letras.update(linha.fontes)
                total += linha.letras
    if not letras:
        return None
    fonte, quantas = letras.most_common(1)[0]
    return fonte if quantas >= 0.3 * total else None


def _fontes_grossas(
    doc: pymupdf.Document, amostras: _Amostras, fonte_corpo: Optional[str],
    cancelado: Optional[Callable[[], bool]] = None,
) -> set[str]:
    """Fontes de estilo desconhecido cujo traço é bem mais grosso que o do texto comum."""
    if fonte_corpo is None or len(amostras.trechos) < 2:
        return set()
    abertas: dict[int, pymupdf.Page] = {}

    def pagina_de(indice: int) -> pymupdf.Page:
        if indice not in abertas:
            abertas[indice] = doc[indice]
        return abertas[indice]

    referencia = _espessura_da_fonte(pagina_de, amostras.trechos.get(fonte_corpo, []))
    if not referencia:
        return set()
    grossas = set()
    medidas = [
        f for f, _ in amostras.letras.most_common()
        if f in amostras.trechos and f != fonte_corpo and f not in amostras.sem_negrito
        and not _FONTE_SEM_NEGRITO.search(f)
    ]
    for fonte in medidas[:MAX_FONTES_MEDIDAS]:
        if cancelado and cancelado():
            raise Cancelado()
        espessura = _espessura_da_fonte(pagina_de, amostras.trechos[fonte])
        if espessura is not None and espessura >= GROSSURA_NEGRITO * referencia:
            grossas.add(fonte)
    log.debug("Fonte do texto comum: %s (traço %.3f); mais grossas: %s", fonte_corpo, referencia, sorted(grossas))
    return grossas


def _negrito_demais(paginas: list[list[LinhaTexto]], grossas: set[str]) -> bool:
    """Se a medida deixaria boa parte do texto corrido em negrito, a referência estava errada."""
    em_negrito = total = 0
    for linhas in paginas:
        for linha in linhas:
            if linha.origem == "texto" and linha.prosa:
                total += linha.letras
                em_negrito += sum(n for f, n in linha.fontes.items() if f in grossas)
    return total > 0 and em_negrito > 0.25 * total


def _marcar_negrito(paginas: list[list[LinhaTexto]], grossas: set[str]) -> None:
    for linhas in paginas:
        for linha in linhas:
            if linha.origem != "texto" or not linha.letras:
                continue
            em_negrito = linha.letras_negrito + sum(n for f, n in linha.fontes.items() if f in grossas)
            linha.negrito = em_negrito >= 0.6 * linha.letras


def _marcar_repetidas(paginas: list[list[LinhaTexto]], tamanhos: list[tuple[float, float]]) -> None:
    """Cabeçalhos, rodapés e números de página (repetidos no alto ou no pé de várias páginas)."""
    com_texto = sum(1 for p in paginas if p)
    contagem: Counter = Counter()
    chaves: dict[int, str] = {}
    for linhas in paginas:
        vistas = set()
        for linha in linhas:
            _, altura = tamanhos[linha.pagina]
            if linha.y1 < 0.12 * altura or linha.y0 > 0.88 * altura:
                chave = re.sub(r"\d+", "#", _normalizar(linha.texto))
                chaves[id(linha)] = chave
                vistas.add(chave)
                if _NUMERO_DE_PAGINA.match(linha.texto.strip()):
                    linha.repetida = True
        contagem.update(vistas)
    limite = max(3, 0.3 * com_texto)
    for linhas in paginas:
        for linha in linhas:
            chave = chaves.get(id(linha))
            if chave is not None and contagem[chave] >= limite:
                linha.repetida = True


# ------------------------------------------------------- sumário impresso


@dataclass
class _Entrada:
    titulo: str
    numero: str  # como está impresso ("12", "iv")
    x0: float
    negrito: bool
    tamanho: float
    pagina_sumario: int


_LINHA_SUMARIO = re.compile(r"^(?P<titulo>.*?\S)(?P<sep>[\s.·•∙…_]+)(?P<num>\d{1,4}|[ivxlcdm]{1,7})$", re.I)


def _entrada_da_fileira(partes: list[LinhaTexto], largura: float) -> Optional[tuple[str, str]]:
    texto = " ".join(p.texto for p in partes).strip()
    m = _LINHA_SUMARIO.match(texto)
    if not m:
        return None
    titulo = _PONTILHADO.sub(" ", m.group("titulo")).strip(" .·•∙…_-–—\t")
    numero = m.group("num")
    if len([c for c in titulo if c.isalpha()]) < 2 or len(titulo) > 200:
        return None
    if not numero.isdigit() and _valor_romano(numero) is None:
        return None
    pontilhado = bool(_PONTILHADO.search(m.group("titulo") + m.group("sep")))
    ultima = partes[-1]
    numero_a_direita = len(partes) > 1 and ultima.texto.strip() == numero and ultima.x0 > 0.55 * largura
    if not (pontilhado or numero_a_direita):
        return None
    return titulo, numero


def _fileiras(linhas: list[LinhaTexto]) -> list[list[LinhaTexto]]:
    grupos: dict[int, list[LinhaTexto]] = defaultdict(list)
    for linha in linhas:
        grupos[linha.fileira].append(linha)
    return [sorted(g, key=lambda l: l.x0) for _, g in sorted(grupos.items(), key=lambda kv: kv[1][0].y0)]


def _entradas_da_pagina(
    linhas: list[LinhaTexto], largura: float
) -> tuple[list[_Entrada], bool, int, list[_Entrada]]:
    """Entradas de sumário de uma página, se ela tem cara de sumário.

    Devolve as entradas com número de página, se a página tem o título
    "Sumário"/"Índice", quantas fileiras de texto ela tem e as fileiras sem
    número (usadas quando os números não puderam ser lidos, como em sumários
    escaneados em que o OCR não pega o pontilhado nem os números).
    """
    fileiras = [f for f in _fileiras(linhas) if not all(p.repetida for p in f)]
    cabecalho = any(_PALAVRAS_SUMARIO.match(_normalizar(" ".join(p.texto for p in f))) for f in fileiras[:6])
    entradas: list[_Entrada] = []
    sem_numero: list[_Entrada] = []
    pendente: Optional[list[LinhaTexto]] = None
    for fileira in fileiras:
        achado = _entrada_da_fileira(fileira, largura)
        if achado is None:
            texto = " ".join(p.texto for p in fileira).strip()
            if _PALAVRAS_SUMARIO.match(_normalizar(texto)):
                pendente = None
                continue
            titulo = _PONTILHADO.sub(" ", texto).strip(" .·•∙…_-–—")
            if 2 <= sum(c.isalpha() for c in titulo) and len(titulo) <= 150:
                sem_numero.append(_Entrada(" ".join(titulo.translate(_LIGADURAS).split()), "", fileira[0].x0,
                                           all(p.negrito for p in fileira), max(p.tamanho for p in fileira),
                                           fileira[0].pagina))
            # título longo que continua na linha de baixo (o número só aparece no fim)
            pendente = fileira if (entradas or cabecalho) and len(texto) < 160 else None
            continue
        titulo, numero = achado
        x0 = fileira[0].x0
        if pendente is not None and fileira[0].x0 >= pendente[0].x0 - 2:
            titulo = " ".join(p.texto for p in pendente).strip() + " " + titulo
            x0 = pendente[0].x0
        pendente = None
        entrada = _Entrada(" ".join(titulo.translate(_LIGADURAS).split()), numero, x0,
                           all(p.negrito for p in fileira), max(p.tamanho for p in fileira), fileira[0].pagina)
        entradas.append(entrada)
        sem_numero.append(entrada)
    return entradas, cabecalho, len(fileiras), sem_numero


def _niveis_do_sumario(entradas: list[_Entrada]) -> list[int]:
    # 1) recuo: entradas mais à direita ficam dentro das da esquerda
    posicoes = sorted({round(e.x0) for e in entradas})
    grupos: list[float] = []
    for x in posicoes:
        if not grupos or x - grupos[-1] > 8:
            grupos.append(x)
    contagem = Counter()
    for e in entradas:
        contagem[min(range(len(grupos)), key=lambda k: abs(grupos[k] - e.x0))] += 1
    if len(grupos) >= 2 and sum(1 for n in contagem.values() if n >= 2) >= 2:
        return [min(MAX_NIVEIS, 1 + min(range(len(grupos)), key=lambda k: abs(grupos[k] - e.x0))) for e in entradas]
    # 2) numeração decimal ("1", "1.2", "1.2.3")
    profundidades = [_profundidade_numeracao(e.titulo) for e in entradas]
    if sum(1 for p in profundidades if p) >= 0.6 * len(entradas) and len(set(p for p in profundidades if p)) > 1:
        niveis = []
        ultimo = 1
        for p in profundidades:
            ultimo = min(MAX_NIVEIS, p) if p else ultimo
            niveis.append(ultimo)
        return niveis
    # 3) negrito: as entradas em negrito são as principais
    negritos = [e.negrito for e in entradas]
    if 0 < sum(negritos) < len(entradas):
        return [1 if n else 2 for n in negritos]
    return [1] * len(entradas)


def _onde_esta(titulo: str, linhas: list[LinhaTexto], altura: float = 0.0) -> Optional[LinhaTexto]:
    """Linha da página em que o título aparece (comparando sem acentos e sem a numeração).

    Se aparece mais de uma vez (por exemplo, também no cabeçalho da página),
    fica com a que tem mais cara de título: fora do alto da página e com a letra maior.
    """
    alvo = _normalizar(_sem_numeracao(titulo))
    if len(alvo) < 3:
        alvo = _normalizar(titulo)
    if not alvo:
        return None
    prefixo = alvo[:40]
    inicio = alvo[:12]
    candidatas = sorted((l for l in linhas if not l.repetida), key=lambda l: (l.y0, l.x0))
    achadas = []
    for k, linha in enumerate(candidatas):
        texto = linha.norm
        if prefixo in texto and len(texto) <= len(alvo) * 3 + 20:
            achadas.append(linha)
        elif k + 1 < len(candidatas) and inicio in texto:  # título quebrado em duas linhas
            junto = texto + " " + candidatas[k + 1].norm
            if prefixo in junto and len(junto) <= len(alvo) * 3 + 20:
                achadas.append(linha)
    if not achadas:
        return None
    faixa = 0.08 * altura if altura else 0.0
    return max(achadas, key=lambda l: (l.y0 > faixa, l.tamanho, l.negrito, -l.y0))


def _paginas_do_sumario(paginas, tamanhos) -> tuple[list[int], list[_Entrada], list[_Entrada]]:
    limite = min(len(paginas), max(10, min(MAX_PAGINAS_SUMARIO, math.ceil(len(paginas) * 0.25))))
    entradas: list[_Entrada] = []
    sem_numero: list[_Entrada] = []
    paginas_sumario: list[int] = []
    for i in range(limite):
        achadas, cabecalho, fileiras, linhas_sem_numero = _entradas_da_pagina(paginas[i], tamanhos[i][0])
        continua = bool(paginas_sumario) and paginas_sumario[-1] == i - 1 and len(achadas) >= max(3, 0.4 * fileiras)
        com_numeros = (cabecalho and len(achadas) >= 3) or continua or (len(achadas) >= 6 and len(achadas) >= 0.5 * fileiras)
        so_titulo = cabecalho and len(linhas_sem_numero) >= 3 and not paginas_sumario
        if com_numeros or so_titulo:
            entradas.extend(achadas)
            sem_numero.extend(linhas_sem_numero)
            paginas_sumario.append(i)
        elif paginas_sumario:
            break  # o sumário acabou
    return paginas_sumario, entradas, sem_numero


def _pelos_numeros(entradas, niveis, paginas, tamanhos, sumario: set[int]):
    """Liga pelo número impresso: acha quanto somar ao número para chegar à página do PDF."""

    def valor(e: _Entrada) -> tuple[int, bool]:
        return (int(e.numero), True) if e.numero.isdigit() else (_valor_romano(e.numero) or 0, False)

    total = len(paginas)
    deslocamentos: dict[bool, int] = {}
    for arabico in (True, False):
        grupo = [e for e in entradas if valor(e)[1] == arabico]
        if not grupo:
            continue
        votos: Counter = Counter()
        for e in grupo:
            n = valor(e)[0]
            for k in range(-n + 1, min(80, total)):
                alvo = n - 1 + k
                if 0 <= alvo < total and alvo not in sumario and _onde_esta(e.titulo, paginas[alvo], tamanhos[alvo][1]):
                    votos[k] += 1
        if votos:
            melhor, quantos = max(votos.items(), key=lambda kv: (kv[1], -abs(kv[0])))
            if quantos >= max(2, 0.3 * len(grupo)) or (len(grupo) <= 3 and quantos >= 1):
                deslocamentos[arabico] = melhor
    if True not in deslocamentos:
        return None
    marcadores, conferidos, sem_lugar = [], 0, 0
    for e, nivel in zip(entradas, niveis):
        n, arabico = valor(e)
        k = deslocamentos.get(arabico)
        if k is None:
            sem_lugar += 1
            continue
        pagina = min(max(0, n - 1 + k), total - 1)
        linha = None
        for tentativa in (pagina, pagina + 1, pagina - 1):
            if 0 <= tentativa < total and tentativa not in sumario:
                linha = _onde_esta(e.titulo, paginas[tentativa], tamanhos[tentativa][1])
                if linha:
                    pagina = tentativa
                    break
        conferidos += bool(linha)
        marcadores.append(Marcador(e.titulo, nivel, pagina, linha.destino if linha else (0.0, 0.0)))
    if not marcadores or conferidos < max(2, 0.4 * len(marcadores)):
        return None
    avisos = []
    if conferidos < len(marcadores):
        avisos.append(tr("{v} itens não foram achados no texto: apontam para o começo da página indicada no sumário.").format(v=len(marcadores) - conferidos))
    if sem_lugar:
        avisos.append(tr("{sem_lugar} itens com numeração diferente (romana) ficaram de fora.").format(sem_lugar=sem_lugar))
    return marcadores, conferidos, avisos


def _em_ordem(entradas, niveis, paginas, tamanhos, sumario: set[int]):
    """Sem números legíveis: procura cada título no texto, na ordem, depois do sumário."""
    inicio = max(sumario) + 1 if sumario else 0
    marcadores, achados = [], 0
    for e, nivel in zip(entradas, niveis):
        for p in range(inicio, len(paginas)):
            if p in sumario:
                continue
            linha = _onde_esta(e.titulo, paginas[p], tamanhos[p][1])
            if linha:
                marcadores.append(Marcador(e.titulo, nivel, p, linha.destino))
                achados += 1
                inicio = p
                break
    if achados < max(3, 0.5 * len(entradas)):
        return None
    avisos = []
    if achados < len(entradas):
        avisos.append(tr("{v} itens do sumário não foram achados no texto e ficaram de fora.").format(v=len(entradas) - achados))
    return marcadores, achados, avisos


def achar_sumario(
    paginas: list[list[LinhaTexto]], tamanhos: list[tuple[float, float]]
) -> tuple[Optional[Proposta], list[int]]:
    """Proposta a partir do sumário impresso (ou None) e as páginas que são sumário."""
    paginas_sumario, entradas, sem_numero = _paginas_do_sumario(paginas, tamanhos)
    sumario = set(paginas_sumario)
    resultado = None
    if len(entradas) >= 3:
        resultado = _pelos_numeros(entradas, _niveis_do_sumario(entradas), paginas, tamanhos, sumario)
    pelos_numeros = resultado is not None
    if resultado is None and len(sem_numero) >= 3:
        resultado = _em_ordem(sem_numero, _niveis_do_sumario(sem_numero), paginas, tamanhos, sumario)
    if resultado is None:
        return None, paginas_sumario
    marcadores, conferidos, avisos = resultado
    paginas_texto = ", ".join(str(p + 1) for p in paginas_sumario)
    conferencia = tr("todos conferidos") if conferidos == len(marcadores) else f"{conferidos} conferidos"
    descricao = (tr("Sumário do próprio documento (página {paginas_texto}): {v} itens, {conferencia} no texto.").format(paginas_texto=paginas_texto, v=len(marcadores), conferencia=conferencia))
    if not pelos_numeros:
        descricao += (tr(" Os números de página do sumário não puderam ser lidos; cada item foi procurado no texto, na ordem do sumário."))
    return Proposta("sumario", descricao, marcadores, avisos), paginas_sumario


# --------------------------------------------------------------- títulos


@dataclass
class _Titulo:
    linhas: list[LinhaTexto]
    estilo: tuple
    fraco: bool = False  # só a letra um pouco maior: vale se o estilo se repetir no documento

    @property
    def texto(self) -> str:
        return " ".join(l.texto for l in self.linhas).strip()

    @property
    def primeira(self) -> LinhaTexto:
        return self.linhas[0]


def _palavras_de_prosa(texto: str) -> int:
    """Quantas palavras de texto corrido a linha tem (0 se não parece texto corrido).

    Endereços de sites, números, códigos e tabelas de letras soltas ("0041 A A A")
    não contam.
    """
    palavras = texto.split()
    if len(palavras) < 4:
        return 0
    boas = [p for p in palavras if _PALAVRA.match(p) and sum(c.isalpha() for c in p) >= 2]
    if len(boas) < 4 or len(boas) < 0.6 * len(palavras):
        return 0
    if sum(1 for p in boas if sum(c.isalpha() for c in p) >= 4) < 2:
        return 0
    return len(boas)


def _tamanho_do_corpo(paginas: list[list[LinhaTexto]]) -> float:
    """Tamanho da letra do texto comum: o que tem mais palavras de texto corrido.

    Conta palavras, não caracteres, para que listas de endereços e referências
    (muitos caracteres e poucas palavras) não passem pelo texto comum.
    """
    pesos: Counter = Counter()
    for linhas in paginas:
        for linha in linhas:
            if not linha.repetida:
                pesos[linha.tamanho] += linha.prosa
    pesos = +pesos  # tira os zeros
    if not pesos:
        for linhas in paginas:
            for linha in linhas:
                if len(linha.texto) >= 30 and not linha.repetida:
                    pesos[linha.tamanho] += len(linha.texto)
    if not pesos:
        for linhas in paginas:
            for linha in linhas:
                pesos[linha.tamanho] += len(linha.texto)
    return pesos.most_common(1)[0][0] if pesos else 10.0


def _vao_entre_linhas(paginas: list[list[LinhaTexto]], corpo: float) -> float:
    """Espaço normal entre duas linhas do mesmo parágrafo, como fração do tamanho da letra."""
    vaos: Counter = Counter()
    for linhas in paginas:
        recentes: list[LinhaTexto] = []  # a última linha de cada coluna
        for linha in sorted(linhas, key=lambda l: (l.y0, l.x0)):
            if linha.tamanho != corpo or not linha.prosa:
                continue
            anterior = next((r for r in recentes if abs(linha.x0 - r.x0) < 2 * corpo), None)
            if anterior is not None:
                vao = (linha.y0 - anterior.y1) / corpo
                if -0.2 <= vao <= 2.0:
                    vaos[round(vao * 10) / 10] += 1
                recentes.remove(anterior)
            recentes.insert(0, linha)
            del recentes[6:]
    if sum(vaos.values()) < 5:
        return 0.35
    return max(0.0, vaos.most_common(1)[0][0])


def _paragrafos(
    linhas: list[LinhaTexto], limite_vao: float
) -> list[tuple[list[LinhaTexto], Optional[LinhaTexto]]]:
    """Linhas seguidas da mesma coluna, com a mesma letra e o espaço normal entre elas.

    Um título em duas ou três linhas forma um parágrafo curto; texto comum em
    letra maior forma parágrafos longos (e não vira título). Junto de cada
    parágrafo vem a linha logo abaixo dele, na mesma coluna (ou None).
    """
    ordenadas = sorted(linhas, key=lambda l: (l.y0, l.x0))
    paragrafo_de: dict[int, list[LinhaTexto]] = {}
    abaixo_de: dict[int, LinhaTexto] = {}
    paragrafos: list[list[LinhaTexto]] = []
    for i, linha in enumerate(ordenadas):
        acima = None
        for j in range(i - 1, -1, -1):
            outra = ordenadas[j]
            if linha.y0 - outra.y0 > 4 * max(linha.tamanho, outra.tamanho):
                break
            if outra.y1 > linha.y0 + 0.3 * linha.tamanho:
                continue  # lado a lado, não acima
            sobreposicao = min(linha.x1, outra.x1) - max(linha.x0, outra.x0)
            if sobreposicao <= 0.3 * min(linha.x1 - linha.x0, outra.x1 - outra.x0):
                continue  # outra coluna
            if acima is None or outra.y1 > acima.y1:
                acima = outra
        paragrafo = None
        if acima is not None:
            abaixo_de.setdefault(id(acima), linha)
            vizinho = paragrafo_de[id(acima)]
            tamanho = max(linha.tamanho, acima.tamanho)
            if (
                vizinho[-1] is acima
                and linha.y0 - acima.y1 <= limite_vao * tamanho
                and abs(linha.tamanho - acima.tamanho) < 0.6
                and linha.negrito == acima.negrito
                and not _numerado(linha.texto)
            ):
                paragrafo = vizinho
        if paragrafo is None:
            paragrafo = []
            paragrafos.append(paragrafo)
        paragrafo.append(linha)
        paragrafo_de[id(linha)] = paragrafo
    return [(p, abaixo_de.get(id(p[-1]))) for p in paragrafos]


def _feito_de_palavras(texto: str) -> bool:
    """Ao menos metade são palavras de verdade ("Exercícios a Evitar"), não códigos ("237 xED í")."""
    pedacos = _sem_numeracao(texto).split()
    if not pedacos:
        return False
    palavras = [p for p in pedacos if _PALAVRA.match(p) and sum(c.isalpha() for c in p) >= 2]
    return len(palavras) >= 0.5 * len(pedacos) and any(sum(c.isalpha() for c in p) >= 3 for p in palavras)


NAO, FRACO, FORTE = 0, 1, 2  # quanto um parágrafo parece título


def _candidato(
    paragrafo: list[LinhaTexto], seguinte: Optional[LinhaTexto], corpo: float, corpo_negrito: bool,
    limite_vao: float,
) -> int:
    """NAO, FRACO (só a letra um pouco maior) ou FORTE."""
    if len(paragrafo) > 5:
        return NAO  # parágrafo de texto (sai logo: é o caso mais comum)
    primeira = paragrafo[0]
    texto = " ".join(l.texto.strip() for l in paragrafo).strip()
    palavras = texto.split()
    letras = sum(c.isalpha() for c in texto)
    if any(l.repetida for l in paragrafo) or letras < 2 or len(texto) > 250 or len(palavras) > 30:
        return NAO
    if sum(c.isdigit() for c in texto) > letras:
        return NAO
    if len(re.findall(r"\d+(?:[.,]\d+)*", _sem_numeracao(texto))) >= 2:
        return NAO  # valores e datas (linha de tabela), não título
    if _ENDERECO.search(texto):
        return NAO  # endereço de site ou e-mail (lista de referências)
    tamanho = primeira.tamanho
    ocr = primeira.origem == "ocr"
    if not ocr and tamanho < 0.9 * corpo:
        return NAO  # título não tem letra menor que a do texto comum
    grande = tamanho >= max(corpo * 1.15, corpo + 1.0)
    # um pouco maior (sites usam títulos só 10% maiores): sinal fraco; no OCR o tamanho é
    # estimado e não dá para confiar em diferenças pequenas
    pouco_maior = not ocr and tamanho >= corpo * 1.08 and tamanho >= corpo + 0.75
    enorme = tamanho >= corpo * 1.4
    if len(paragrafo) > (5 if enorme else 3):
        return NAO  # parágrafo de texto, não título
    negrito = primeira.negrito and not corpo_negrito
    alta = _caixa_alta(texto)
    numerado = _numerado(texto)
    if texto[-1] in ",;" or (texto[-1] == "." and not numerado and not grande):
        return NAO
    if texto[-1] == ":" and not grande:
        return NAO
    if not enorme and not all(l.sozinha for l in paragrafo):
        return NAO  # várias coisas na mesma altura: tabela, não título
    inicio = texto.lstrip("\"'“‘«([¿¡")[:1]
    if inicio.islower() and not grande:
        return NAO  # continuação de frase
    if seguinte is not None:
        ultima = paragrafo[-1]
        colada = (seguinte.y0 - ultima.y1 <= limite_vao * max(seguinte.tamanho, ultima.tamanho)
                  and abs(seguinte.tamanho - ultima.tamanho) < 0.6)
        if colada and seguinte.texto.lstrip("\"'“‘«([¿¡")[:1].islower():
            return NAO  # a frase continua na linha de baixo ("Natação: ... reduz o" / "impacto")
    if grande:
        return FORTE
    if negrito and (numerado or alta or len(palavras) <= 12):
        return FORTE
    if alta and len(palavras) <= 10 and (numerado or primeira.sozinha):
        return FORTE
    if _profundidade_numeracao(texto) >= 2 and len(palavras) <= 10 and (negrito or alta):
        return FORTE
    if pouco_maior and _feito_de_palavras(texto):
        return FRACO
    return NAO


def achar_titulos(
    paginas: list[list[LinhaTexto]], tamanhos: list[tuple[float, float]], ignorar: set[int] = frozenset()
) -> Optional[Proposta]:
    corpo = _tamanho_do_corpo(paginas)
    negrito_total = sum(len(l.texto) for p in paginas for l in p if l.negrito and len(l.texto) >= 30)
    texto_total = sum(len(l.texto) for p in paginas for l in p if len(l.texto) >= 30) or 1
    corpo_negrito = negrito_total > 0.5 * texto_total
    limite_vao = max(0.6, 1.3 * _vao_entre_linhas(paginas, corpo) + 0.1)

    titulos: list[_Titulo] = []
    for i, linhas in enumerate(paginas):
        if i in ignorar:
            continue
        for paragrafo, seguinte in _paragrafos(linhas, limite_vao):
            forca = _candidato(paragrafo, seguinte, corpo, corpo_negrito, limite_vao)
            if forca == NAO:
                continue
            primeira = paragrafo[0]
            texto = " ".join(l.texto for l in paragrafo)
            estilo = (round(primeira.tamanho * 2) / 2, primeira.negrito and not corpo_negrito, _caixa_alta(texto))
            # um título pode ter duas ou três linhas
            titulos.append(_Titulo(paragrafo, estilo, fraco=forca == FRACO))
    # só a letra um pouco maior (sem negrito nem numeração) vale quando o estilo se repete:
    # uma frase de destaque aparece uma vez; títulos de seção, várias
    por_estilo: Counter = Counter(t.estilo for t in titulos)
    titulos = [t for t in titulos if not t.fraco or por_estilo[t.estilo] >= 3]
    if not titulos:
        return None
    titulos = _juntar_rotulos(titulos)

    paginas_com_texto = max(1, sum(1 for p in paginas if p))
    # estilos frequentes demais (mais de 4 por página) são rótulos ou tabelas, não títulos
    por_estilo = Counter(t.estilo for t in titulos)
    for estilo, quantos in list(por_estilo.items()):
        if quantos > 4 * paginas_com_texto and estilo[0] < corpo * 1.3:
            titulos = [t for t in titulos if t.estilo != estilo]
    if not titulos:
        return None

    # capa: estilos que só aparecem na primeira página (título, autor, instituição).
    # Fica só o maior deles (o título do documento), no nível 1, sem empurrar os outros.
    capa = set()
    fora_da_capa = {t.estilo for t in titulos if t.primeira.pagina > 0}
    so_na_capa = [t for t in titulos if t.primeira.pagina == 0 and t.estilo not in fora_da_capa]
    if so_na_capa and fora_da_capa and paginas_com_texto >= 3:
        titulo_documento = max(so_na_capa, key=lambda t: (t.estilo[0], t.estilo[1], -t.primeira.y0))
        titulos = [t for t in titulos if t not in so_na_capa or t is titulo_documento]
        capa.add(titulo_documento.estilo)
    else:
        primeiro = titulos[0]
        por_estilo = Counter(t.estilo for t in titulos)
        if len(por_estilo) > 1 and por_estilo[primeiro.estilo] == 1 and primeiro.primeira.pagina <= 1:
            capa.add(primeiro.estilo)
    por_estilo = Counter(t.estilo for t in titulos)
    estilos = sorted((e for e in por_estilo if e not in capa), key=lambda e: (-e[0], not e[1], not e[2]))
    # níveis pelo estilo (tamanhos quase iguais com o mesmo negrito contam como um só)
    nivel_do_estilo: dict[tuple, int] = {}
    nivel = 0
    anterior = None
    for estilo in estilos:
        if anterior is None or not (abs(estilo[0] - anterior[0]) < 0.6 and estilo[1] == anterior[1]):
            nivel += 1
        nivel_do_estilo[estilo] = nivel
        anterior = estilo
    for estilo in capa:
        nivel_do_estilo[estilo] = 1

    # numeração decimal manda, quando o documento usa
    profundidades = [_profundidade_numeracao(t.texto) for t in titulos]
    usa_numeracao = sum(1 for p in profundidades if p) >= 0.5 * len(titulos)
    profundidade_do_estilo: dict[tuple, int] = {}
    if usa_numeracao:
        votos: dict[tuple, Counter] = defaultdict(Counter)
        for t, p in zip(titulos, profundidades):
            if p:
                votos[t.estilo][p] += 1
        profundidade_do_estilo = {e: c.most_common(1)[0][0] for e, c in votos.items()}

    niveis = []
    for t, p in zip(titulos, profundidades):
        if usa_numeracao and p:
            niveis.append(p)
        elif usa_numeracao and t.estilo in profundidade_do_estilo:
            niveis.append(profundidade_do_estilo[t.estilo])
        else:
            niveis.append(nivel_do_estilo[t.estilo])

    # muitos títulos para o tamanho do documento: fica só com os níveis de cima
    limite = max(80, int(2.5 * paginas_com_texto))
    while len(titulos) > limite and max(niveis) > 1:
        maior = max(niveis)
        mantidos = [(t, n) for t, n in zip(titulos, niveis) if n < maior]
        titulos = [t for t, _ in mantidos]
        niveis = [n for _, n in mantidos]
    niveis = [min(MAX_NIVEIS, n) for n in niveis]
    # o menor nível usado vira o 1 (por exemplo, quando não há títulos de capítulo)
    menor = min(niveis)
    niveis = [n - menor + 1 for n in niveis]

    marcadores = [Marcador(_limpar_titulo(t.texto), n, t.primeira.pagina, t.primeira.destino)
                  for t, n in zip(titulos, niveis)]
    origens = {l.origem for t in titulos for l in t.linhas}
    como = tr("pelo tamanho e estilo da letra e pela numeração")
    if origens == {"ocr"}:
        como = tr("no texto lido pelo OCR (tamanho da letra e numeração)")
    descricao = tr("Títulos reconhecidos {como}: {v} itens.").format(como=como, v=len(marcadores))
    return Proposta("titulos", descricao, marcadores, [])


def _juntar_rotulos(titulos: list[_Titulo]) -> list[_Titulo]:
    """“Capítulo 1” numa linha e “Introdução” logo abaixo viram “Capítulo 1 – Introdução”."""
    saida: list[_Titulo] = []
    i = 0
    while i < len(titulos):
        atual = titulos[i]
        seguinte = titulos[i + 1] if i + 1 < len(titulos) else None
        if (
            seguinte is not None
            and _ROTULO.match(atual.texto.strip())
            and seguinte.primeira.pagina == atual.primeira.pagina
            and 0 <= seguinte.primeira.y0 - atual.linhas[-1].y1 <= 4 * max(atual.primeira.tamanho, seguinte.primeira.tamanho)
        ):
            rotulo = LinhaTexto(**{**atual.primeira.__dict__, "_norm": None, "_prosa": None})
            rotulo.texto = f"{atual.texto.strip()} – {seguinte.texto}"
            saida.append(_Titulo([rotulo], seguinte.estilo))
            i += 2
            continue
        saida.append(atual)
        i += 1
    return saida


def _limpar_titulo(texto: str) -> str:
    texto = _PONTILHADO.sub(" ", texto.translate(_LIGADURAS))
    texto = " ".join(texto.split()).strip(" .·_-–—")
    return texto[:150] + ("…" if len(texto) > 150 else "")


# ---------------------------------------------------------------- geral


def gerar(
    doc: pymupdf.Document,
    progresso: Optional[Callable[[int, int], None]] = None,
    cancelado: Optional[Callable[[], bool]] = None,
) -> tuple[list[Proposta], list[str]]:
    """Propostas de índice (a mais confiável primeiro) e avisos gerais."""
    paginas, sem_texto, tamanhos = ler_paginas(doc, progresso, cancelado)
    avisos = []
    if sem_texto:
        n = len(sem_texto)
        if n == 1:
            inicio = tr("1 página é só imagem e ainda não passou pelo OCR: os títulos dela ficaram de fora.")
        else:
            inicio = tr("{n} páginas são só imagem e ainda não passaram pelo OCR: os títulos delas ficaram de fora.").format(n=n)
        avisos.append(inicio + tr(" Para incluir, use OCR > Ler texto de todas as páginas e gere de novo."))
    propostas = []
    sumario, paginas_sumario = achar_sumario(paginas, tamanhos)
    if sumario is not None:
        propostas.append(sumario)
    titulos = achar_titulos(paginas, tamanhos, set(paginas_sumario))
    if titulos is not None:
        propostas.append(titulos)
    return propostas, avisos
