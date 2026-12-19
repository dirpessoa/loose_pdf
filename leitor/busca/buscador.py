"""Busca em três camadas.

1. Exatas: a expressão como foi digitada (sem diferenciar maiúsculas e acentos).
2. Variações e sinônimos: outras formas da palavra ("prazo" acha "prazos";
   "contrato" acha "contratação"), sinônimos ("multa" acha "pena") e, quando a
   busca tem várias palavras, trechos em que todas aparecem perto umas das
   outras, mesmo fora de ordem.
3. Por significado: trechos sobre o mesmo assunto, mesmo sem nenhuma das
   palavras (precisa do modelo de significado e dos vetores do documento).
"""
from __future__ import annotations

import html
import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional

from leitor.busca.indice import IndiceDocumento, PaginaIndice, Ret
from leitor.busca.radical import radical
from leitor.busca.texto import limpar, singular, termos, termos_com_posicao, vazia
from leitor.idioma import tr  # noqa: E402

if TYPE_CHECKING:
    import numpy as np

    from leitor.busca.sinonimos import Sinonimos

EXATA, PARECIDA, SIGNIFICADO = "exata", "parecida", "significado"
NOMES_GRUPOS = {EXATA: tr("Exatas"), PARECIDA: tr("Variações e sinônimos"), SIGNIFICADO: tr("Por significado")}

LIMITE_EXATAS = 500
LIMITE_PARECIDAS = 300
LIMITE_SIGNIFICADO = 10
JANELA = 20  # termos: distância máxima entre as palavras de um mesmo resultado
CONTEXTO = 8  # palavras mostradas antes e depois do que foi achado
PALAVRAS_TRECHO_SIGNIFICADO = 32
NOTA_MINIMA = 0.80  # parecença mínima (0 a 1) para um trecho entrar em "Por significado"
FAIXA = 0.04  # no máximo tanto abaixo do melhor trecho do documento
DESVIOS = 1.25  # e tantos desvios-padrão acima da média dos trechos do documento


@dataclass
class Alternativa:
    termos: tuple[str, ...]  # sequência de termos (uma palavra ou uma expressão)
    tipo: str  # "exato", "variação" ou "sinônimo"
    rotulo: str  # como mostrar ("pena")


@dataclass
class Conceito:
    termo: str  # termo da busca, sem acento ("reuniao")
    alternativas: list[Alternativa] = field(default_factory=list)
    palavra: str = ""  # como foi digitado ("reunião")

    @property
    def nome(self) -> str:
        return self.palavra or self.termo


@dataclass
class Resultado:
    grupo: str
    pagina: int
    rets: list[Ret]
    trecho: str  # HTML: palavras achadas em negrito
    nota: float = 0.0
    motivo: str = ""
    palavras: tuple[int, int] = (0, 0)  # palavras [a, b) da página que o resultado cobre


# ------------------------------------------------------------------ apoio


def _ocorrencias(indice: IndiceDocumento, sequencia: tuple[str, ...]) -> list[tuple[int, int, int]]:
    """Onde a sequência de termos aparece: [(página, primeiro termo, depois do último)]."""
    if not sequencia:
        return []
    n = len(sequencia)
    saida = []
    for pagina, k in indice.posicoes.get(sequencia[0], ()):
        if n == 1:
            saida.append((pagina, k, k + 1))
        elif tuple(indice.pagina(pagina).termos[k : k + n]) == sequencia:
            saida.append((pagina, k, k + n))
    return saida


def _palavras_dos_termos(pag: PaginaIndice, a: int, b: int) -> tuple[int, int]:
    return pag.termo_palavra[a], pag.termo_palavra[b - 1] + 1


def _trecho_html(pag: PaginaIndice, marcadas: set[int], inicio: int, fim: int) -> str:
    partes = []
    for i in range(inicio, fim):
        texto = html.escape(pag.palavras[i].texto)
        partes.append(f"<b>{texto}</b>" if i in marcadas else texto)
    texto = " ".join(partes)
    if inicio > 0:
        texto = "… " + texto
    if fim < len(pag.palavras):
        texto += " …"
    return texto


def _trecho_em_volta(pag: PaginaIndice, marcadas: set[int]) -> str:
    inicio = max(0, min(marcadas) - CONTEXTO)
    fim = min(len(pag.palavras), max(marcadas) + CONTEXTO + 1)
    return _trecho_html(pag, marcadas, inicio, fim)


def _sobrepoe(a: int, b: int, regioes: list[tuple[int, int]]) -> bool:
    return any(a < y and x < b for x, y in regioes)


def termos_da_busca(consulta: str) -> list[str]:
    return termos(consulta)


def palavras_digitadas(consulta: str) -> dict[str, str]:
    """Termo sem acento -> palavra como foi digitada ("reuniao" -> "reunião")."""
    texto = limpar(consulta)
    return {t: texto[a:b].lower() for t, a, b in reversed(termos_com_posicao(texto))}


# ------------------------------------------------------------- conceitos


def conceitos(
    indice: IndiceDocumento,
    termos_busca: list[str],
    sinonimos: Optional["Sinonimos"],
    digitadas: Optional[dict[str, str]] = None,
) -> list[Conceito]:
    """Para cada palavra importante da busca: as formas e os sinônimos que existem no documento."""
    importantes = [t for t in termos_busca if not vazia(t)] or list(termos_busca)
    digitadas = digitadas or {}
    saida = []
    for termo in dict.fromkeys(importantes):
        conceito = Conceito(termo, [Alternativa((termo,), "exato", termo)], digitadas.get(termo, ""))
        vistos = {termo}
        if termo.isalpha() and len(termo) > 2:
            familia = set(indice.por_radical.get(radical(termo), ())) | set(indice.por_singular.get(singular(termo), ()))
            if termo not in indice.posicoes and len(termo) >= 5:
                # palavra incompleta ("contrat"): vale o começo das palavras
                familia |= {t for t in indice.posicoes if t.startswith(termo)}
            for variacao in sorted(familia - vistos):
                conceito.alternativas.append(Alternativa((variacao,), "variação", variacao))
                vistos.add(variacao)
        if sinonimos is not None and termo.isalpha():
            for palavra in sinonimos.de(termo):
                sequencia = tuple(termos(palavra))
                if not sequencia:
                    continue
                if len(sequencia) == 1:
                    for forma in sorted(indice.por_singular.get(singular(sequencia[0]), set()) - vistos):
                        conceito.alternativas.append(Alternativa((forma,), "sinônimo", palavra))
                        vistos.add(forma)
                elif sequencia[0] in indice.posicoes:
                    conceito.alternativas.append(Alternativa(sequencia, "sinônimo", palavra))
        saida.append(conceito)
    return saida


def descrever_conceitos(lista: list[Conceito]) -> str:
    """Resumo para mostrar no painel: o que a busca também procurou."""
    partes = []
    for c in lista:
        variacoes = [a.rotulo for a in c.alternativas if a.tipo == "variação"]
        sinonimos = list(dict.fromkeys(a.rotulo for a in c.alternativas if a.tipo == "sinônimo"))
        extras = variacoes[:6] + sinonimos[:6]
        if extras:
            partes.append(f"{c.nome}: {', '.join(extras)}")
    return " · ".join(partes)


# ---------------------------------------------------------------- buscas


def buscar_exatas(indice: IndiceDocumento, termos_busca: list[str]) -> list[Resultado]:
    saida = []
    for pagina, a, b in sorted(_ocorrencias(indice, tuple(termos_busca)))[:LIMITE_EXATAS]:
        pag = indice.pagina(pagina)
        pa, pb = _palavras_dos_termos(pag, a, b)
        saida.append(
            Resultado(EXATA, pagina, pag.rets_termos(a, b), _trecho_em_volta(pag, set(range(pa, pb))), 1.0, "", (pa, pb))
        )
    return saida


def buscar_parecidas(indice: IndiceDocumento, lista: list[Conceito], exatas: list[Resultado]) -> list[Resultado]:
    k = len(lista)
    if k == 0:
        return []
    regioes_exatas: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for r in exatas:
        regioes_exatas[r.pagina].append(r.palavras)

    por_pagina: dict[int, list[tuple[int, int, int, Alternativa]]] = defaultdict(list)
    for n, conceito in enumerate(lista):
        for alternativa in conceito.alternativas:
            if k == 1 and alternativa.tipo == "exato":
                continue  # a própria palavra já está nas exatas
            for pagina, a, b in _ocorrencias(indice, alternativa.termos):
                por_pagina[pagina].append((a, b, n, alternativa))

    candidatos: list[tuple[float, int, list[tuple[int, int, int, Alternativa]]]] = []
    if k == 1:
        for pagina, ocorrencias in por_pagina.items():
            for item in ocorrencias:
                nota = 0.8 if item[3].tipo == "variação" else 0.6
                candidatos.append((nota, pagina, [item]))
    else:
        necessario = k if k <= 2 else math.ceil(0.6 * k)
        for pagina, ocorrencias in por_pagina.items():
            ocorrencias.sort(key=lambda o: (o[0], o[1]))
            janelas = []
            for i, primeira in enumerate(ocorrencias):
                cobertos: dict[int, tuple[int, int, int, Alternativa]] = {}
                for j in range(i, len(ocorrencias)):
                    if ocorrencias[j][0] - primeira[0] > JANELA:
                        break
                    cobertos.setdefault(ocorrencias[j][2], ocorrencias[j])
                if len(cobertos) < necessario:
                    continue
                itens = sorted(cobertos.values(), key=lambda o: o[0])
                extensao = max(o[1] for o in itens) - itens[0][0]
                exatos = sum(1 for o in itens if o[3].tipo == "exato")
                nota = len(cobertos) / k - 0.15 * extensao / JANELA + 0.05 * exatos / k
                janelas.append((nota, itens))
            janelas.sort(key=lambda j: (-j[0], j[1][0][0]))
            escolhidas: list[tuple[int, int]] = []
            for nota, itens in janelas:
                a, b = itens[0][0], max(o[1] for o in itens)
                if _sobrepoe(a, b, escolhidas):
                    continue
                escolhidas.append((a, b))
                candidatos.append((nota, pagina, itens))

    saida = []
    for nota, pagina, itens in candidatos:
        pag = indice.pagina(pagina)
        marcadas: set[int] = set()
        rets: list[Ret] = []
        for a, b, _n, _alt in itens:
            pa, pb = _palavras_dos_termos(pag, a, b)
            marcadas.update(range(pa, pb))
            rets.extend(pag.rets_termos(a, b))
        pa, pb = min(marcadas), max(marcadas) + 1
        if _sobrepoe(pa, pb, regioes_exatas.get(pagina, [])):
            continue
        motivos = []
        for _a, _b, n, alt in itens:
            if alt.tipo == "variação":
                motivos.append(tr("variação de “{nome}”").format(nome=lista[n].nome))
            elif alt.tipo == "sinônimo":
                motivos.append(tr("“{rotulo}”, sinônimo de “{nome}”").format(rotulo=alt.rotulo, nome=lista[n].nome))
        if not motivos and k > 1:
            motivos.append(tr("palavras perto, fora de ordem"))
        saida.append(
            Resultado(PARECIDA, pagina, rets, _trecho_em_volta(pag, marcadas), nota,
                      "; ".join(dict.fromkeys(motivos)), (pa, pb))
        )
    saida.sort(key=lambda r: (-round(r.nota, 3), r.pagina, r.palavras[0]))
    return saida[:LIMITE_PARECIDAS]


def corte_significado(notas: "np.ndarray") -> float:
    """Parecença mínima para um trecho entrar em "Por significado".

    O modelo dá notas parecidas para quase tudo (0,78 a 0,90), então o corte é
    relativo ao próprio documento: o trecho precisa se destacar da média
    (DESVIOS desvios-padrão acima dela) e ficar perto do melhor trecho.
    """
    if not len(notas):
        return 1.0
    melhor = float(notas.max())
    return max(NOTA_MINIMA, melhor - FAIXA, float(notas.mean() + DESVIOS * notas.std()))


def buscar_significado(
    indice: IndiceDocumento,
    vetor_busca: "np.ndarray",
    ja_achados: Optional[list[Resultado]] = None,
) -> list[Resultado]:
    """Trechos mais parecidos com a busca, fora dos lugares já achados pelas palavras."""
    import numpy as np

    if indice.vetores is None or not len(indice.trechos):
        return []
    notas = indice.vetores @ vetor_busca.astype(np.float32)
    corte = corte_significado(notas)
    achadas: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for r in ja_achados or []:
        achadas[r.pagina].append(r.palavras)
    saida = []
    for posicao in np.argsort(-notas):
        nota = float(notas[posicao])
        if nota < corte or len(saida) >= LIMITE_SIGNIFICADO:
            break
        pagina, a, b = indice.trechos[int(posicao)]
        if _sobrepoe(a, b, achadas.get(pagina, [])):
            continue
        pag = indice.pagina(pagina)
        fim = min(b, a + PALAVRAS_TRECHO_SIGNIFICADO)
        saida.append(
            Resultado(SIGNIFICADO, pagina, pag.rets_palavras(a, b), _trecho_html(pag, set(), a, fim), nota,
                      tr("parecença {v:.0f}%").format(v=nota * 100), (a, b))
        )
    return saida
