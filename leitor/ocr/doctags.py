"""DocTags para Markdown (e para texto simples).

O Granite-Docling descreve a página numa marcação própria, o DocTags: cada parte
da página vira uma etiqueta (<title>, <text>, <section_header_level_1>,
<list_item>, <formula>, <code>, <picture>...) com a posição dela na página
(<loc_x0><loc_y0><loc_x1><loc_y1>, numa grade de 0 a 500) e o texto dentro.
As tabelas usam a notação OTSL: <fcel> célula com texto, <ecel> célula vazia,
<ched> cabeçalho de coluna, <rhed> cabeçalho de linha, <srow> linha de seção,
<lcel>/<ucel>/<xcel> célula unida à da esquerda/de cima/às duas, <nl> fim da linha.

Este módulo transforma isso em Markdown (títulos, parágrafos, listas, tabelas,
fórmulas e código) e em texto simples, e guarda a posição de cada parte, para a
tela poder mostrar onde ela fica na página. O texto lido passa por
escapar_markdown(): o que está escrito na página nunca vira HTML.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from leitor.ocr import formulas
from leitor.ocr.texto_markdown import escapar_celula, escapar_markdown
from leitor.idioma import tr  # noqa: E402

_ETIQUETA = re.compile(r"<(/?)(_?[A-Za-z][A-Za-z0-9_]*_?)>")
GRADE = 500  # as posições vêm numa grade de 0 a 500 (proporcional ao tamanho da página)

_CELULAS_COM_TEXTO = {"fcel", "ched", "rhed", "srow"}
_CELULAS_UNIDAS = {"lcel", "ucel", "xcel"}
_CELULAS = _CELULAS_COM_TEXTO | _CELULAS_UNIDAS | {"ecel"}
_IGNORAR_CONTEUDO = {"page_header", "page_footer"}  # repetem em toda página: ficam fora do texto


@dataclass
class Parte:
    tipo: str  # "titulo", "secao", "paragrafo", "lista", "tabela", "formula", "codigo", "imagem", "legenda", ...
    markdown: str
    texto: str = ""  # a mesma parte em texto simples (tabelas com as células separadas por tabulação)
    caixa: Optional[tuple[float, float, float, float]] = None  # 0 a 1 (fração da largura e da altura da página)
    nivel: int = 0


@dataclass
class Documento:
    partes: list[Parte] = field(default_factory=list)
    cabecalhos: list[str] = field(default_factory=list)  # cabeçalhos e rodapés da página (fora do texto)

    def _juntar(self, campo: str) -> str:
        blocos: list[str] = []
        anterior = None
        for parte in self.partes:
            valor = getattr(parte, campo)
            if parte.tipo == "lista" and anterior == "lista" and blocos:
                blocos[-1] += "\n" + valor  # itens da mesma lista ficam juntos
            else:
                blocos.append(valor)
            anterior = parte.tipo
        blocos = [b for b in blocos if b.strip()]
        return "\n\n".join(blocos) + ("\n" if blocos else "")

    def markdown(self) -> str:
        return self._juntar("markdown")

    def texto(self) -> str:
        return self._juntar("texto")


def _tokens(doctags: str) -> list[tuple[str, str]]:
    """("abre", nome), ("fecha", nome) ou ("texto", conteúdo), na ordem."""
    saida: list[tuple[str, str]] = []
    posicao = 0
    for achado in _ETIQUETA.finditer(doctags):
        if achado.start() > posicao:
            saida.append(("texto", doctags[posicao:achado.start()]))
        saida.append(("fecha" if achado.group(1) else "abre", achado.group(2)))
        posicao = achado.end()
    if posicao < len(doctags):
        saida.append(("texto", doctags[posicao:]))
    return saida


def _caixa(locs: list[int]) -> Optional[tuple[float, float, float, float]]:
    if len(locs) < 4:
        return None
    x0, y0, x1, y1 = (max(0, min(GRADE, v)) / GRADE for v in locs[:4])
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def _limpar(texto: str) -> str:
    return " ".join(texto.split())


def _celulas_otsl(tokens: list[tuple[str, str]]) -> tuple[list[list[str]], list[int]]:
    """Os tokens de dentro de <otsl>...</otsl> -> (linhas da tabela, posição).

    As linhas saem do mesmo tamanho; um cabeçalho de várias linhas vira uma linha só."""
    linhas: list[list[str]] = [[]]
    cabecalho_linhas: set[int] = set()
    locs: list[int] = []
    celula: Optional[list[str]] = None

    def fechar_celula() -> None:
        nonlocal celula
        if celula is not None:
            linhas[-1].append(_limpar("".join(celula)))
            celula = None

    for tipo, valor in tokens:
        if tipo == "abre" and valor.startswith("loc_"):
            if valor[4:].isdigit():
                locs.append(int(valor[4:]))
            continue
        if tipo == "abre" and valor in _CELULAS:
            fechar_celula()
            if valor in _CELULAS_COM_TEXTO:
                celula = []
                if valor == "ched":
                    cabecalho_linhas.add(len(linhas) - 1)
            else:
                linhas[-1].append("")  # vazia ou unida a outra (no Markdown fica vazia)
            continue
        if tipo == "abre" and valor == "nl":
            fechar_celula()
            linhas.append([])
            continue
        if tipo == "texto" and celula is not None:
            celula.append(valor)
        elif tipo == "texto" and valor.strip() and not linhas[-1]:
            celula = [valor]  # texto antes da primeira etiqueta de célula
    fechar_celula()
    linhas = [linha for linha in linhas if linha]
    if not linhas:
        return [], locs
    colunas = max(len(linha) for linha in linhas)
    linhas = [linha + [""] * (colunas - len(linha)) for linha in linhas]
    # o Markdown precisa de uma linha de cabeçalho: as linhas com <ched> no começo, senão a primeira
    n_cabecalho = 0
    while n_cabecalho < len(linhas) and n_cabecalho in cabecalho_linhas:
        n_cabecalho += 1
    if n_cabecalho > 1:  # cabeçalho de várias linhas: junta numa só
        topo = [" / ".join(c for c in coluna if c) for coluna in zip(*linhas[:n_cabecalho])]
        linhas = [topo] + linhas[n_cabecalho:]
    return linhas, locs


def _tabela_markdown(linhas: list[list[str]]) -> str:
    texto = ["| " + " | ".join(escapar_celula(c) for c in linhas[0]) + " |", "|" + "---|" * len(linhas[0])]
    texto += ["| " + " | ".join(escapar_celula(c) for c in linha) + " |" for linha in linhas[1:]]
    return "\n".join(texto)


def _tabela_texto(linhas: list[list[str]]) -> str:
    return "\n".join("\t".join(linha) for linha in linhas)


def tabela_otsl(tokens: list[tuple[str, str]]) -> tuple[str, list[int]]:
    """Os tokens de dentro de <otsl>...</otsl> -> (tabela em Markdown, posição)."""
    linhas, locs = _celulas_otsl(tokens)
    return (_tabela_markdown(linhas) if linhas else ""), locs


def _texto_e_locs(tokens: list[tuple[str, str]]) -> tuple[str, list[int]]:
    partes: list[str] = []
    locs: list[int] = []
    for tipo, valor in tokens:
        if tipo == "texto":
            partes.append(valor)
        elif tipo == "abre" and valor.startswith("loc_") and valor[4:].isdigit():
            locs.append(int(valor[4:]))
        elif tipo == "abre" and valor in ("nl", "br"):
            partes.append("\n")
    return "".join(partes), locs


def _ate_fechar(tokens: list[tuple[str, str]], inicio: int, nome: str) -> int:
    """Índice do token que fecha `nome` (aninhamentos do mesmo nome contam); len(tokens) se não fecha."""
    profundidade = 0
    for i in range(inicio, len(tokens)):
        tipo, valor = tokens[i]
        if valor == nome and tipo == "abre":
            profundidade += 1
        elif valor == nome and tipo == "fecha":
            if profundidade == 0:
                return i
            profundidade -= 1
    return len(tokens)


def converter(doctags: str) -> Documento:  # noqa: C901 - uma etiqueta por ramo
    """Transforma a saída do Granite-Docling (DocTags) em partes com Markdown e texto simples."""
    documento = Documento()
    partes = documento.partes
    tokens = _tokens(doctags)
    i = 0
    lista_numerada: list[bool] = []  # pilha: dentro de <ordered_list> (True) ou <unordered_list> (False)
    numero_item: list[int] = []
    while i < len(tokens):
        tipo, nome = tokens[i]
        if tipo == "texto":
            texto = _limpar(nome)
            if texto:
                partes.append(Parte("paragrafo", escapar_markdown(texto), texto))
            i += 1
            continue
        if tipo == "fecha":
            if nome in ("ordered_list", "unordered_list") and lista_numerada:
                lista_numerada.pop()
                numero_item.pop()
            i += 1
            continue
        if nome in ("doctag", "document", "page_break_placeholder") or nome.startswith("loc_"):
            i += 1
            continue
        if nome in ("ordered_list", "unordered_list"):
            lista_numerada.append(nome == "ordered_list")
            numero_item.append(0)
            i += 1
            continue
        if nome == "page_break":
            partes.append(Parte("quebra", "---", ""))
            i += 1
            continue
        fim = _ate_fechar(tokens, i + 1, nome)
        dentro = tokens[i + 1:fim]
        i = fim + 1
        if nome in _IGNORAR_CONTEUDO:
            texto, _ = _texto_e_locs(dentro)
            if _limpar(texto):
                documento.cabecalhos.append(_limpar(texto))
            continue
        if nome == "otsl":
            linhas, locs = _celulas_otsl(dentro)
            if linhas:
                partes.append(Parte("tabela", _tabela_markdown(linhas), _tabela_texto(linhas), _caixa(locs)))
            continue
        if nome in ("picture", "chart"):
            interno_otsl = [k for k, (t, v) in enumerate(dentro) if t == "abre" and v == "otsl"]
            _, locs = _texto_e_locs(dentro[:interno_otsl[0]] if interno_otsl else dentro)
            caixa = _caixa(locs)
            if interno_otsl:  # gráfico lido como tabela de dados
                k = interno_otsl[0]
                linhas, _ = _celulas_otsl(dentro[k + 1:_ate_fechar(dentro, k + 1, "otsl")])
                if linhas:
                    partes.append(Parte("tabela", _tabela_markdown(linhas), _tabela_texto(linhas), caixa))
            legenda = [k for k, (t, v) in enumerate(dentro) if t == "abre" and v == "caption"]
            texto_legenda = ""
            if legenda:
                k = legenda[0]
                texto_legenda, _ = _texto_e_locs(dentro[k + 1:_ate_fechar(dentro, k + 1, "caption")])
                texto_legenda = _limpar(texto_legenda)
            rotulo = tr("gráfico") if nome == "chart" else tr("imagem")
            simples = f"[{rotulo}{': ' + texto_legenda if texto_legenda else ''}]"
            md = f"*[{rotulo}{': ' + escapar_markdown(texto_legenda) if texto_legenda else ''}]*"
            partes.append(Parte("imagem", md, simples, caixa))
            continue
        texto, locs = _texto_e_locs(dentro)
        caixa = _caixa(locs)
        if nome == "code":  # a linguagem (<_Python_>) vem como etiqueta e fica de fora
            codigo = texto.strip("\n")
            if codigo.strip():
                cerca = "````" if "```" in codigo else "```"  # código com ``` dentro não fecha o bloco antes
                partes.append(Parte("codigo", f"{cerca}\n{codigo}\n{cerca}", codigo, caixa))
            continue
        if nome == "formula":
            # LaTeX sem escapar (senão "\\frac" vira "\\\\frac" e a fórmula quebra no Obsidian, no NotebookLM...);
            # o texto simples (busca, leitura) é a versão legível: ρ_ar=(a-b)/(c+d)
            formula = formulas.ler_resultado(f"<formula>{texto}</formula>", confiar=True)
            if formula is not None:
                partes.append(Parte("formula", formula.markdown(), formula.texto, caixa))
            elif _limpar(texto):
                partes.append(Parte("paragrafo", escapar_markdown(_limpar(texto)), _limpar(texto), caixa))
            continue
        texto = _limpar(texto)
        if not texto:
            continue
        md = escapar_markdown(texto)
        if nome == "title":
            partes.append(Parte("titulo", f"# {md}", texto, caixa, 0))
        elif nome.startswith("section_header_level_"):
            sufixo = nome.rsplit("_", 1)[-1]
            nivel = int(sufixo) if sufixo.isdigit() else 1
            partes.append(Parte("secao", f"{'#' * min(6, nivel + 1)} {md}", texto, caixa, nivel))
        elif nome == "list_item":
            if lista_numerada and lista_numerada[-1]:
                numero_item[-1] += 1
                partes.append(Parte("lista", f"{numero_item[-1]}. {md}", f"{numero_item[-1]}. {texto}", caixa))
            else:
                partes.append(Parte("lista", f"- {md}", f"• {texto}", caixa))
        elif nome == "caption":
            partes.append(Parte("legenda", f"*{md}*", texto, caixa))
        elif nome == "footnote":
            partes.append(Parte("nota", f"*{md}*", texto, caixa))
        elif nome == "checkbox_selected":
            partes.append(Parte("caixa_marcada", f"☑ {md}", f"☑ {texto}", caixa))
        elif nome == "checkbox_unselected":
            partes.append(Parte("caixa_vazia", f"☐ {md}", f"☐ {texto}", caixa))
        else:  # text, paragraph, reference, key_value_region, form, inline e etiquetas que não conhecemos
            partes.append(Parte("paragrafo", md, texto, caixa))
    return documento


def para_markdown(doctags: str) -> str:
    return converter(doctags).markdown()
