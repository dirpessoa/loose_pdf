"""Comparar duas versões de um documento, pelo texto.

Como funciona:
1. Lê as palavras das duas versões, na ordem do texto, página por página.
   Palavras quebradas com hífen no fim da linha são juntadas ("pala-" + "vra");
   diferenças só de espaço, de quebra de linha, de aspas curvas ou retas e de
   ligaduras (ﬁ/fi) não contam.
2. Compara linha a linha (rápido: acha os trechos iguais).
3. Dentro de cada trecho diferente, compara palavra a palavra: acha só as
   palavras que mudaram, mesmo que o parágrafo tenha sido refeito com outras
   quebras de linha.

O resultado é uma lista de diferenças, do ponto de vista do documento aberto:
"mudou" (o texto daqui está diferente no outro arquivo), "só neste" (está aqui e
não no outro) e "só no outro" (está no outro e falta aqui). Imagens e desenhos
não são comparados.
"""
from __future__ import annotations

import difflib
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import pymupdf
from leitor.idioma import tr  # noqa: E402

MUDOU, SO_AQUI, SO_NO_OUTRO = "mudou", "so_aqui", "so_no_outro"
NOMES = {MUDOU: tr("Mudou"), SO_AQUI: tr("Só neste"), SO_NO_OUTRO: tr("Só no outro")}
MAX_DIFERENCAS = 2000  # depois disso, os documentos são diferentes demais para listar tudo
MAX_PALAVRAS_TRECHO = 100000  # trecho diferente grande demais para comparar palavra a palavra
JUNTAR_ATE = 2  # diferenças separadas por até 2 palavras iguais viram uma só ("é de 30" -> "será de 45")
_FLAGS = pymupdf.TEXT_MEDIABOX_CLIP  # sem TEXT_PRESERVE_LIGATURES: "ﬁ" vira "fi"
_TROCAS = str.maketrans({"‘": "'", "’": "'", "‚": "'", "“": '"', "”": '"', "„": '"', "–": "-", "—": "-",
                         "­": None, "​": None, "﻿": None})


class ComparacaoCancelada(Exception):
    pass


@dataclass(slots=True)
class Palavra:
    texto: str
    chave: str  # como é comparada
    linha: int  # número da linha no documento inteiro
    caixas: list  # [(página, retângulo sem giro)]; duas, se a palavra foi juntada pelo hífen


@dataclass
class Diferenca:
    tipo: str  # MUDOU, SO_AQUI, SO_NO_OUTRO
    texto_aqui: str
    texto_outro: str
    marcas: list  # [(página, retângulo)] neste documento; para "só no outro", um tracinho onde falta o texto
    marcas_outro: list  # [(página, retângulo)] no outro arquivo

    @property
    def pagina(self) -> int:
        return self.marcas[0][0] if self.marcas else -1

    @property
    def pagina_outro(self) -> int:
        return self.marcas_outro[0][0] if self.marcas_outro else -1

    def invertida(self) -> "Diferenca":
        tipo = {SO_AQUI: SO_NO_OUTRO, SO_NO_OUTRO: SO_AQUI}.get(self.tipo, self.tipo)
        return Diferenca(tipo, self.texto_outro, self.texto_aqui, self.marcas_outro, self.marcas)


@dataclass
class Resultado:
    diferencas: list[Diferenca] = field(default_factory=list)
    palavras_aqui: int = 0
    palavras_outro: int = 0
    iguais: int = 0  # palavras iguais nas duas versões
    sem_texto_aqui: list[int] = field(default_factory=list)  # páginas sem texto (escaneadas?)
    sem_texto_outro: list[int] = field(default_factory=list)
    cortado: bool = False  # diferenças demais: a lista parou em MAX_DIFERENCAS

    @property
    def parecenca(self) -> float:
        """Quanto do texto é igual (0 a 1)."""
        total = self.palavras_aqui + self.palavras_outro
        return 1.0 if total == 0 else 2 * self.iguais / total

    def contagem(self) -> dict[str, int]:
        saida = {MUDOU: 0, SO_AQUI: 0, SO_NO_OUTRO: 0}
        for d in self.diferencas:
            saida[d.tipo] += 1
        return saida

    def invertido(self) -> "Resultado":
        """O mesmo resultado visto do outro arquivo (a ordem já é a do texto do outro: a comparação
        anda junto nos dois)."""
        diferencas = [d.invertida() for d in self.diferencas]
        return Resultado(diferencas, self.palavras_outro, self.palavras_aqui, self.iguais,
                         self.sem_texto_outro, self.sem_texto_aqui, self.cortado)


def chave(texto: str) -> str:
    return unicodedata.normalize("NFKC", texto).translate(_TROCAS).strip()


def palavras(
    doc: pymupdf.Document, progresso: Optional[Callable[[int, int], None]] = None,
    cancelado: Optional[Callable[[], bool]] = None,
) -> tuple[list[Palavra], list[int]]:
    """As palavras do documento, na ordem do texto, e as páginas sem texto."""
    saida: list[Palavra] = []
    sem_texto: list[int] = []
    linha = 0
    for indice in range(doc.page_count):
        if cancelado and cancelado():
            raise ComparacaoCancelada()
        lista = doc[indice].get_text("words", flags=_FLAGS)
        if not lista:
            sem_texto.append(indice)
        anterior = None
        for x0, y0, x1, y1, texto, bloco, numero_linha, _n in lista:
            if (bloco, numero_linha) != anterior:
                linha += 1
                anterior = (bloco, numero_linha)
                comeco_de_linha = True
            else:
                comeco_de_linha = False
            k = chave(texto)
            if not k:
                continue
            caixa = (indice, pymupdf.Rect(x0, y0, x1, y1))
            ultima = saida[-1] if saida else None
            if (comeco_de_linha and ultima is not None and ultima.linha == linha - 1 and len(ultima.chave) > 1
                    and ultima.chave.endswith("-") and ultima.chave[-2].isalpha() and k[:1].islower()):
                # palavra quebrada no fim da linha anterior: "pala-" + "vra"
                ultima.texto = ultima.texto[:-1] + texto
                ultima.chave = ultima.chave[:-1] + k
                ultima.caixas.append(caixa)
                continue
            saida.append(Palavra(texto, k, linha, [caixa]))
        if progresso:
            progresso(indice + 1, doc.page_count)
    return saida, sem_texto


def _linhas(lista: list[Palavra]) -> tuple[list[str], list[int]]:
    """O texto (chaves) de cada linha e onde cada linha começa na lista de palavras."""
    textos: list[str] = []
    inicios: list[int] = []
    atual = None
    for i, p in enumerate(lista):
        if p.linha != atual:
            atual = p.linha
            inicios.append(i)
            textos.append(p.chave)
        else:
            textos[-1] += " " + p.chave
    inicios.append(len(lista))
    return textos, inicios


def _trechos(a: list[Palavra], b: list[Palavra], cancelado) -> list[tuple[int, int, int, int]]:
    """Trechos diferentes (a1, a2, b1, b2), em ordem: linha a linha e, dentro deles, palavra a palavra."""
    linhas_a, inicio_a = _linhas(a)
    linhas_b, inicio_b = _linhas(b)
    saida: list[tuple[int, int, int, int]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, linhas_a, linhas_b).get_opcodes():
        if cancelado and cancelado():
            raise ComparacaoCancelada()
        if tag == "equal":
            continue
        a1, a2, b1, b2 = inicio_a[i1], inicio_a[i2], inicio_b[j1], inicio_b[j2]
        if a1 == a2 or b1 == b2 or max(a2 - a1, b2 - b1) > MAX_PALAVRAS_TRECHO:
            saida.append((a1, a2, b1, b2))
            continue
        chaves_a = [p.chave for p in a[a1:a2]]
        chaves_b = [p.chave for p in b[b1:b2]]
        for tag2, k1, k2, l1, l2 in difflib.SequenceMatcher(None, chaves_a, chaves_b).get_opcodes():
            if tag2 != "equal":
                saida.append((a1 + k1, a1 + k2, b1 + l1, b1 + l2))
    return saida


def _juntar(trechos: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    """Junta diferenças separadas por pouquíssimas palavras iguais (uma frase vira um item só)."""
    saida: list[list[int]] = []
    for a1, a2, b1, b2 in trechos:
        if saida:
            ultimo = saida[-1]
            vao_a, vao_b = a1 - ultimo[1], b1 - ultimo[3]
            if vao_a == vao_b and 0 <= vao_a <= JUNTAR_ATE:
                ultimo[1], ultimo[3] = a2, b2
                continue
        saida.append([a1, a2, b1, b2])
    return [tuple(t) for t in saida]


def _marcas(lista: list[Palavra]) -> list[tuple[int, pymupdf.Rect]]:
    """Um retângulo por linha (juntando as palavras da mesma linha)."""
    por_linha: dict[tuple[int, int], pymupdf.Rect] = {}
    ordem: list[tuple[int, int]] = []
    for p in lista:
        for n, (pagina, caixa) in enumerate(p.caixas):
            chave_linha = (pagina, p.linha + n)
            if chave_linha in por_linha:
                por_linha[chave_linha] |= caixa
            else:
                por_linha[chave_linha] = pymupdf.Rect(caixa)
                ordem.append(chave_linha)
    return [(k[0], por_linha[k]) for k in ordem]


def _onde_falta(lista: list[Palavra], i: int) -> list[tuple[int, pymupdf.Rect]]:
    """Um tracinho vertical no lugar em que falta o texto: depois da palavra anterior (ou antes da seguinte)."""
    if i > 0:
        pagina, c = lista[i - 1].caixas[-1]
        return [(pagina, pymupdf.Rect(c.x1, c.y0, c.x1 + 2, c.y1))]
    if lista:
        pagina, c = lista[0].caixas[0]
        return [(pagina, pymupdf.Rect(c.x0 - 2, c.y0, c.x0, c.y1))]
    return []


def _texto(lista: list[Palavra]) -> str:
    return " ".join(p.texto for p in lista)


def comparar(a: list[Palavra], b: list[Palavra], sem_texto_a: Optional[list[int]] = None,
             sem_texto_b: Optional[list[int]] = None, cancelado: Optional[Callable[[], bool]] = None) -> Resultado:
    """Compara as palavras deste documento (a) com as do outro (b)."""
    resultado = Resultado(palavras_aqui=len(a), palavras_outro=len(b), sem_texto_aqui=list(sem_texto_a or []),
                          sem_texto_outro=list(sem_texto_b or []))
    trechos = _trechos(a, b, cancelado)
    diferentes_a = sum(a2 - a1 for a1, a2, _b1, _b2 in trechos)
    resultado.iguais = len(a) - diferentes_a
    for a1, a2, b1, b2 in _juntar(trechos):
        if len(resultado.diferencas) >= MAX_DIFERENCAS:
            resultado.cortado = True
            break
        aqui, outro = a[a1:a2], b[b1:b2]
        tipo = MUDOU if (aqui and outro) else (SO_AQUI if aqui else SO_NO_OUTRO)
        resultado.diferencas.append(Diferenca(
            tipo, _texto(aqui), _texto(outro),
            _marcas(aqui) if aqui else _onde_falta(a, a1),
            _marcas(outro) if outro else _onde_falta(b, b1),
        ))
    return resultado


def resumo(texto: str, limite: int = 90) -> str:
    texto = " ".join(texto.split())
    return texto if len(texto) <= limite else texto[: limite - 1].rstrip() + "…"


def relatorio(resultado: Resultado, nome_aqui: str, nome_outro: str) -> str:
    """As diferenças em Markdown, página por página (deste documento)."""
    contagem = resultado.contagem()
    partes = [
        tr("# Comparação: “{nome_aqui}” × “{nome_outro}”").format(nome_aqui=nome_aqui, nome_outro=nome_outro),
        tr("Feita em {v:%d/%m/%Y %H:%M}. Texto {v2}% igual.").format(v=datetime.now(), v2=round(100 * resultado.parecenca)),
        tr("{v} diferença(s): {v2} trecho(s) mudaram, {v3} só em “{nome_aqui}”, {v4} só em “{nome_outro}”.").format(v=len(resultado.diferencas), v2=contagem[MUDOU], v3=contagem[SO_AQUI], nome_aqui=nome_aqui, v4=contagem[SO_NO_OUTRO], nome_outro=nome_outro),
    ]
    if resultado.cortado:
        partes.append(tr("*Os documentos são muito diferentes: a lista mostra só as primeiras {MAX_DIFERENCAS}.*").format(MAX_DIFERENCAS=MAX_DIFERENCAS))
    pagina = None
    for d in resultado.diferencas:
        if d.pagina != pagina:
            pagina = d.pagina
            partes.append(tr("## Página {v} de “{nome_aqui}”").format(v=pagina + 1, nome_aqui=nome_aqui) if pagina >= 0 else tr("## Fora de “{nome_aqui}”").format(nome_aqui=nome_aqui))
        onde_outro = tr(" (pág. {v})").format(v=d.pagina_outro + 1) if d.pagina_outro >= 0 else ""
        if d.tipo == MUDOU:
            partes.append(tr("- **Mudou.** Em “{nome_aqui}”: “{texto_aqui}”\n  Em “{nome_outro}”{onde_outro}: “{texto_outro}”").format(nome_aqui=nome_aqui, texto_aqui=d.texto_aqui, nome_outro=nome_outro, onde_outro=onde_outro, texto_outro=d.texto_outro))
        elif d.tipo == SO_AQUI:
            partes.append(tr("- **Só em “{nome_aqui}”:** “{texto_aqui}”").format(nome_aqui=nome_aqui, texto_aqui=d.texto_aqui))
        else:
            partes.append(tr("- **Só em “{nome_outro}”**{onde_outro}: “{texto_outro}”").format(nome_outro=nome_outro, onde_outro=onde_outro, texto_outro=d.texto_outro))
    return "\n\n".join(partes) + "\n"


@dataclass
class Comparacao:
    """Uma comparação feita numa aba (para o painel de diferenças e os destaques na página)."""

    nome_outro: str
    caminho_outro: Optional[Path]
    resultado: Resultado
    palavras_aqui: list[Palavra]
    palavras_outro: list[Palavra]
    versao: int  # versão das páginas do documento quando foi feita (para saber se precisa refazer)
    atual: Optional[int] = None  # diferença escolhida na lista
    aba_outra: object = field(default=None, repr=False)  # a aba do outro documento, se ele estava aberto

    def invertida(self, nome_aqui: str, caminho_aqui: Optional[Path], versao: int) -> "Comparacao":
        return Comparacao(nome_aqui, caminho_aqui, self.resultado.invertido(), self.palavras_outro,
                          self.palavras_aqui, versao)
