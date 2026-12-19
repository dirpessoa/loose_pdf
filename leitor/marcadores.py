"""Marcadores do PDF (o "índice" que aparece ao lado das páginas, em níveis).

Ficam gravados no próprio PDF, no formato padrão (outline): qualquer leitor
mostra. Aqui eles viram uma lista simples, em ordem, cada um com seu nível
(1 = principal, 2 = dentro do anterior de nível 1, e assim por diante).

O destino de cada marcador é uma página e um ponto nela (em coordenadas da
página sem giro, as mesmas do resto do programa). Marcadores que apontam para
fora do documento (endereço da internet, outro arquivo) são mantidos como
estão, mas o programa não os abre.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Iterable, Optional, Sequence

import pymupdf
from leitor.idioma import tr  # noqa: E402

MAX_NIVEL = 12
_ESTILOS = ("color", "bold", "italic")


@dataclass
class Marcador:
    titulo: str
    nivel: int = 1
    pagina: int = -1  # índice da página (0 = primeira); -1 = sem página
    ponto: Optional[tuple[float, float]] = None  # destino na página, sem giro (x, y)
    recolhido: bool = False  # filhos escondidos na árvore
    extras: dict = field(default_factory=dict)  # cor, negrito, itálico; "destino" = link para fora

    @property
    def externo(self) -> bool:
        """Aponta para fora do documento (endereço, outro arquivo...)."""
        return "destino" in self.extras

    @property
    def tem_destino(self) -> bool:
        return self.pagina >= 0 and not self.externo


def _ponto_sem_giro(doc: pymupdf.Document, pagina: int, ponto) -> Optional[tuple[float, float]]:
    if ponto is None or not (0 <= pagina < doc.page_count):
        return None
    p = pymupdf.Point(ponto) * doc[pagina].derotation_matrix
    return (round(p.x, 2), round(p.y, 2))


def _destino_nomeado(doc: pymupdf.Document, nome: str, pagina: int) -> tuple[int, Optional[tuple[float, float]]]:
    try:
        resolvido = doc.resolve_link("#" + nome)
    except Exception:  # noqa: BLE001
        resolvido = None
    if resolvido and 0 <= resolvido[0] < doc.page_count:
        return resolvido[0], _ponto_sem_giro(doc, resolvido[0], (resolvido[1], resolvido[2]))
    return (pagina if 0 <= pagina < doc.page_count else -1), None


def ler(doc: pymupdf.Document) -> list[Marcador]:
    """Marcadores do documento, em ordem."""
    saida = []
    for item in doc.get_toc(simple=False):
        nivel, titulo, pagina1, destino = item[0], item[1], item[2], (item[3] if len(item) > 3 else {})
        tipo = destino.get("kind", pymupdf.LINK_GOTO)
        extras = {k: destino[k] for k in _ESTILOS if k in destino}
        marcador = Marcador(" ".join(str(titulo).split()), int(nivel), recolhido=bool(destino.get("collapse")))
        if tipo == pymupdf.LINK_GOTO and pagina1 > 0:
            marcador.pagina = pagina1 - 1
            marcador.ponto = _ponto_sem_giro(doc, marcador.pagina, destino.get("to"))
        elif tipo == pymupdf.LINK_NAMED and destino.get("nameddest"):
            # destino com nome (comum em PDFs do LaTeX): vira página e ponto
            marcador.pagina, marcador.ponto = _destino_nomeado(doc, destino["nameddest"], pagina1 - 1)
        elif tipo not in (pymupdf.LINK_GOTO, pymupdf.LINK_NONE):
            extras["destino"] = {k: v for k, v in destino.items() if k not in ("xref", "collapse", *_ESTILOS)}
        marcador.extras = extras
        saida.append(marcador)
    return normalizar_niveis(saida)


def normalizar_niveis(lista: Sequence[Marcador]) -> list[Marcador]:
    """Garante uma árvore válida: o primeiro no nível 1 e nenhum pulo de mais de um nível."""
    saida = []
    anterior = 0
    for m in lista:
        nivel = max(1, min(int(m.nivel), anterior + 1, MAX_NIVEL))
        saida.append(m if nivel == m.nivel else replace(m, nivel=nivel))
        anterior = nivel
    return saida


def tem_filhos(lista: Sequence[Marcador], i: int) -> bool:
    return i + 1 < len(lista) and lista[i + 1].nivel > lista[i].nivel


def fim_da_subarvore(lista: Sequence[Marcador], i: int) -> int:
    """Posição logo depois do último descendente do marcador i."""
    j = i + 1
    while j < len(lista) and lista[j].nivel > lista[i].nivel:
        j += 1
    return j


def para_toc(doc: pymupdf.Document, lista: Sequence[Marcador]) -> list[list]:
    """Converte para o formato do PyMuPDF (set_toc)."""
    lista = normalizar_niveis(lista)
    toc = []
    pais: list[Marcador] = []  # caminho até o item atual
    for i, m in enumerate(lista):
        while len(pais) >= m.nivel:
            pais.pop()
        pai = pais[-1] if pais else None
        pais.append(m)
        titulo = " ".join(m.titulo.split()) or tr("(sem título)")
        if m.externo:
            original = m.extras["destino"]
            tipo = original.get("kind")
            if tipo == pymupdf.LINK_URI:
                destino = {"kind": tipo, "uri": original.get("uri", "")}
            elif tipo == pymupdf.LINK_LAUNCH:
                destino = {"kind": tipo, "file": original.get("file", "")}
            elif tipo == pymupdf.LINK_GOTOR:
                destino = {"kind": tipo, "file": original.get("file", ""), "page": max(0, int(original.get("page", 0)))}
            else:
                destino = {"kind": pymupdf.LINK_NONE}
            pagina1 = -1
        elif 0 <= m.pagina < doc.page_count:
            destino = {"kind": pymupdf.LINK_GOTO, "zoom": 0}
            if m.ponto is not None:
                destino["to"] = pymupdf.Point(m.ponto) * doc[m.pagina].rotation_matrix
            pagina1 = m.pagina + 1
        else:
            destino = {"kind": pymupdf.LINK_NONE}
            pagina1 = -1
        for chave in _ESTILOS:
            if chave in m.extras:
                destino[chave] = m.extras[chave]
        # no PyMuPDF, "collapse" vai em cada filho e fecha o pai dele
        if pai is not None and pai.recolhido:
            destino["collapse"] = True
        toc.append([m.nivel, titulo, pagina1, destino])
    return toc


def gravar(doc: pymupdf.Document, lista: Sequence[Marcador]) -> None:
    """Troca todos os marcadores do documento pelos da lista."""
    toc = para_toc(doc, lista)
    try:
        doc.set_toc(toc, collapse=0)  # 0: quem decide o que fica fechado é cada marcador
    except Exception:  # noqa: BLE001 - destino estranho (de outro programa): grava sem ele
        for item in toc:
            if item[3].get("kind") not in (pymupdf.LINK_GOTO, pymupdf.LINK_NONE, pymupdf.LINK_URI):
                item[3] = {k: v for k, v in item[3].items() if k == "collapse"} | {"kind": pymupdf.LINK_NONE}
                item[2] = -1
        doc.set_toc(toc, collapse=0)


def remover(lista: Sequence[Marcador], indices: Iterable[int], levar_filhos: bool = False) -> list[Marcador]:
    """Tira os marcadores das posições dadas.

    Com levar_filhos=False, os filhos de um marcador removido sobem um nível e
    ficam no lugar dele. Com levar_filhos=True, o galho inteiro sai.
    """
    alvo = set(indices)
    if levar_filhos:
        for i in sorted(alvo):
            alvo.update(range(i, fim_da_subarvore(lista, i)))
        return normalizar_niveis([m for i, m in enumerate(lista) if i not in alvo])
    saida: list[Marcador] = []
    pilha: list[int] = []  # níveis dos removidos cujo galho ainda não terminou
    for i, m in enumerate(lista):
        while pilha and m.nivel <= pilha[-1]:
            pilha.pop()
        if i in alvo:
            pilha.append(m.nivel)
            continue
        subir = len(pilha)  # cada "pai" removido faz o item subir um nível
        saida.append(replace(m, nivel=m.nivel - subir) if subir else m)
    return normalizar_niveis(saida)


def com_paginas_deslocadas(lista: Sequence[Marcador], deslocamento: int, nivel_extra: int = 0) -> list[Marcador]:
    """Cópia dos marcadores com as páginas somadas a `deslocamento` e os níveis aumentados."""
    saida = []
    for m in lista:
        pagina = m.pagina + deslocamento if m.pagina >= 0 else m.pagina
        saida.append(replace(m, pagina=pagina, nivel=m.nivel + nivel_extra, extras=dict(m.extras)))
    return saida


def inserir_grupo(lista: Sequence[Marcador], grupo: Sequence[Marcador]) -> list[Marcador]:
    """Põe um grupo de marcadores (começando no nível 1) no lugar certo pela ordem das páginas."""
    if not grupo:
        return list(lista)
    primeira = grupo[0].pagina
    posicao = len(lista)
    for i, m in enumerate(lista):
        if m.nivel == 1 and m.tem_destino and m.pagina >= primeira:
            posicao = i
            break
    return normalizar_niveis(list(lista[:posicao]) + list(grupo) + list(lista[posicao:]))


def posicao_por_ordem(lista: Sequence[Marcador], pagina: int, y: float) -> int:
    """Posição, no nível 1, para um marcador novo em (pagina, y), seguindo a ordem do documento."""
    for i, m in enumerate(lista):
        if m.nivel != 1 or not m.tem_destino:
            continue
        y_m = m.ponto[1] if m.ponto else 0.0
        if (m.pagina, y_m) > (pagina, y):
            return i
    return len(lista)

