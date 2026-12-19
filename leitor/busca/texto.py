"""Texto para a busca: tira acentos, separa os termos e acha a forma no singular.

A busca não diferencia maiúsculas nem acentos: "Condomínio", "condominio" e
"CONDOMÍNIO" viram o mesmo termo "condominio".
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

# letras seguidas, ou números (com ponto e vírgula no meio: 8.900,00 fica inteiro)
_TERMO = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+")
# caracteres invisíveis que alguns PDFs põem no meio das palavras
_INVISIVEIS = dict.fromkeys(map(ord, "­​‌‍⁠﻿"), None)
HIFENS = "-­‐‑"

# palavras muito comuns, que não ajudam a achar o assunto (já sem acento)
PALAVRAS_VAZIAS = frozenset(
    """
    a à ao aos as o os um uma uns umas de da das do dos dum duma em na nas no nos num numa
    por pela pelas pelo pelos para pra com sem sob sobre entre ate apos ante contra desde
    e ou mas nem que se como quando onde porque pois ja nao sim mais menos muito muita muitos
    muitas tambem so ser e sao foi foram era eram esta estao estava este estes estas esse essa
    esses essas aquele aquela aqueles aquelas isto isso aquilo ele ela eles elas eu tu voce
    voces nos vos me te lhe lhes seu sua seus suas meu minha meus minhas nosso nossa nossos
    nossas qual quais quem cujo cuja cujos cujas todo toda todos todas outro outra outros
    outras mesmo mesma mesmos mesmas ha ter tem tinha sido sera seria cada qualquer quaisquer
    tal tais lo la los las nuns
    """.split()
)

# palavras que terminam em "s" mas já estão no singular (ou não mudam)
_INVARIAVEIS = frozenset(
    """
    mais menos demais jamais pais pires lapis tenis onibus virus bonus campus corpus onus
    status atlas gas oasis tres seis dois pois depois apos atras alias atraves nos vos
    deus adeus cais mes portugues ingles frances japones chines holandes escoces ves
    simples res ex quites antes talvez assim ainda
    """.split()
)

# plurais em "-eis" que vêm de "-il" (os outros vêm de "-el": papéis, imóveis)
_EIS_IL = {
    "uteis": "util", "inuteis": "inutil", "faceis": "facil", "dificeis": "dificil",
    "ageis": "agil", "frageis": "fragil", "doceis": "docil", "habeis": "habil", "fosseis": "fossil",
    "volateis": "volatil", "versateis": "versatil", "projeteis": "projetil", "portateis": "portatil",
}
_PLURAIS_ESPECIAIS = {"meses": "mes", "paises": "pais", "deuses": "deus", "gases": "gas", "maes": "mae", "caes": "cao",
                      "paes": "pao", "irmaos": "irmao", "maos": "mao", "graos": "grao", "orgaos": "orgao",
                      "cidadaos": "cidadao", "cristaos": "cristao", "vaos": "vao", "chaos": "chao"}


def limpar(texto: str) -> str:
    """Tira caracteres invisíveis (hífen opcional, espaços de largura zero)."""
    return texto.translate(_INVISIVEIS)


@lru_cache(maxsize=100_000)
def sem_acentos(texto: str) -> str:
    """Minúsculas e sem acentos: "Ação" -> "acao". Também desfaz ligaduras ("ﬁ" -> "fi")."""
    decomposto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c)).casefold()


def termos_com_posicao(texto: str) -> list[tuple[str, int, int]]:
    """Termos (sem acento) com a posição de início e fim no texto dado."""
    return [(sem_acentos(m.group()), m.start(), m.end()) for m in _TERMO.finditer(texto)]


def termos(texto: str) -> list[str]:
    """Termos da frase, sem acentos: "Prazo de entrega!" -> ["prazo", "de", "entrega"]."""
    return [t for t, _, _ in termos_com_posicao(limpar(texto))]


def vazia(termo: str) -> bool:
    return termo in PALAVRAS_VAZIAS


@lru_cache(maxsize=200_000)
def singular(termo: str) -> str:
    """Forma no singular de um termo sem acento (regras do português, com exceções).

    "contratos" -> "contrato", "reunioes" -> "reuniao", "alugueis" -> "aluguel",
    "imoveis" -> "imovel", "uteis" -> "util", "homens" -> "homem", "mulheres" -> "mulher".
    """
    t = termo
    if len(t) <= 3 or not t.endswith("s") or t in _INVARIAVEIS or not t.isalpha():
        return t
    if t in _PLURAIS_ESPECIAIS:
        return _PLURAIS_ESPECIAIS[t]
    if t.endswith(("oes", "aes")):
        return t[:-3] + "ao"
    if t.endswith("ais") and len(t) > 4:
        return t[:-3] + "al"
    if t.endswith("eis") and len(t) > 4:
        return _EIS_IL.get(t, t[:-3] + "el")
    if t.endswith("ois") and len(t) > 5:
        return t[:-3] + "ol"
    if t.endswith("ns"):
        return t[:-2] + "m"
    if t.endswith(("res", "les")) and len(t) > 4 and t[-4] in "aeiou":
        return t[:-2]  # mulheres -> mulher, valores -> valor, males -> mal
    if t.endswith("zes"):
        return t[:-2]  # vezes -> vez, luzes -> luz
    return t[:-1]  # contratos -> contrato, propostas -> proposta, entregues -> entregue
