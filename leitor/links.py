"""Links das páginas: onde ficam e para onde levam.

Os links internos (para outro ponto do documento, como os da página de
sumário) são seguidos com um clique. Os que levam para fora (endereço da
internet, outro arquivo, programa) não são abertos pelo programa, por
segurança: ele só mostra o endereço, que dá para copiar.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import pymupdf
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

INTERNO, SITE, ARQUIVO = "interno", "site", "arquivo"


@dataclass
class Link:
    area: pymupdf.Rect  # na página como ela aparece (já girada), em pontos
    tipo: str = INTERNO
    pagina: int = -1  # destino interno (0 = primeira página)
    ponto: Optional[tuple[float, float]] = None  # destino na página, sem giro
    endereco: str = ""  # destino externo: endereço da internet ou nome do arquivo

    @property
    def interno(self) -> bool:
        return self.tipo == INTERNO and self.pagina >= 0

    def descricao(self) -> str:
        """Texto curto para a dica do mouse."""
        if self.interno:
            return tr("Ir para a página {v}").format(v=self.pagina + 1)
        if self.tipo == SITE:
            return tr("Link para fora do documento (não é aberto pelo programa):\n{endereco}").format(endereco=self.endereco)
        return tr("Link para outro arquivo ou programa (não é aberto pelo programa):\n{endereco}").format(endereco=self.endereco)


def _ponto_sem_giro(doc: pymupdf.Document, pagina: int, ponto) -> Optional[tuple[float, float]]:
    """O destino dos links vem na página de destino como ela aparece; o programa usa sem giro."""
    if ponto is None or not (0 <= pagina < doc.page_count):
        return None
    p = pymupdf.Point(ponto) * doc[pagina].derotation_matrix
    return (round(p.x, 2), round(p.y, 2))


def _destino_com_nome(doc: pymupdf.Document, nome: str) -> tuple[int, Optional[tuple[float, float]]]:
    try:
        resolvido = doc.resolve_link("#" + nome)
    except Exception:  # noqa: BLE001 - destino quebrado: o link fica sem efeito
        resolvido = None
    if resolvido and 0 <= resolvido[0] < doc.page_count:
        return resolvido[0], _ponto_sem_giro(doc, resolvido[0], (resolvido[1], resolvido[2]))
    return -1, None


def ler(doc: pymupdf.Document, indice: int) -> list[Link]:
    """Links da página, com o destino já resolvido."""
    saida: list[Link] = []
    for dados in doc[indice].get_links():
        area = pymupdf.Rect(dados.get("from", (0, 0, 0, 0)))
        if area.is_empty:
            continue
        tipo = dados.get("kind", pymupdf.LINK_NONE)
        if tipo in (pymupdf.LINK_GOTO, pymupdf.LINK_NAMED):
            pagina = dados.get("page")
            pagina = int(pagina) if pagina is not None else -1
            nome = str(dados.get("nameddest") or dados.get("name") or "")
            if tipo == pymupdf.LINK_NAMED and nome:
                # destino com nome (PDFs do LaTeX): o "to" que vem na lista usa outra referência
                # de altura (de baixo para cima); o resolve_link dá o ponto certo
                resolvido, ponto = _destino_com_nome(doc, nome)
                if resolvido >= 0:
                    pagina = resolvido
            else:
                ponto = _ponto_sem_giro(doc, pagina, dados.get("to")) if pagina >= 0 else None
            if 0 <= pagina < doc.page_count:
                saida.append(Link(area, INTERNO, pagina, ponto))
        elif tipo == pymupdf.LINK_URI:
            saida.append(Link(area, SITE, endereco=str(dados.get("uri", ""))))
        elif tipo in (pymupdf.LINK_LAUNCH, pymupdf.LINK_GOTOR):
            saida.append(Link(area, ARQUIVO, endereco=str(dados.get("file", "") or dados.get("uri", ""))))
    return saida


def link_em(links: list[Link], x: float, y: float) -> Optional[Link]:
    """O link sob o ponto (na página como ela aparece). Se houver vários, o menor."""
    achados = [l for l in links if l.area.x0 <= x <= l.area.x1 and l.area.y0 <= y <= l.area.y1]
    return min(achados, key=lambda l: l.area.width * l.area.height) if achados else None
