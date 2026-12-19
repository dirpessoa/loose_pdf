"""O texto do documento em frases, para ler em voz alta.

Cada frase guarda onde está na página (um retângulo por linha), para a tela
marcar o trecho que está sendo lido. As frases são montadas página a página,
conforme a leitura avança (um documento grande não precisa ser lido todo de
uma vez). Palavras quebradas com hífen no fim da linha são juntadas, e
abreviações comuns ("Sr.", "art.", "nº.") não terminam a frase.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

import pymupdf

MAX_PALAVRAS = 60  # frase muito comprida é dividida numa vírgula (a voz respira e a marca acompanha)
LIMITE_DURO = 90
_FIM = re.compile(r"[.!?…]+[\"'”’»)\]]*$")
_ABREVIACOES = {
    "sr", "sra", "srs", "sras", "dr", "dra", "drs", "dras", "prof", "profa", "art", "arts", "inc", "par",
    "nº", "p", "pp", "pág", "págs", "fl", "fls", "ex", "exa", "obs", "etc.", "cap", "caps", "vol",
    "ed", "eng", "adv", "av", "r", "tel", "cf", "op", "cit", "ltda", "cia", "s.a", "jan", "fev", "mar", "abr",
    "mai", "jun", "jul", "ago", "set", "out", "nov", "dez", "min", "máx", "mín", "aprox", "dir", "esq",
}
_FLAGS = pymupdf.TEXT_MEDIABOX_CLIP | pymupdf.TEXT_PRESERVE_WHITESPACE


@dataclass
class Frase:
    texto: str
    pagina: int
    marcas: list = field(default_factory=list)  # [(página, retângulo sem giro)], um por linha


def _abreviacao(palavra: str) -> bool:
    base = palavra.rstrip(".").lower()
    if len(base) == 1 and base.isalpha():
        return True  # inicial de nome: "J. Silva"
    return base in _ABREVIACOES or (base + ".") in _ABREVIACOES


def _termina_frase(palavra: str, seguinte: Optional[str]) -> bool:
    if not _FIM.search(palavra) or (palavra.endswith(".") and _abreviacao(palavra)):
        return False
    if seguinte is None:
        return True
    primeiro = seguinte.lstrip("\"'“‘«([")[:1]
    return not primeiro or primeiro.isupper() or primeiro.isdigit() or not primeiro.isalpha()


def _juntar_marcas(caixas: list[tuple[int, int, pymupdf.Rect]]) -> list[tuple[int, pymupdf.Rect]]:
    """Um retângulo por linha: (página, número da linha, caixa da palavra) -> (página, retângulo)."""
    por_linha: dict[tuple[int, int], pymupdf.Rect] = {}
    ordem: list[tuple[int, int]] = []
    for pagina, linha, caixa in caixas:
        chave = (pagina, linha)
        if chave in por_linha:
            por_linha[chave] |= caixa
        else:
            por_linha[chave] = pymupdf.Rect(caixa)
            ordem.append(chave)
    return [(k[0], por_linha[k]) for k in ordem]


def frases_da_pagina(pagina: pymupdf.Page, indice: int, a_partir_de_y: float = 0.0,
                     areas: Optional[list] = None) -> list[Frase]:
    """As frases da página: do ponto `a_partir_de_y` para baixo ou, com `areas`, só as palavras
    que ficam dentro delas (o texto escolhido: um retângulo por linha)."""
    palavras = []
    for x0, y0, x1, y1, texto, bloco, linha, _n in pagina.get_text("words", flags=_FLAGS):
        caixa = pymupdf.Rect(x0, y0, x1, y1)
        if areas is not None:
            centro = pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2)
            if not any(pymupdf.Rect(a).contains(centro) for a in areas):
                continue
        elif (y0 + y1) / 2 < a_partir_de_y:
            continue
        texto = texto.replace("­", "").strip()
        if texto:
            palavras.append((texto, bloco, linha, caixa))
    frases: list[Frase] = []
    atual: list[str] = []
    caixas: list[tuple[int, int, pymupdf.Rect]] = []

    def fechar() -> None:
        if atual:
            frases.append(Frase(" ".join(atual), indice, _juntar_marcas(caixas)))
        atual.clear()
        caixas.clear()

    for k, (texto, bloco, linha, caixa) in enumerate(palavras):
        id_linha = bloco * 10000 + linha
        anterior = palavras[k - 1] if k else None
        linha_nova = anterior is not None and (anterior[1], anterior[2]) != (bloco, linha)
        continua = texto[:1].islower()  # começa com minúscula: a frase continua (mesmo em outro bloco)
        if anterior is not None and anterior[1] != bloco and not continua:
            fechar()  # parágrafo ou título novo
        if (atual and linha_nova and continua and atual[-1].endswith("-") and len(atual[-1]) > 2
                and atual[-1][-2].isalpha()):
            atual[-1] = atual[-1][:-1] + texto  # "pala-" + "vra"
        else:
            atual.append(texto)
        caixas.append((indice, id_linha, caixa))
        seguinte = palavras[k + 1] if k + 1 < len(palavras) else None
        mesmo_bloco = seguinte is not None and seguinte[1] == bloco
        if _termina_frase(texto, seguinte[0] if mesmo_bloco else None):
            fechar()
        elif len(atual) >= LIMITE_DURO or (len(atual) >= MAX_PALAVRAS and texto.endswith((",", ";", ":"))):
            fechar()
    fechar()
    return [f for f in frases if any(c.isalnum() for c in f.texto)]


class Leitura:
    """As frases a ler, montadas página a página conforme a leitura avança."""

    def __init__(self, doc: pymupdf.Document, pagina: int, y: float = 0.0,
                 areas: Optional[list] = None) -> None:
        """Lê da página `pagina` (a partir da altura `y`) até o fim; ou, com `areas`, só o texto
        escolhido nessa página (um retângulo por linha)."""
        self.doc = doc
        self.frases: list[Frase] = []
        self.sem_texto: list[int] = []  # páginas puladas por não ter texto
        self._proxima = pagina
        self._y = y
        self._areas = areas
        self._acabou = False

    def _ler_mais(self) -> None:
        while not self._acabou:
            if self._areas is not None:
                indice = self._proxima
                self.frases.extend(frases_da_pagina(self.doc[indice], indice, areas=self._areas))
                self._acabou = True
                return
            if self._proxima >= self.doc.page_count:
                self._acabou = True
                return
            indice = self._proxima
            self._proxima += 1
            novas = frases_da_pagina(self.doc[indice], indice, self._y)
            self._y = 0.0
            if not novas and not self.doc[indice].get_text("text", flags=_FLAGS).strip():
                self.sem_texto.append(indice)
            if novas:
                self.frases.extend(novas)
                return

    def frase(self, n: int) -> Optional[Frase]:
        while n >= len(self.frases) and not self._acabou:
            self._ler_mais()
        return self.frases[n] if 0 <= n < len(self.frases) else None
