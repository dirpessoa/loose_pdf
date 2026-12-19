"""Interpretação da página: das linhas soltas do OCR para uma estrutura.

Usa só a posição e o tamanho das linhas (e as linhas retas e marcas
coloridas achadas na imagem). Não usa IA pesada: é rápido e explicável.

O que identifica:
- ordem de leitura com colunas (corte recursivo nos espaços vazios);
- títulos (letra maior), parágrafos e listas (marcadores e numeração);
- tabelas com bordas (pelas linhas retas) e sem bordas (colunas alinhadas);
- campos de formulário ("Rótulo: valor");
- trechos dentro de molduras coloridas (destaques em prints de tela);
- palavras duvidosas (baixa confiança), marcadas com "(?)".

O resultado sai em Markdown, pronto para copiar, salvar ou usar em outra IA.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from typing import Optional

from leitor.ocr.resultado import Linha, ResultadoPagina
from leitor.ocr.texto_markdown import escapar_celula, escapar_markdown
from leitor.idioma import tr  # noqa: E402

CONFIANCA_DUVIDOSA = 0.6
MARCADOR = re.compile(
    r"^\s*(?P<m>[•·▪◦‣\-–—*]|\d{1,3}[.)]|[a-zA-Z][)]|[ivxIVX]{1,4}[.)]|\.(?=\s+[A-ZÀ-Ý]))\s+(?P<resto>.*)$"
)


@dataclass
class Item:
    linha: Linha
    x0: float
    y0: float
    x1: float
    y1: float
    texto: str
    destaque: Optional[str] = None

    @property
    def altura(self) -> float:
        return self.y1 - self.y0

    @property
    def largura(self) -> float:
        return self.x1 - self.x0

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def avanco(self) -> float:
        """Largura média por caractere: acompanha o tamanho da letra melhor que a altura
        da caixa (que muda com acentos e "pernas" como g, j, p)."""
        return self.largura / max(1, len(self.texto))

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass
class Bloco:
    tipo: str  # titulo, paragrafo, lista, tabela, campos
    linhas: list[str] = field(default_factory=list)
    nivel: int = 0
    tabela: list[list[str]] = field(default_factory=list)
    destaque: Optional[str] = None
    y: float = 0.0


@dataclass
class Interpretacao:
    tipo_pagina: str
    blocos: list[Bloco]
    avisos: list[str]

    def markdown(self, titulo: Optional[str] = None) -> str:
        partes: list[str] = []
        if titulo:
            partes.append(f"## {titulo}")
        partes.append(tr("*Tipo de conteúdo: {tipo_pagina}.*").format(tipo_pagina=self.tipo_pagina))
        for aviso in self.avisos:
            partes.append(tr("> Aviso: {aviso}").format(aviso=aviso))
        partes.extend(self.blocos_markdown())
        return "\n\n".join(p for p in partes if p.strip()) + "\n"

    def blocos_markdown(self, titulos: str = "normal", linhas_soltas: bool = False) -> list[str]:
        """Só o conteúdo, um bloco por item (sem o tipo de conteúdo nem os avisos).

        titulos: "normal" (## a ####), "abaixo" (### a #####, para ficar dentro de "## Página N")
        ou "negrito" (os títulos lidos não entram na estrutura de títulos do documento).
        linhas_soltas: cada linha de um parágrafo vira um item ("- "), em vez de juntar as linhas.
        Serve para prints de tela, em que cada linha costuma ser um campo, botão ou menu."""
        blocos = (_bloco_markdown(bloco, titulos, linhas_soltas) for bloco in self.blocos)
        return [b for b in blocos if b.strip()]

    def texto_simples(self) -> str:
        partes = []
        for bloco in self.blocos:
            if bloco.tipo == "tabela":
                partes.append("\n".join("\t".join(c for c in linha) for linha in bloco.tabela))
            else:
                partes.append("\n".join(bloco.linhas))
        return "\n\n".join(partes) + "\n"


# ---------------------------------------------------------------- texto


def _texto_da_linha(linha: Linha, marcar_duvidas: bool) -> str:
    if not linha.palavras:
        return linha.texto
    partes = []
    for palavra in linha.palavras:
        texto = palavra.texto
        if marcar_duvidas and palavra.confianca < CONFIANCA_DUVIDOSA and any(c.isalnum() for c in texto):
            texto += "(?)"
        partes.append(texto)
    return " ".join(partes)


def _juntar_linhas(linhas: list[str]) -> str:
    """Junta as linhas de um parágrafo, desfazendo a hifenização de fim de linha."""
    texto = ""
    for linha in linhas:
        linha = linha.strip()
        if not linha:
            continue
        if not texto:
            texto = linha
        elif texto.endswith("-") and len(texto) > 1 and texto[-2].isalpha() and linha[:1].islower():
            texto = texto[:-1] + linha
        elif texto.endswith("-") and linha.startswith("-"):
            texto = texto + linha[1:]  # palavra composta partida no hífen ("segunda-/-feira")
        else:
            texto = texto + " " + linha
    return texto


def _bloco_markdown(bloco: Bloco, titulos: str = "normal", linhas_soltas: bool = False) -> str:
    # o texto lido passa por escapar_markdown(): "<img ...>" na página não vira HTML no painel
    if bloco.tipo == "titulo":
        texto = escapar_markdown(_juntar_linhas(bloco.linhas))
        if titulos == "negrito":
            saida = f"**{texto}**"
        else:
            nivel = max(2, min(4, bloco.nivel + 1)) + (1 if titulos == "abaixo" else 0)
            saida = "#" * nivel + " " + texto
    elif bloco.tipo == "lista":
        saida = "\n".join(escapar_markdown(l) for l in bloco.linhas)
    elif bloco.tipo == "tabela":
        if not bloco.tabela:
            return ""
        colunas = max(len(l) for l in bloco.tabela)
        linhas = [l + [""] * (colunas - len(l)) for l in bloco.tabela]
        cab = "| " + " | ".join(escapar_celula(c) for c in linhas[0]) + " |"
        sep = "| " + " | ".join("---" for _ in range(colunas)) + " |"
        corpo = ["| " + " | ".join(escapar_celula(c) for c in l) + " |" for l in linhas[1:]]
        saida = "\n".join([cab, sep] + corpo)
    elif bloco.tipo == "campos":
        saida = "\n".join(escapar_markdown(l) for l in bloco.linhas)  # o "**" dos rótulos não é afetado
    elif linhas_soltas and len(bloco.linhas) > 1:
        saida = "\n".join(f"- {escapar_markdown(l.strip())}" for l in bloco.linhas if l.strip())
    else:
        saida = escapar_markdown(_juntar_linhas(bloco.linhas))
    if bloco.destaque:
        rotulo = tr("**[Em destaque: {destaque}]**").format(destaque=bloco.destaque)
        saida = "\n".join("> " + l for l in (rotulo + "\n" + saida).split("\n"))
    return saida


# --------------------------------------------------------------- geometria


def _sobreposicao(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def _agrupar_em_faixas(itens: list[Item]) -> list[list[Item]]:
    """Agrupa itens na mesma altura (mesma "linha visual"), da esquerda para a direita."""
    faixas: list[list[Item]] = []
    for item in sorted(itens, key=lambda i: (i.y0, i.x0)):
        colocado = False
        for faixa in faixas:
            fy0 = min(i.y0 for i in faixa)
            fy1 = max(i.y1 for i in faixa)
            comum = _sobreposicao(fy0, fy1, item.y0, item.y1)
            if comum > 0.5 * min(item.altura, fy1 - fy0):
                faixa.append(item)
                colocado = True
                break
        if not colocado:
            faixas.append([item])
    for faixa in faixas:
        faixa.sort(key=lambda i: i.x0)
    faixas.sort(key=lambda f: min(i.y0 for i in f))
    return faixas


def _lacunas(intervalos: list[tuple[float, float]], minimo: float) -> list[tuple[float, float]]:
    """Espaços vazios (maiores que `minimo`) entre intervalos projetados num eixo."""
    if not intervalos:
        return []
    intervalos = sorted(intervalos)
    lacunas = []
    fim = intervalos[0][1]
    for a, b in intervalos[1:]:
        if a - fim >= minimo:
            lacunas.append((fim, a))
        fim = max(fim, b)
    return lacunas


def _sao_colunas_de_texto(esquerda: list[Item], direita: list[Item], h: float) -> bool:
    """Dois grupos lado a lado são colunas de texto (e não colunas de tabela ou formulário)?"""
    if len(esquerda) < 3 or len(direita) < 3:
        return False
    larg_e = statistics.median(i.largura for i in esquerda)
    larg_d = statistics.median(i.largura for i in direita)
    if min(larg_e, larg_d) < 8 * h:
        return False
    if min(larg_e, larg_d) >= 12 * h:
        return True
    alinhados = sum(1 for i in esquerda if any(_sobreposicao(i.y0, i.y1, j.y0, j.y1) > 0.5 * i.altura for j in direita))
    return alinhados / len(esquerda) < 0.8


def _cortar(itens: list[Item], h: float) -> list[list[Item]]:
    """Corte recursivo (estilo XY-cut): devolve os blocos na ordem de leitura."""
    if len(itens) <= 1:
        return [itens] if itens else []
    # 1) colunas: espaço vertical vazio que atravessa todo o bloco
    lacunas_x = _lacunas([(i.x0, i.x1) for i in itens], 0.8 * h)
    for a, b in sorted(lacunas_x, key=lambda g: -(g[1] - g[0])):
        corte = (a + b) / 2
        esquerda = [i for i in itens if i.cx < corte]
        direita = [i for i in itens if i.cx >= corte]
        if _sao_colunas_de_texto(esquerda, direita, h):
            return _cortar(esquerda, h) + _cortar(direita, h)
    # 2) seções: espaço horizontal vazio grande
    lacunas_y = _lacunas([(i.y0, i.y1) for i in itens], 1.4 * h)
    if lacunas_y:
        a, b = max(lacunas_y, key=lambda g: g[1] - g[0])
        corte = (a + b) / 2
        cima = [i for i in itens if i.cy < corte]
        baixo = [i for i in itens if i.cy >= corte]
        if cima and baixo:
            return _cortar(cima, h) + _cortar(baixo, h)
    return [itens]


# ----------------------------------------------------------------- tabelas


def _tabelas_com_bordas(itens: list[Item], segmentos: list[tuple[float, float, float, float]], h: float):
    """Acha grades formadas por linhas retas e distribui o texto nas células."""
    horizontais = []
    verticais = []
    for xa, ya, xb, yb in segmentos:
        if abs(yb - ya) <= max(2.0, 0.05 * abs(xb - xa)):
            horizontais.append((min(xa, xb), max(xa, xb), (ya + yb) / 2))
        elif abs(xb - xa) <= max(2.0, 0.05 * abs(yb - ya)):
            verticais.append((min(ya, yb), max(ya, yb), (xa + xb) / 2))
    if len(horizontais) < 2 or len(verticais) < 2:
        return [], itens
    # liga linhas que se cruzam (com folga), formando grades
    total = len(horizontais) + len(verticais)
    pai = list(range(total))

    def raiz(i):
        while pai[i] != i:
            pai[i] = pai[pai[i]]
            i = pai[i]
        return i

    folga = max(3.0, 0.3 * h)
    for a, (hx0, hx1, hy) in enumerate(horizontais):
        for b, (vy0, vy1, vx) in enumerate(verticais):
            if hx0 - folga <= vx <= hx1 + folga and vy0 - folga <= hy <= vy1 + folga:
                ra, rb = raiz(a), raiz(len(horizontais) + b)
                if ra != rb:
                    pai[ra] = rb
    grupos: dict[int, list[int]] = {}
    for i in range(total):
        grupos.setdefault(raiz(i), []).append(i)
    tabelas = []
    usados: set[int] = set()
    for membros in grupos.values():
        hs = [horizontais[i] for i in membros if i < len(horizontais)]
        vs = [verticais[i - len(horizontais)] for i in membros if i >= len(horizontais)]
        if len(hs) < 2 or len(vs) < 2:
            continue
        ys = _agrupar_valores([y for _, _, y in hs], folga)
        xs = _agrupar_valores([x for _, _, x in vs], folga)
        if len(ys) < 2 or len(xs) < 2:
            continue
        if len(ys) < 3 or len(xs) < 3:
            continue  # moldura de uma célula só (ex.: destaque) não é tabela
        x0, x1, y0, y1 = xs[0], xs[-1], ys[0], ys[-1]
        dentro = [k for k, i in enumerate(itens) if k not in usados and x0 <= i.cx <= x1 and y0 <= i.cy <= y1]
        if not dentro:
            continue
        grade = [[[] for _ in range(len(xs) - 1)] for _ in range(len(ys) - 1)]
        for k in dentro:
            item = itens[k]
            linha = max(0, min(len(ys) - 2, sum(1 for y in ys[1:-1] if item.cy > y)))
            coluna = max(0, min(len(xs) - 2, sum(1 for x in xs[1:-1] if item.cx > x)))
            grade[linha][coluna].append(item)
        linhas_tabela = []
        for linha in grade:
            celulas = [
                _juntar_linhas([i.texto for i in sorted(c, key=lambda i: (round(i.y0 / max(1.0, h * 0.5)), i.x0))])
                for c in linha
            ]
            if any(celulas):
                linhas_tabela.append(celulas)
        colunas_com_texto = sum(1 for c in range(len(xs) - 1) if any(l[c] for l in linhas_tabela))
        if len(linhas_tabela) >= 2 and colunas_com_texto >= 2:
            usados.update(dentro)
            tabelas.append(Bloco("tabela", tabela=linhas_tabela, y=y0))
    restantes = [i for k, i in enumerate(itens) if k not in usados]
    return tabelas, restantes


def _agrupar_valores(valores: list[float], folga: float) -> list[float]:
    valores = sorted(valores)
    grupos: list[list[float]] = []
    for v in valores:
        if grupos and v - grupos[-1][-1] <= folga:
            grupos[-1].append(v)
        else:
            grupos.append([v])
    return [sum(g) / len(g) for g in grupos]


def _tabela_sem_bordas(faixas: list[list[Item]], h: float) -> bool:
    """Várias faixas seguidas com 2+ células e inícios de coluna alinhados."""
    if len(faixas) < 2 or any(len(f) < 2 for f in faixas):
        return False
    referencia = max(faixas, key=len)
    inicios = [i.x0 for i in referencia]
    alinhadas = 0
    total = 0
    for faixa in faixas:
        for item in faixa:
            total += 1
            if any(abs(item.x0 - x) <= 1.5 * h or abs(item.x1 - r.x1) <= 1.5 * h for x, r in zip(inicios, referencia)):
                alinhadas += 1
    return alinhadas / max(1, total) >= 0.7


def _montar_tabela(faixas: list[list[Item]], h: float) -> list[list[str]]:
    colunas = _agrupar_valores([i.x0 for f in faixas for i in f], 1.5 * h)
    linhas = []
    for faixa in faixas:
        celulas = [""] * len(colunas)
        for item in faixa:
            k = min(range(len(colunas)), key=lambda c: abs(colunas[c] - item.x0))
            celulas[k] = (celulas[k] + " " + item.texto).strip()
        linhas.append(celulas)
    return linhas


# ------------------------------------------------------------------ blocos


def _razoes(item: Item, h_corpo: float, a_corpo: float) -> tuple[float, float]:
    """Tamanho da letra do item em relação ao corpo do texto: (pela largura, pela altura)."""
    razao_a = item.avanco / a_corpo if (a_corpo and len(item.texto.strip()) >= 4) else 0.0
    return razao_a, item.altura / h_corpo


def _blocos_de_texto(faixas: list[list[Item]], h_corpo: float, a_corpo: float = 0.0) -> list[Bloco]:
    """Faixas de uma coluna -> títulos, parágrafos, listas e campos."""
    blocos: list[Bloco] = []
    atual: Optional[Bloco] = None
    ultimo: Optional[Item] = None
    esquerda_atual = 0.0
    i = 0
    while i < len(faixas):
        faixa = faixas[i]
        # tabela sem bordas: junta as faixas seguintes que também tenham várias células
        if len(faixa) >= 2:
            fim = i
            while fim + 1 < len(faixas) and len(faixas[fim + 1]) >= 2:
                fim += 1
            grupo = faixas[i : fim + 1]
            rotulos = sum(1 for f in grupo if len(f) == 2 and f[0].texto.rstrip().endswith(":"))
            if rotulos < 0.7 * len(grupo) and _tabela_sem_bordas(grupo, h_corpo):
                blocos.append(Bloco("tabela", tabela=_montar_tabela(grupo, h_corpo), y=faixa[0].y0))
                atual, ultimo = None, None
                i = fim + 1
                continue
            # campos "Rótulo: valor" ou textos lado a lado
            destaque = _destaque_comum([item for f in grupo for item in f])
            linhas = []
            for f in grupo:
                cor = _destaque_comum(f)
                # na mesma faixa, só uma parte em destaque (o botão Salvar ao lado do Cancelar): marca só ela
                parte = (lambda item: item.texto.strip()) if cor else (lambda item: _com_destaque(item, destaque))
                if len(f) == 2 and f[0].texto.rstrip().endswith(":"):
                    texto = f"**{parte(f[0])}** {parte(f[1])}"
                else:
                    texto = " — ".join(parte(item) for item in f)
                if cor and not destaque:
                    texto += tr(" *(em destaque: {cor})*").format(cor=cor)
                linhas.append(texto + "  ")  # dois espaços: quebra de linha no Markdown
            linhas[-1] = linhas[-1].rstrip()
            blocos.append(Bloco("campos", linhas=linhas, y=faixa[0].y0, destaque=destaque))
            atual, ultimo = None, None
            i = fim + 1
            continue
        item = faixa[0]
        texto = item.texto.strip()
        marcador = MARCADOR.match(texto)
        razao_a, razao_h = _razoes(item, h_corpo, a_corpo)
        grande = (razao_a >= 1.25 and razao_h >= 0.9) or razao_h >= 1.5
        lacuna = (item.y0 - ultimo.y1) if ultimo else 0.0
        if ultimo is not None:
            anterior_a, anterior_h = _razoes(ultimo, h_corpo, a_corpo)
            if razao_a and anterior_a:
                mudou_tamanho = abs(razao_a - anterior_a) > 0.25 * max(razao_a, anterior_a)
            else:
                mudou_tamanho = abs(razao_h - anterior_h) > 0.25 * max(razao_h, anterior_h)
        else:
            mudou_tamanho = False
        nova = (
            atual is None
            or lacuna > 0.55 * h_corpo
            or mudou_tamanho
            or (atual.tipo == "titulo") != grande
            or item.destaque != atual.destaque
        )
        if marcador:
            entrada = _entrada_de_lista(marcador.group("m"), marcador.group("resto"))
            continua_lista = (
                atual is not None
                and atual.tipo == "lista"
                and lacuna <= 0.9 * h_corpo
                and item.destaque == atual.destaque
            )
            if continua_lista:
                atual.linhas.append(entrada)
            else:
                atual = Bloco("lista", linhas=[entrada], y=item.y0, destaque=item.destaque)
                blocos.append(atual)
            esquerda_atual = item.x0
        elif atual is not None and atual.tipo == "lista" and not nova and item.x0 > esquerda_atual + 0.5 * h_corpo:
            atual.linhas[-1] = _juntar_linhas([atual.linhas[-1], texto])  # continuação do item
        else:
            if nova or (atual is not None and atual.tipo == "lista"):
                tipo = "titulo" if grande else "paragrafo"
                nivel = 1 if max(razao_a, razao_h) >= 1.7 else 2
                atual = Bloco(tipo, linhas=[texto], nivel=nivel, y=item.y0, destaque=item.destaque)
                blocos.append(atual)
            else:
                atual.linhas.append(texto)
            esquerda_atual = item.x0
        ultimo = item
        i += 1
    # título é curto: bloco "grande" com muitas linhas ou palavras é parágrafo
    # (acontece quando a página mistura texto normal com prints de letra miúda)
    for bloco in blocos:
        if bloco.tipo == "titulo" and (len(bloco.linhas) > 2 or len(_juntar_linhas(bloco.linhas).split()) > 18):
            bloco.tipo = "paragrafo"
    # títulos curtos em maiúsculas, isolados, também viram título
    for bloco in blocos:
        if bloco.tipo == "paragrafo" and len(bloco.linhas) == 1:
            t = bloco.linhas[0]
            letras = [c for c in t if c.isalpha()]
            if 3 <= len(letras) and len(t.split()) <= 10 and all(c.isupper() for c in letras):
                bloco.tipo, bloco.nivel = "titulo", 3
    return blocos


def _entrada_de_lista(marcador: str, resto: str) -> str:
    """Item de lista em Markdown: numeração mantida, marcadores viram "-"."""
    resto = resto.strip()
    if marcador[0].isdigit():
        return f"{marcador} {resto}"  # "1." e "1)" são listas numeradas no Markdown
    if len(marcador) >= 2 and marcador[-1] in ").":
        return f"- {marcador} {resto}"  # "a)", "iv." etc.
    return f"- {resto}"


def _com_destaque(item: Item, ja_marcado: Optional[str]) -> str:
    texto = item.texto.strip()
    if item.destaque and item.destaque != ja_marcado:
        texto += tr(" *(em destaque: {destaque})*").format(destaque=item.destaque)
    return texto


def _destaque_comum(itens: list[Item]) -> Optional[str]:
    cores = {i.destaque for i in itens}
    return cores.pop() if len(cores) == 1 else None


def _aplicar_marcas(itens: list[Item], resultado: ResultadoPagina) -> set[int]:
    """Marca os itens dentro de molduras e marca-textos.

    Devolve os itens que estão sobre faixas coloridas escuras (barras de
    título, botões coloridos): esses viram títulos, não destaques.
    """
    sobre_barra: set[int] = set()
    for marca in resultado.marcas:
        x0, y0, x1, y1 = resultado.caixa_leitura(marca.quad)
        for item in itens:
            if not (x0 <= item.cx <= x1 and y0 <= item.cy <= y1):
                continue
            if marca.moldura:
                item.destaque = tr(marca.cor)  # o nome da cor no idioma da tela
            elif marca.clara:
                if item.destaque is None:
                    item.destaque = tr("marcado em {cor}").format(cor=tr(marca.cor))
            else:
                sobre_barra.add(id(item))
    return sobre_barra


# ------------------------------------------------------------------ geral


def interpretar(resultado: ResultadoPagina, marcar_duvidas: bool = True) -> Interpretacao:
    itens = []
    for linha in resultado.linhas:
        x0, y0, x1, y1 = resultado.caixa_leitura(linha.quad)
        if linha.palavras:
            # a caixa da linha tem uma folga lateral; as palavras dão o limite exato
            caixas = [resultado.caixa_leitura(p.quad) for p in linha.palavras]
            x0 = max(x0, min(c[0] for c in caixas))
            x1 = min(x1, max(c[2] for c in caixas))
        itens.append(Item(linha, x0, y0, x1, y1, _texto_da_linha(linha, marcar_duvidas)))
    avisos = list(resultado.avisos)
    if not itens:
        return Interpretacao(tr("sem texto reconhecível (imagem ou página em branco)"), [], avisos)
    h = statistics.median(i.altura for i in itens)
    longos = [i.avanco for i in itens if len(i.texto.strip()) >= 8] or [i.avanco for i in itens]
    a = statistics.median(longos)
    sobre_barra = _aplicar_marcas(itens, resultado)
    barras = [i for i in itens if id(i) in sobre_barra]
    itens = [i for i in itens if id(i) not in sobre_barra]

    segmentos = []
    for xa, ya, xb, yb in resultado.segmentos:
        pa = resultado.para_leitura(xa, ya)
        pb = resultado.para_leitura(xb, yb)
        segmentos.append((pa[0], pa[1], pb[0], pb[1]))
    tabelas, restantes = _tabelas_com_bordas(itens, segmentos, h)

    blocos: list[Bloco] = []
    for grupo in _cortar(restantes, h):
        faixas = _agrupar_em_faixas(grupo)
        blocos.extend(_blocos_de_texto(faixas, h, a))
    # textos em barras coloridas (título de janela, botão) viram títulos curtos
    for faixa in _agrupar_em_faixas(barras):
        texto = " ".join(i.texto.strip() for i in faixa)
        tabelas.append(Bloco("titulo", linhas=[texto], nivel=3, y=min(i.y0 for i in faixa)))
    # tabelas e barras entram na posição vertical certa, entre os blocos de texto
    for extra in sorted(tabelas, key=lambda b: b.y):
        posicao = len(blocos)
        for k, bloco in enumerate(blocos):
            if bloco.y > extra.y:
                posicao = k
                break
        blocos.insert(posicao, extra)

    blocos = _juntar_blocos_vizinhos(blocos)
    tipo = _tipo_de_pagina(itens + barras, blocos, resultado)
    return Interpretacao(tipo, blocos, avisos)


def _tipo_de_pagina(itens: list[Item], blocos: list[Bloco], resultado: ResultadoPagina) -> str:
    if len(itens) < 4:
        return tr("trecho de texto") if resultado.area else tr("pouco texto (imagem, foto ou diagrama)")
    letras_total = sum(len(i.texto) for i in itens) or 1
    letras_tabela = sum(len(c) for b in blocos if b.tipo == "tabela" for l in b.tabela for c in l)
    letras_campos = sum(len(l) for b in blocos if b.tipo == "campos" for l in b.linhas)
    h = statistics.median(i.altura for i in itens)
    curtos = sum(1 for i in itens if i.largura < 6 * h) / len(itens)
    molduras = sum(1 for m in resultado.marcas if m.moldura)
    if letras_campos / letras_total > 0.2 or molduras:
        return tr("tela de sistema ou formulário")
    if letras_tabela / letras_total > 0.5:
        return "tabela"
    if curtos > 0.6 and len(itens) >= 8:
        return tr("tela de sistema ou formulário")
    return "texto"


def _juntar_blocos_vizinhos(blocos: list[Bloco]) -> list[Bloco]:
    """Campos de formulário separados por espaços grandes voltam a ficar juntos."""
    juntos: list[Bloco] = []
    for bloco in blocos:
        anterior = juntos[-1] if juntos else None
        if anterior and anterior.tipo == bloco.tipo == "campos" and anterior.destaque == bloco.destaque:
            anterior.linhas[-1] = anterior.linhas[-1] + "  "
            anterior.linhas.extend(bloco.linhas)
        else:
            juntos.append(bloco)
    return juntos
