"""Compilador: junta os PDFs de cada subpasta num arquivo Markdown só (um por subpasta).

Uso típico: uma pasta de manuais (ex.: "Corporativo Desktop") com uma subpasta por tema
("ADM 1", "ADM 2"...). Cada subpasta do primeiro nível vira um .md com todos os PDFs dela,
inclusive os das pastas de dentro, prontos para subir no NotebookLM (um .md = uma fonte).

- Cada PDF é convertido pelo mesmo exportador do Loose PDF (leitor/exportar.py): marcadores
  como títulos, imagens descritas pelo OCR, páginas escaneadas, fórmulas em LaTeX.
- Os títulos de cada PDF descem um nível: no .md, o nome da subpasta é o título principal (#)
  e cada PDF é uma seção (##).
- Um .md que passa do limite escolhido (em palavras e/ou em MB; o NotebookLM aceita cerca de 500 mil
  palavras por fonte) é dividido no menor número de partes que ficam abaixo do limite, de tamanhos
  parecidos ("Nome_parte1.md", "Nome_parte2.md"...), com avisos de continuação em cada parte. Só um
  PDF grande demais para caber numa parte é cortado (entre parágrafos).
- Na pasta de destino fica uma anotação de cada PDF compilado (.loose_compilador.json: conteúdo,
  tamanho, data, quando) e a conversão de cada um (.loose_compilador/secoes). Numa próxima vez, a
  verificação mostra o que mudou (PDF novo, revisado - o número da REV no nome mudou -, modificado,
  apagado) e só o que for escolhido é convertido; os outros PDFs do .md vêm da conversão guardada.
- "Registro do Compilador.csv", na pasta de destino, é o histórico: o que foi compilado e quando.

Este módulo não tem janela (a janela fica em leitor/app_compilador.py), para dar para testar e usar
de outros jeitos.
"""
from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import pymupdf

from leitor import exportar
from leitor import marcadores as mod_marcadores
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

VERSAO = "c2"  # o formato da anotação da pasta de destino
VERSAO_SECAO = "s1"  # muda quando a conversão de um PDF muda (as conversões guardadas deixam de valer)
LIMITE_PALAVRAS = 450_000  # o NotebookLM aceita cerca de 500 mil palavras por fonte: fica uma folga
NOME_ANOTACAO = ".loose_compilador.json"
PASTA_INTERNA = ".loose_compilador"  # na pasta de destino: as conversões guardadas
NOME_REGISTRO = tr("Registro do Compilador.csv")
_PROIBIDOS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVADOS = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}


class CompilacaoCancelada(Exception):
    pass


# ------------------------------------------------------------------------------------ as pastas
def ordem_natural(texto: str) -> list:
    """Chave de ordenação que põe "Parte 2" antes de "Parte 10" (e ignora maiúsculas e acentos simples)."""
    return [int(p) if p.isdigit() else p.casefold() for p in re.split(r"(\d+)", texto)]


def _escondida(caminho: Path) -> bool:
    return caminho.name.startswith((".", "~$")) or caminho.name.lower() in {"$recycle.bin", "system volume information"}


@dataclass
class Grupo:
    """Uma subpasta (no nível escolhido) com todos os PDFs dela e das pastas de dentro, ou só os PDFs
    soltos numa pasta de um nível acima (sem as subpastas dela)."""

    nome: str  # nome do .md (sem a extensão): o nome da pasta
    pasta: Path
    pdfs: list[Path] = field(default_factory=list)
    raiz: bool = False  # só os PDFs soltos na pasta (os das subpastas vão para os .md delas)
    local: str = ""  # o caminho da pasta a partir da pasta de origem ("ADM 1/Cadastros")
    saida: str = ""  # a pasta dentro da de destino onde o .md fica ("" = direto nela; "ADM 1" ao separar)
    partes: tuple = ()  # as pastas do caminho a partir da origem (("ADM 1", "Cadastros"); () = a própria origem)
    arquivo: bool = False  # um .md só deste PDF (opção "um .md para cada PDF"); partes termina no nome dele

    @property
    def chave(self) -> str:
        """O que identifica o .md na pasta de destino (o caminho dele, sem a extensão)."""
        return f"{self.saida}/{self.nome}" if self.saida else self.nome

    @property
    def arquivo_md(self) -> str:
        """O caminho do .md a partir da pasta de destino ("ADM 1/Cadastros.md")."""
        return f"{self.chave}.md"

    @property
    def rotulo(self) -> str:
        """Como o .md aparece na lista da janela: a pasta, ou o PDF quando é um .md para cada PDF."""
        if self.arquivo and self.pdfs:
            return f"{self.local}/{self.pdfs[0].name}" if self.partes[:-1] else self.pdfs[0].name
        return self.descricao

    @property
    def descricao(self) -> str:
        """Como a pasta aparece no .md e na janela."""
        local = self.local or self.pasta.name
        return tr("{local} (só os PDFs soltos nela)").format(local=local) if self.raiz else local

    def relativo(self, pdf: Path) -> str:
        try:
            return pdf.relative_to(self.pasta).as_posix()
        except ValueError:
            return pdf.name


def _pdfs_de(pasta: Path, recursivo: bool, ignorar: Optional[Path]) -> list[Path]:
    achados: list[Path] = []
    try:
        itens = list(pasta.iterdir())
    except OSError:
        log.warning("Não consegui ler a pasta %s", pasta)
        return achados
    for item in itens:
        if _escondida(item):
            continue
        try:
            if item.is_file() and item.suffix.lower() == ".pdf":
                achados.append(item)
            elif recursivo and item.is_dir() and not item.is_symlink():
                if ignorar is not None and _dentro(item, ignorar):
                    continue
                achados.extend(_pdfs_de(item, True, ignorar))
        except OSError:
            continue
    return achados


def _dentro(caminho: Path, pasta: Path) -> bool:
    try:
        caminho.resolve().relative_to(pasta.resolve())
        return True
    except (ValueError, OSError):
        return False


def nome_de_arquivo(nome: str) -> str:
    """Um nome que o Windows aceita (sem \\ / : * ? " < > |, sem ponto ou espaço no fim)."""
    limpo = _PROIBIDOS.sub("_", nome).strip().rstrip(". ")
    if not limpo:
        limpo = tr("sem nome")
    if limpo.split(".")[0].strip().upper() in _RESERVADOS:  # "CON" e também "CON.txt"
        limpo = f"_{limpo}"
    return limpo[:150]


def _subpastas(pasta: Path, ignorar: Optional[Path]) -> list[Path]:
    saida = []
    try:
        itens = list(pasta.iterdir())
    except OSError:
        return saida
    for item in itens:
        try:
            if item.is_dir() and not item.is_symlink() and not _escondida(item):
                if ignorar is not None and _dentro(item, ignorar):
                    continue  # a própria pasta de destino (ou uma pasta dentro dela)
                saida.append(item)
        except OSError:
            continue
    return sorted(saida, key=lambda p: ordem_natural(p.name))


NIVEIS_MAXIMOS = 10


def listar_grupos(origem: Path, destino: Optional[Path] = None, niveis: int = 1, separar: int = 0,
                  por_arquivo: bool = False) -> list[Grupo]:
    """Os grupos (um .md cada) da pasta de origem.

    niveis = 1: uma subpasta da origem por .md, com todos os PDFs dela e das pastas de dentro.
    niveis = 2: uma subpasta de cada subpasta por .md (ex.: "ADM 1/Cadastros" vira "Cadastros.md"); e assim
    por diante. PDFs soltos numa pasta acima do nível escolhido (na origem ou direto em "ADM 1") viram um
    .md com o nome dessa pasta, só com eles. Cada .md tem o nome da pasta de onde vêm os PDFs dele; se dois
    nomes coincidirem, entra o caminho ("ADM 1 - Cadastros"). A pasta de destino, se estiver dentro da de
    origem, fica de fora.

    separar = 0: todos os .md direto na pasta de destino. separar = 1: os .md ficam em pastas com o nome das
    subpastas do 1º nível ("ADM 1/Cadastros.md"); separar = 2: com o caminho até o 2º nível
    ("ADM 1/Cadastros/Clientes.md"); e assim por diante (no máximo o nível dos .md). Os nomes só precisam
    ser únicos dentro da mesma pasta.

    por_arquivo = True: um .md para cada PDF da origem e das subpastas (todos os níveis), com o nome do PDF
    ("IT-001 REV 3.pdf" vira "IT-001 REV 3.md"); o nível não conta, e separar pode ir até o último nível."""
    origem = Path(origem)
    if not origem.is_dir():
        raise FileNotFoundError(tr("A pasta {origem} não existe.").format(origem=origem))
    niveis = max(1, min(NIVEIS_MAXIMOS, int(niveis)))
    separar = max(0, min(NIVEIS_MAXIMOS if por_arquivo else niveis, int(separar)))
    ignorar = Path(destino) if destino else None
    grupos: list[Grupo] = []

    def caminho(pasta: Path) -> str:
        return pasta.relative_to(origem).as_posix() if pasta != origem else (origem.name or tr("Pasta de origem"))

    if por_arquivo:
        pdfs = _pdfs_de(origem, True, ignorar)
        # pasta por pasta, como no modo por subpasta: os soltos na origem primeiro, depois cada subpasta
        pdfs.sort(key=lambda p: ([ordem_natural(x) for x in p.parent.relative_to(origem).parts],
                                 ordem_natural(p.name)))
        for pdf in pdfs:
            pastas = pdf.parent.relative_to(origem).parts
            saida = "/".join(nome_de_arquivo(p) for p in pastas[:separar])
            grupos.append(Grupo(pdf.stem, pdf.parent, [pdf], local=caminho(pdf.parent), saida=saida,
                                partes=pastas + (pdf.stem,), arquivo=True))
        _nomes_unicos(grupos)
        return grupos

    def novo(pasta: Path, pdfs: list[Path], raiz: bool) -> Grupo:
        partes = pasta.relative_to(origem).parts
        # Só nomes que o Windows aceita: o nome de uma pasta nunca vira "..", "C:" ou algo fora do destino.
        saida = "/".join(nome_de_arquivo(p) for p in partes[:separar])
        return Grupo(pasta.name or tr("Pasta de origem"), pasta, pdfs, raiz=raiz, local=caminho(pasta), saida=saida,
                     partes=partes)

    def visitar(pasta: Path, nivel: int) -> None:
        if nivel == niveis:
            pdfs = _pdfs_de(pasta, True, ignorar)
            if pdfs:
                pdfs.sort(key=lambda p: ordem_natural(p.relative_to(pasta).as_posix()))
                grupos.append(novo(pasta, pdfs, False))
            return
        soltos = sorted(_pdfs_de(pasta, False, None), key=lambda p: ordem_natural(p.name))
        if soltos:
            grupos.append(novo(pasta, soltos, True))
        for sub in _subpastas(pasta, ignorar):
            visitar(sub, nivel + 1)

    visitar(origem, 0)
    _nomes_unicos(grupos)
    return grupos


def _nomes_unicos(grupos: list[Grupo]) -> None:
    """Cada .md com um nome só seu dentro da pasta onde fica. Nomes repetidos (duas pastas "Cadastros" em
    lugares diferentes) ganham o caminho ("ADM 1 - Cadastros", sem a parte que já é a pasta de saída); se
    ainda assim repetirem, um número."""
    contagem: dict[tuple[str, str], int] = {}
    for g in grupos:
        chave = (g.saida.casefold(), nome_de_arquivo(g.nome).casefold())
        contagem[chave] = contagem.get(chave, 0) + 1
    usados: set[tuple[str, str]] = set()
    for g in grupos:
        base = nome_de_arquivo(g.nome)
        resto = g.partes[g.saida.count("/") + 1 if g.saida else 0:]
        if contagem[(g.saida.casefold(), base.casefold())] > 1 and len(resto) > 1:
            base = nome_de_arquivo(" - ".join(resto))
        nome, n = base, 2
        while (g.saida.casefold(), nome.casefold()) in usados:
            nome = f"{base} ({n})"
            n += 1
        usados.add((g.saida.casefold(), nome.casefold()))
        g.nome = nome


# ------------------------------------------------------------------------------- o Markdown
_TITULO = re.compile(r"^(#{1,6})(\s+.*)$")


def rebaixar_titulos(md: str, niveis: int = 1) -> str:
    """Desce os títulos (# vira ##...). O que passaria do nível 6 vira negrito. Não mexe em blocos de
    código nem de fórmula."""
    saida = []
    cerca = None
    for linha in md.split("\n"):
        recuada = linha.lstrip()
        if cerca is None and (recuada.startswith("```") or recuada.startswith("~~~")):
            cerca = recuada[:3]
        elif cerca is not None and recuada.startswith(cerca):
            cerca = None
        elif cerca is None and recuada == "$$":
            cerca = "$$"
        elif cerca == "$$" and recuada == "$$":
            cerca = None
        elif cerca is None:
            m = _TITULO.match(linha)
            if m:
                nivel = len(m.group(1)) + niveis
                texto = m.group(2).strip()
                linha = f"{'#' * nivel} {texto}" if nivel <= 6 else f"**{texto}**"
        saida.append(linha)
    return "\n".join(saida)


def corpo_do_pdf(md_do_pdf: str) -> str:
    """O Markdown de um PDF sem o título e a linha "Texto exportado em...", com os títulos um nível abaixo
    (é o que fica guardado: o cabeçalho da seção depende de onde o PDF está)."""
    linhas = md_do_pdf.split("\n")
    if linhas and linhas[0].startswith("# "):
        linhas = linhas[1:]
    corpo = "\n".join(linhas).lstrip("\n")
    # a linha que o exportar põe embaixo do título (em português ou em inglês)
    corpo = re.sub(r"^\*(?:Texto exportado do PDF em|Text exported from the PDF on) [^*]*\*\s*", "", corpo, count=1)
    return rebaixar_titulos(corpo).strip()


def secao(relativo: str, paginas: int, corpo: str) -> str:
    """Uma seção do arquivo compilado: ## nome do PDF, a origem do arquivo e o corpo."""
    nome = Path(relativo).stem
    origem = tr("*Arquivo: {v} ({paginas} página{v2})*").format(v=exportar.escapar_markdown(relativo), paginas=paginas, v2='s' if paginas != 1 else '')
    return f"## {exportar.escapar_markdown(nome)}\n\n{origem}\n\n{corpo}\n"


def secao_do_pdf(md_do_pdf: str, relativo: str, paginas: int) -> str:
    """O Markdown de um PDF como seção do arquivo compilado: o título vira ##, a linha "Texto exportado
    em..." vira a origem do arquivo, e os outros títulos descem um nível."""
    return secao(relativo, paginas, corpo_do_pdf(md_do_pdf))


def contar_palavras(texto: str) -> int:
    return len(texto.split())


def tamanho_em_bytes(texto: str) -> int:
    return len(texto.encode("utf-8"))


MB = 1024 * 1024
# o que o título, o resumo, os avisos de continuação e o índice de uma parte acrescentam (aproximado)
_FOLGA_PALAVRAS, _FOLGA_BYTES = 200, 16 * 1024


@dataclass
class Limites:
    """Quando um .md é dividido: mais de `palavras` palavras ou mais de `megabytes` MB (0 = sem esse limite)."""
    palavras: int = LIMITE_PALAVRAS
    megabytes: float = 0.0

    @property
    def bytes(self) -> int:
        return int(self.megabytes * MB) if self.megabytes > 0 else 0

    @property
    def ativo(self) -> bool:
        return self.palavras > 0 or self.bytes > 0

    def peso(self, palavras: int, tamanho: int) -> float:
        """Quanto do limite isto ocupa (1.0 = no limite). Com os dois limites, conta o que estiver mais perto."""
        pesos = [0.0]
        if self.palavras > 0:
            pesos.append(palavras / self.palavras)
        if self.bytes > 0:
            pesos.append(tamanho / self.bytes)
        return max(pesos)

    def cabe(self, palavras: int, tamanho: int) -> bool:
        return self.cabe_em(palavras, tamanho, 1.0)

    def cabe_em(self, palavras: int, tamanho: int, fator: float) -> bool:
        """Cabe em `fator` do limite, contando o que o título, os avisos e o índice da parte acrescentam."""
        folga_palavras = min(_FOLGA_PALAVRAS, int(self.palavras * 0.02))
        folga_bytes = min(_FOLGA_BYTES, int(self.bytes * 0.02))
        return self.peso(palavras + folga_palavras, tamanho + folga_bytes) <= fator

    def como_lista(self) -> list:
        return [int(self.palavras), round(float(self.megabytes), 3)]


@dataclass
class Pedaco:
    """Um PDF no .md, ou um pedaço dele (um PDF grande demais para caber numa parte é dividido entre
    parágrafos)."""
    rel: str  # caminho do PDF dentro da pasta do .md
    texto: str  # a seção pronta (## título, origem, corpo)
    palavras: int
    tamanho: int  # bytes
    pedaco: int = 1  # 1 = o começo do PDF
    pedacos: int = 1  # em quantos pedaços o PDF foi dividido


def _blocos(corpo: str) -> list[str]:
    """Os parágrafos do corpo (separados por linha em branco), sem quebrar um bloco de código (```) ou de
    fórmula ($$) no meio."""
    blocos, atual, cerca = [], [], ""
    for linha in corpo.split("\n"):
        tira = linha.strip()
        if cerca:
            atual.append(linha)
            if tira.startswith(cerca) and (len(atual) > 1):
                cerca = ""
            continue
        if tira.startswith("```") or tira == "$$":
            cerca = "```" if tira.startswith("```") else "$$"
            atual.append(linha)
            continue
        if not tira:
            if atual:
                blocos.append("\n".join(atual))
                atual = []
            continue
        atual.append(linha)
    if atual:
        blocos.append("\n".join(atual))
    return blocos


def _cortar_bloco(bloco: str, limites: Limites, maximo: float) -> list[str]:
    """Um bloco sozinho grande demais (um parágrafo ou uma tabela enorme): por linhas e, se ainda não der,
    por palavras."""
    for separador in ("\n", " "):
        unidades = bloco.split(separador)
        if len(unidades) < 2:
            continue
        saida, atual = [], []
        for unidade in unidades:
            if atual and limites.peso(contar_palavras(separador.join(atual + [unidade])),
                                      tamanho_em_bytes(separador.join(atual + [unidade]))) > maximo:
                saida.append(separador.join(atual))
                atual = []
            atual.append(unidade)
        if atual:
            saida.append(separador.join(atual))
        if all(limites.peso(contar_palavras(s), tamanho_em_bytes(s)) <= maximo for s in saida) or separador == " ":
            return saida
    return [bloco]


def pedacos_da_secao(relativo: str, paginas: int, corpo: str, limites: Limites) -> list[Pedaco]:
    """A seção de um PDF; se ela sozinha não cabe numa parte, vira trechos de até 1/5 de parte, cortados entre
    parágrafos, cada um com o título "(continuação)" (trechos pequenos deixam as partes do mesmo tamanho)."""
    texto = secao(relativo, paginas, corpo)
    palavras, tamanho = contar_palavras(texto), tamanho_em_bytes(texto)
    if not limites.ativo or limites.cabe(palavras, tamanho):
        return [Pedaco(relativo, texto, palavras, tamanho)]
    maximo = 0.2  # 1/5 de parte: as partes se enchem por igual
    blocos: list[str] = []
    for bloco in _blocos(corpo):
        if limites.peso(contar_palavras(bloco), tamanho_em_bytes(bloco)) > maximo:
            blocos.extend(_cortar_bloco(bloco, limites, maximo))
        else:
            blocos.append(bloco)
    grupos: list[list[str]] = []
    atual: list[str] = []
    for bloco in blocos:
        junto = "\n\n".join(atual + [bloco])
        if atual and limites.peso(contar_palavras(junto), tamanho_em_bytes(junto)) > maximo:
            grupos.append(atual)
            atual = []
        atual.append(bloco)
    if atual:
        grupos.append(atual)
    nome = exportar.escapar_markdown(Path(relativo).stem)
    origem = exportar.escapar_markdown(relativo)
    pagina_s = tr("{paginas} página{v}").format(paginas=paginas, v='s' if paginas != 1 else '')
    saida = []
    n = len(grupos)
    for i, grupo_blocos in enumerate(grupos, start=1):
        miolo = "\n\n".join(grupo_blocos)
        if i == 1:
            cabeca = tr("## {nome}\n\n*Arquivo: {origem} ({pagina_s}). Este PDF está dividido em {n} trechos.*").format(nome=nome, origem=origem, pagina_s=pagina_s, n=n)
        else:
            cabeca = tr("## {nome} (continuação, trecho {i} de {n})\n\n*Continuação de {origem}.*").format(nome=nome, i=i, n=n, origem=origem)
        fim = tr("\n\n*({nome}: continua no trecho {v}.)*").format(nome=nome, v=i + 1) if i < n else ""
        texto = f"{cabeca}\n\n{miolo}{fim}\n"
        saida.append(Pedaco(relativo, texto, contar_palavras(texto), tamanho_em_bytes(texto), i, n))
    return saida


def _empacotar(pedacos: list[Pedaco], limites: Limites, fator: float) -> list[list[Pedaco]]:
    """Enche cada parte, na ordem, até `fator` do limite (1.0 = o limite)."""
    partes: list[list[Pedaco]] = []
    atual: list[Pedaco] = []
    palavras = tamanho = 0
    for p in pedacos:
        if atual and not limites.cabe_em(palavras + p.palavras, tamanho + p.tamanho, fator):
            partes.append(atual)
            atual, palavras, tamanho = [], 0, 0
        atual.append(p)
        palavras += p.palavras
        tamanho += p.tamanho
    if atual:
        partes.append(atual)
    return partes


def dividir_em_partes(pedacos: list[Pedaco], limites: Limites) -> list[list[Pedaco]]:
    """Divide no menor número de partes em que cada uma fica abaixo dos limites, com tamanhos parecidos,
    sempre entre um PDF (ou trecho de PDF) e outro. Ex.: 3,2 vezes o limite -> 4 partes de ~80% do limite.

    O menor número de partes vem de encher cada parte até o limite; depois, procura o menor "teto" que
    ainda dá esse número de partes (assim a última não fica pequena e as outras cheias)."""
    pedacos = list(pedacos)
    if len(pedacos) < 2 or not limites.ativo:
        return [pedacos]
    minimo = len(_empacotar(pedacos, limites, 1.0))
    if minimo == 1:
        return [pedacos]
    # 1º: cortar perto de 1/N, 2/N... do total (partes do mesmo tamanho), se todas couberem
    if limites.palavras > 0 and limites.bytes > 0:
        pesos = [p.palavras / limites.palavras + p.tamanho / limites.bytes for p in pedacos]
    else:
        pesos = [limites.peso(p.palavras, p.tamanho) for p in pedacos]
    acumulados, soma = [], 0.0
    for peso in pesos:
        soma += peso
        acumulados.append(soma)
    cortes, inicio = [], 0
    for k in range(1, minimo):
        alvo = soma * k / minimo
        # o corte depois do pedaço i: entre o anterior e o próximo corte possível
        candidatos = range(inicio + 1, len(pedacos) - (minimo - k) + 1)
        if not candidatos:
            break
        corte = min(candidatos, key=lambda i: abs(acumulados[i - 1] - alvo))
        cortes.append(corte)
        inicio = corte
    if len(cortes) == minimo - 1:
        limites_cortes = [0] + cortes + [len(pedacos)]
        partes = [pedacos[a:b] for a, b in zip(limites_cortes, limites_cortes[1:])]
        if all(limites.cabe(sum(p.palavras for p in parte), sum(p.tamanho for p in parte)) for parte in partes):
            return partes
    # 2º: o menor teto que ainda dá esse número de partes (todas cabem; a última pode ficar menor)
    baixo, alto = 0.0, 1.0
    for _ in range(40):  # busca binária do teto
        meio = (baixo + alto) / 2
        if len(_empacotar(pedacos, limites, meio)) <= minimo:
            alto = meio
        else:
            baixo = meio
    return _empacotar(pedacos, limites, alto)


def nome_da_parte(nome: str, parte: int, total_partes: int) -> str:
    """ "ADM 1" -> "ADM 1.md" (uma parte só) ou "ADM 1_parte2.md"."""
    return f"{nome}.md" if total_partes == 1 else tr("{nome}_parte{parte}.md").format(nome=nome, parte=parte)


def montar(nome: str, pasta: str, pedacos: list, parte: int = 1, total_partes: int = 1,
           total_pdfs: Optional[int] = None) -> str:
    """O .md (ou uma parte dele): título, resumo, os avisos de continuação, o índice e as seções."""
    pedacos = [p if isinstance(p, Pedaco) else Pedaco(p[0], p[1], p[2], tamanho_em_bytes(p[1])) for p in pedacos]
    titulo = nome if total_partes == 1 else tr("{nome} - parte {parte} de {total_partes}").format(nome=nome, parte=parte, total_partes=total_partes)
    rels = list(dict.fromkeys(p.rel for p in pedacos))
    n = len(rels)
    total_pdfs = total_pdfs if total_pdfs is not None else n
    quando = datetime.now().strftime("%d/%m/%Y")
    pasta_md = exportar.escapar_markdown(pasta)
    if total_partes == 1:
        resumo = tr("*Compilado de {n} PDF{v} da pasta {pasta_md} em {quando}.*").format(n=n, v='s' if n != 1 else '', pasta_md=pasta_md, quando=quando)
        avisos = ""
    else:
        resumo = (tr("*Parte {parte} de {total_partes}: {n} dos {total_pdfs} PDFs da pasta {pasta_md}, compilados em {quando}.*").format(parte=parte, total_partes=total_partes, n=n, total_pdfs=total_pdfs, pasta_md=pasta_md, quando=quando))
        linhas = []
        if parte > 1:
            anterior = exportar.escapar_markdown(nome_da_parte(nome, parte - 1, total_partes))
            linhas.append(tr("> **Continuação:** este arquivo continua o conteúdo de \"{anterior}\" (parte {v} de {total_partes}).").format(anterior=anterior, v=parte - 1, total_partes=total_partes))
        if parte < total_partes:
            seguinte = exportar.escapar_markdown(nome_da_parte(nome, parte + 1, total_partes))
            linhas.append(tr("> **Continua:** o conteúdo continua em \"{seguinte}\" (parte {v} de {total_partes}).").format(seguinte=seguinte, v=parte + 1, total_partes=total_partes))
        avisos = "\n>\n".join(linhas) + "\n\n"
    marcas = {}
    for p in pedacos:
        if p.pedacos > 1:
            primeiro = min(q.pedaco for q in pedacos if q.rel == p.rel)
            ultimo = max(q.pedaco for q in pedacos if q.rel == p.rel)
            nota = []
            if primeiro > 1:
                nota.append(tr("começa na parte anterior"))
            if ultimo < p.pedacos:
                nota.append(tr("continua na parte seguinte"))
            marcas[p.rel] = f" ({'; '.join(nota)})" if nota else ""
    indice = "\n".join(f"- {exportar.escapar_markdown(rel)}{marcas.get(rel, '')}" for rel in rels)
    corpo = "\n\n---\n\n".join(p.texto.strip() for p in pedacos)
    fim = ""
    if parte < total_partes:
        seguinte = exportar.escapar_markdown(nome_da_parte(nome, parte + 1, total_partes))
        fim = tr("\n\n---\n\n> **Continua em \"{seguinte}\"** (parte {v} de {total_partes}).\n").format(seguinte=seguinte, v=parte + 1, total_partes=total_partes)
    return (tr("# {v}\n\n{resumo}\n\n{avisos}**Arquivos:**\n\n{indice}\n\n---\n\n{corpo}\n{fim}").format(v=exportar.escapar_markdown(titulo), resumo=resumo, avisos=avisos, indice=indice, corpo=corpo, fim=fim))


# ------------------------------------------------------------------------------ as opções
@dataclass
class OpcoesCompilacao:
    descrever_imagens: bool = True
    ler_escaneadas: bool = True
    transcrever_formulas: bool = False
    titulos_automaticos: bool = True  # PDFs sem marcadores: reconhece os títulos
    limite_palavras: int = LIMITE_PALAVRAS  # 0 = sem limite de palavras
    limite_mb: float = 0.0  # 0 = sem limite de tamanho
    niveis: int = 1  # em que nível de subpastas cada pasta vira um .md
    separar: int = 0  # separar os .md em pastas pelas subpastas até este nível (0 = todos juntos)
    por_arquivo: bool = False  # um .md para cada PDF (em vez de um por subpasta)

    def limites(self) -> Limites:
        return Limites(max(0, int(self.limite_palavras)), max(0.0, float(self.limite_mb)))

    def para_exportar(self) -> exportar.OpcoesTexto:
        return exportar.OpcoesTexto(
            descrever_imagens=self.descrever_imagens, ler_escaneadas=self.ler_escaneadas, usar_marcadores=True,
            titulos_automaticos=self.titulos_automaticos, transcrever_formulas=self.transcrever_formulas,
        )


def assinatura_conversao(opcoes: OpcoesCompilacao, modelo_ia: str = "") -> str:
    """O que muda o texto convertido de um PDF: as opções de conversão e o modelo da IA (o nível, a
    separação em pastas e o limite de palavras só mudam onde o texto vai parar)."""
    conversao = {
        "descrever_imagens": opcoes.descrever_imagens, "ler_escaneadas": opcoes.ler_escaneadas,
        "transcrever_formulas": opcoes.transcrever_formulas, "titulos_automaticos": opcoes.titulos_automaticos,
    }
    texto = f"{VERSAO_SECAO}|{json.dumps(conversao, sort_keys=True)}|{modelo_ia if opcoes.transcrever_formulas else ''}"
    from leitor import idioma

    if idioma.atual() != "pt":  # o texto das descrições muda com o idioma (em português, como antes)
        texto += f"|{idioma.atual()}"
    return hashlib.sha256(texto.encode()).hexdigest()[:16]


def _impressoes_antigas(grupo: Grupo, opcoes: OpcoesCompilacao, modelo_ia: str) -> set[str]:
    """As "impressões" que as versões 0.8.0 a 0.8.2 anotavam para um grupo com estes PDFs e estas opções
    (para reaproveitar os .md que elas compilaram, sem converter tudo de novo)."""
    base = {
        "descrever_imagens": opcoes.descrever_imagens, "ler_escaneadas": opcoes.ler_escaneadas,
        "transcrever_formulas": opcoes.transcrever_formulas, "titulos_automaticos": opcoes.titulos_automaticos,
        "limite_palavras": opcoes.limite_palavras,
    }
    linhas = ""
    for pdf in grupo.pdfs:
        try:
            info = pdf.stat()
            linhas += f"{grupo.relativo(pdf)}|{info.st_size}|{int(info.st_mtime)}\n"
        except OSError:
            linhas += f"{grupo.relativo(pdf)}|?\n"
    cabecalhos = [f"c1|{json.dumps(base, sort_keys=True)}|{modelo_ia}|",  # 0.8.0
                  f"c1|{json.dumps(base, sort_keys=True)}|{modelo_ia}|{grupo.descricao}|"]  # 0.8.2
    cabecalhos += [f"c1|{json.dumps(dict(base, niveis=n), sort_keys=True)}|{modelo_ia}|"  # 0.8.1
                   for n in range(1, NIVEIS_MAXIMOS + 1)]
    return {hashlib.sha256((c + linhas).encode()).hexdigest() for c in cabecalhos}


# ------------------------------------------------------------------------------ revisões (REV)
_REV = re.compile(r"(?i)(?<![a-z0-9])rev(?:is[aã]o)?[\s._-]*(\d+)(?![0-9])")


def revisao(nome: str) -> str:
    """ "IT_509.00.801_REV04_Calib.pdf" -> "REV04" ("" se o nome não tem o número da revisão)."""
    m = _REV.search(Path(nome).stem)
    return f"REV{m.group(1)}" if m else ""


def _numero_revisao(nome: str) -> Optional[int]:
    m = _REV.search(Path(nome).stem)
    return int(m.group(1)) if m else None


def nome_sem_revisao(nome: str) -> str:
    """O nome sem a revisão, para achar a revisão anterior do mesmo documento."""
    sem = _REV.sub(" ", Path(nome).stem)
    return re.sub(r"[\s._-]+", " ", sem).strip().casefold()


def sha256_do_arquivo(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


# ------------------------------------------------------------------------- a anotação do destino
def caminho_seguro(destino: Path, relativo) -> Optional[Path]:
    """O arquivo .md anotado, se for mesmo um .md dentro da pasta de destino. A anotação é um arquivo na pasta
    e poderia ter sido mexida: nunca apagar ou abrir algo fora dela ou que não seja .md."""
    if not isinstance(relativo, str) or not relativo.lower().endswith(".md") or "\\" in relativo:
        return None
    partes = relativo.split("/")
    if any(p in ("", ".", "..") or p != nome_de_arquivo(p) or p.split(".")[0].strip().upper() in _RESERVADOS
           for p in partes):
        return None
    caminho = Path(destino).joinpath(*partes)
    if not _dentro(caminho, Path(destino)):
        return None  # uma pasta no caminho é um atalho (link) para outro lugar
    return caminho


_CHAVE_SECAO = re.compile(r"^[0-9a-f]{40}$")


def _esconder(caminho: Path) -> None:
    """No Windows, marca como oculto (a pasta interna e a anotação não aparecem no Explorador)."""
    if os.name != "nt":
        return
    try:
        import ctypes

        atributos = ctypes.windll.kernel32.GetFileAttributesW(str(caminho))
        if atributos != -1 and not atributos & 0x2:
            ctypes.windll.kernel32.SetFileAttributesW(str(caminho), atributos | 0x2)
    except Exception:  # noqa: BLE001 - só aparência
        pass


def _agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Anotacao:
    """O que já foi compilado nesta pasta de destino.

    - pdfs: cada PDF compilado (caminho a partir da pasta de origem) com o conteúdo (sha256), o tamanho, a
      data, quando foi compilado e a seção convertida guardada (em .loose_compilador/secoes).
    - grupos: cada .md (chave = caminho sem a extensão) com os arquivos gravados e os PDFs que estão nele.
    - registro_pendente: linhas do registro que não puderam ser gravadas (o .csv estava aberto no Excel).
    """

    def __init__(self, destino: Path) -> None:
        self.destino = Path(destino)
        self.arquivo = self.destino / NOME_ANOTACAO
        self.dados: dict = {"versao": VERSAO, "origem": "", "pdfs": {}, "grupos": {}, "falhas": {},
                            "registro_pendente": []}
        self.antiga: Optional[dict] = None  # anotação das versões 0.8.0 a 0.8.2 (só os .md, sem os PDFs)
        try:
            dados = json.loads(self.arquivo.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(dados, dict):
            return
        if dados.get("versao") == VERSAO:
            for chave in ("pdfs", "grupos", "falhas"):
                if not isinstance(dados.get(chave), dict):
                    dados[chave] = {}
            if not isinstance(dados.get("registro_pendente"), list):
                dados["registro_pendente"] = []
            dados["pdfs"] = {k: v for k, v in dados["pdfs"].items() if isinstance(k, str) and isinstance(v, dict)}
            dados["grupos"] = {k: v for k, v in dados["grupos"].items() if isinstance(k, str) and isinstance(v, dict)}
            self.dados = dados
            if isinstance(dados.get("antiga_grupos"), dict) and dados["antiga_grupos"]:
                self.antiga = {"grupos": dados["antiga_grupos"]}
        elif dados.get("versao") == "c1" and isinstance(dados.get("grupos"), dict):
            self.antiga = dados
            # os .md antigos continuam conhecidos (para a limpeza das sobras)
            self.dados["grupos"] = {k: {"arquivos": v.get("arquivos", []), "pdfs": [], "antigo": True}
                                    for k, v in dados["grupos"].items() if isinstance(v, dict)}
            self.dados["antiga_grupos"] = {k: v for k, v in dados["grupos"].items() if isinstance(v, dict)}

    @property
    def pdfs(self) -> dict:
        return self.dados["pdfs"]

    @property
    def grupos(self) -> dict:
        return self.dados["grupos"]

    @property
    def falhas(self) -> dict:
        """PDFs que não puderam ser convertidos (protegidos, estragados...), com o tamanho e a data de então:
        enquanto o arquivo não mudar, não entram na seleção padrão."""
        return self.dados.setdefault("falhas", {})

    # ------------------------------------------------------------- seções guardadas
    @property
    def pasta_secoes(self) -> Path:
        return self.destino / PASTA_INTERNA / "secoes"

    def _arquivo_secao(self, chave) -> Optional[Path]:
        if not isinstance(chave, str) or not _CHAVE_SECAO.match(chave):
            return None
        return self.pasta_secoes / f"{chave}.txt"

    def tem_secao(self, chave) -> bool:
        arquivo = self._arquivo_secao(chave)
        return arquivo is not None and arquivo.is_file()

    def ler_secao(self, chave) -> Optional[str]:
        arquivo = self._arquivo_secao(chave)
        if arquivo is None:
            return None
        try:
            return arquivo.read_text(encoding="utf-8")
        except OSError:
            return None

    def guardar_secao(self, chave: str, corpo: str) -> None:
        arquivo = self._arquivo_secao(chave)
        if arquivo is None:
            raise ValueError(tr("chave de seção inválida"))
        nova = not (self.destino / PASTA_INTERNA).exists()
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        if nova:
            _esconder(self.destino / PASTA_INTERNA)
        _gravar(corpo, arquivo)

    def secao_do_pdf(self, rel: str) -> Optional[str]:
        """A chave da seção guardada deste PDF, se ela ainda existe."""
        anotado = self.pdfs.get(rel)
        if anotado and self.tem_secao(anotado.get("secao")):
            return anotado["secao"]
        return None

    # ------------------------------------------------------------- .md
    def arquivos(self, chave: str) -> list[str]:
        """Os .md da compilação anterior deste grupo (caminhos a partir da pasta de destino)."""
        return [a for a in self.grupos.get(chave, {}).get("arquivos", []) if isinstance(a, str)]

    def md_existe(self, chave: str) -> bool:
        arquivos = self.arquivos(chave)
        caminhos = [caminho_seguro(self.destino, a) for a in arquivos]
        return bool(arquivos) and all(c is not None and c.is_file() for c in caminhos)

    def sobras(self, grupos: list[Grupo], destino: Optional[Path] = None) -> dict[str, list[str]]:
        """Os .md de compilações anteriores que não fazem parte da lista atual (ex.: depois de mudar o nível
        das subpastas, "ADM 1.md" virou "Cadastros.md" e "Relatórios.md"). Só os que ainda existem."""
        destino = Path(destino) if destino is not None else self.destino
        atuais = {g.chave for g in grupos}
        saida = {}
        for chave, anotado in self.grupos.items():
            if chave in atuais:
                continue
            existentes = []
            for a in anotado.get("arquivos", []):
                caminho = caminho_seguro(destino, a)
                if caminho is not None and caminho.is_file():
                    existentes.append(a)
            if existentes:
                saida[chave] = existentes
        return saida

    def esquecer(self, chave: str) -> None:
        self.grupos.pop(chave, None)

    def podar(self, origem: Optional[Path] = None) -> None:
        """Esquece os PDFs que não estão em nenhum .md e não existem mais, e apaga as seções guardadas que
        nenhum PDF usa."""
        usados_em_md = {rel for g in self.grupos.values() for rel in g.get("pdfs", []) if isinstance(rel, str)}
        if origem is not None:
            for rel in list(self.pdfs):
                if rel not in usados_em_md and not (Path(origem) / rel).is_file():
                    del self.pdfs[rel]
            for rel in list(self.falhas):
                if not (Path(origem) / rel).is_file():
                    del self.falhas[rel]
        usadas = {v.get("secao") for v in self.pdfs.values()}
        try:
            for arquivo in self.pasta_secoes.glob("*.txt"):
                if arquivo.stem not in usadas and _CHAVE_SECAO.match(arquivo.stem):
                    arquivo.unlink(missing_ok=True)
        except OSError:
            log.exception("Falha ao limpar as seções guardadas")

    def gravar(self) -> None:
        self.dados["versao"] = VERSAO
        try:
            novo = not self.arquivo.exists()
            _gravar(json.dumps(self.dados, ensure_ascii=False, indent=1), self.arquivo)
            if novo:
                _esconder(self.arquivo)
        except Exception:  # noqa: BLE001
            log.exception("Não consegui gravar a anotação do compilador")


def apagar_sobras(destino: Path, sobras: dict[str, list[str]], anotacao: Anotacao,
                  registro: Optional["Registro"] = None) -> tuple[int, list[str]]:
    """Apaga os .md que sobraram (veja Anotacao.sobras) e as pastas que ficaram vazias por causa disso (só
    dentro da pasta de destino). Devolve quantos apagou e os que não conseguiu apagar."""
    destino = Path(destino)
    apagados, falhas = 0, []
    pastas: set[Path] = set()
    for chave, lista in sobras.items():
        ficou = False
        for relativo in lista:
            caminho = caminho_seguro(destino, relativo)
            if caminho is None:
                continue
            try:
                caminho.unlink(missing_ok=True)
                apagados += 1
                pastas.add(caminho.parent)
                if registro is not None:
                    registro.anotar(tr("arquivo .md apagado (não faz mais parte da compilação)"), "", relativo)
            except OSError:
                ficou = True
                falhas.append(relativo)
        if not ficou:
            anotacao.esquecer(chave)
    anotacao.gravar()
    destino_real = destino.resolve()
    # da mais funda para a de cima; rmdir só apaga pasta vazia
    for pasta in sorted(pastas, key=lambda p: len(p.parts), reverse=True):
        atual = pasta
        while _dentro(atual, destino) and atual.resolve() != destino_real:
            try:
                atual.rmdir()
            except OSError:
                break  # não está vazia (ou está aberta): fica
            atual = atual.parent
    return apagados, falhas


# ------------------------------------------------------------------------------ o registro (.csv)
def _celula(texto) -> str:
    """Um texto para o .csv: o que começa com = + - @ viraria fórmula no Excel (um nome de arquivo como
    "=HYPERLINK(...).pdf" poderia abrir um link); ganha um apóstrofo na frente e fica só texto."""
    texto = "" if texto is None else str(texto)
    return "'" + texto if texto[:1] in ("=", "+", "-", "@", "\t", "\r") else texto


class Registro:
    """O histórico do que foi compilado, em "Registro do Compilador.csv" na pasta de destino (abre no
    Excel). Cada linha: quando, o que aconteceu, o PDF, a revisão, a pasta e o .md. Se o arquivo estiver
    aberto (o Excel trava o arquivo), as linhas ficam na anotação e entram na próxima vez."""

    COLUNAS = [tr("Data e hora"), tr("O que aconteceu"), "PDF", tr("Revisão"), tr("Pasta"), tr("Arquivo .md"), tr("Detalhe")]

    def __init__(self, destino: Path, anotacao: Anotacao) -> None:
        self.arquivo = Path(destino) / NOME_REGISTRO
        self.anotacao = anotacao
        self.linhas: list[list[str]] = []

    def anotar(self, acao: str, rel: str, md: str = "", detalhe: str = "") -> None:
        nome = rel.rsplit("/", 1)[-1] if rel else ""
        pasta = rel.rsplit("/", 1)[0].replace("/", "\\") if "/" in rel else ""
        self.linhas.append([_celula(v) for v in (
            datetime.now().strftime("%d/%m/%Y %H:%M:%S"), acao, nome, revisao(nome) if nome else "", pasta,
            md.replace("/", "\\"), detalhe)])

    def gravar(self) -> bool:
        """Acrescenta as linhas ao .csv. Devolve False se não deu (elas ficam guardadas na anotação)."""
        linhas = list(self.anotacao.dados.get("registro_pendente", [])) + self.linhas
        self.linhas = []
        if not linhas:
            return True
        try:
            novo = not self.arquivo.exists()
            with open(self.arquivo, "a", encoding="utf-8-sig" if novo else "utf-8", newline="") as arquivo:
                escritor = csv.writer(arquivo, delimiter=";")
                if novo:
                    escritor.writerow(self.COLUNAS)
                escritor.writerows(linhas)
        except OSError:
            log.warning("Registro do compilador não gravado (aberto em outro programa?)")
            self.anotacao.dados["registro_pendente"] = linhas
            return False
        self.anotacao.dados["registro_pendente"] = []
        return True


# ------------------------------------------------------------------------------ a verificação
NOVA, REVISADA, MODIFICADA, MOVIDA, CONVERTER, SEM_MUDANCA, REMOVIDA = (
    "nova", "revisada", "modificada", "movida", "converter", "sem mudança", "removida")  # nomes internos
ALTERACOES = (NOVA, REVISADA, MODIFICADA, MOVIDA, CONVERTER, REMOVIDA)


@dataclass
class ItemPDF:
    """Um PDF de um .md e o que mudou nele desde a última compilação."""
    rel: str  # caminho a partir da pasta de origem ("ADM 1/Cadastros/IT_REV05.pdf"); de um removido, o antigo
    mostrado: str  # caminho dentro da pasta do .md (como aparece no .md)
    estado: str
    caminho: Optional[Path] = None  # None: o arquivo não existe mais
    anterior: str = ""  # REVISADA/MOVIDA: o caminho do PDF anterior (que não existe mais)
    detalhe: str = ""
    compilado_em: str = ""  # da versão que está no .md
    sha: str = ""  # quando foi calculado na verificação
    tamanho: int = 0
    data: int = 0
    falhou: str = ""  # não entrou da última vez (e o arquivo não mudou desde então): o motivo

    @property
    def mudou(self) -> bool:
        return self.estado in ALTERACOES

    @property
    def marcar_por_padrao(self) -> bool:
        """Entra na seleção padrão: precisa ser convertido (ou retirado do .md). Um PDF só mudado de lugar
        não precisa: a conversão guardada é reaproveitada."""
        return self.estado in (NOVA, REVISADA, MODIFICADA, CONVERTER, REMOVIDA) and not self.falhou

    @property
    def nome(self) -> str:
        return self.rel.rsplit("/", 1)[-1]

    def situacao(self) -> str:
        """Em palavras, para a lista."""
        quando = _data_curta(self.compilado_em)
        if self.estado == NOVA:
            texto = tr("nova (nunca compilada)")
        elif self.estado == REVISADA:
            antes, depois = revisao(self.anterior.rsplit("/", 1)[-1]), revisao(self.nome)
            texto = tr("revisada: {antes} → {depois}").format(antes=antes, depois=depois)
        elif self.estado == MODIFICADA:
            texto = tr("modificada (mesmo nome, conteúdo diferente)")
        elif self.estado == MOVIDA:
            texto = tr("mudou de nome ou de pasta (era {anterior}); o conteúdo é o mesmo").format(anterior=self.anterior)
        elif self.estado == CONVERTER:
            texto = self.detalhe or tr("precisa converter")
        elif self.estado == REMOVIDA:
            texto = tr("apagada da pasta (sai do .md)")
        else:
            texto = tr("sem mudança")
        if quando and self.estado != NOVA:
            texto += tr(" · compilada em {quando}").format(quando=quando)
        if self.detalhe and self.estado not in (CONVERTER,):
            texto += f" · {self.detalhe}"
        if self.falhou:
            texto += tr(" · não entrou da última vez: {falhou}").format(falhou=self.falhou)
        return texto


def _data_curta(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m/%Y %H:%M")
    except (TypeError, ValueError):
        return ""


@dataclass
class SituacaoGrupo:
    """Um .md e a situação dos PDFs dele."""
    grupo: Grupo
    itens: list[ItemPDF] = field(default_factory=list)  # os PDFs que estão na pasta (na ordem do .md)
    removidos: list[ItemPDF] = field(default_factory=list)  # os que estão no .md mas não existem mais

    @property
    def todos(self) -> list[ItemPDF]:
        return self.itens + self.removidos

    @property
    def alterados(self) -> list[ItemPDF]:
        return [i for i in self.todos if i.mudou]


@dataclass
class Entrada:
    """Um PDF no .md que vai ser montado: convertido agora ou com a seção guardada."""
    mostrado: str  # como aparece no .md
    rel: str  # chave na anotação depois de compilar
    item: Optional[ItemPDF]
    converter: bool = False
    de: str = ""  # a seção vem da anotação deste caminho (pode ser o anterior)


def _mostrado(grupo: Grupo, origem: Path, rel: str) -> str:
    caminho = Path(origem) / rel
    try:
        return caminho.relative_to(grupo.pasta).as_posix()
    except ValueError:
        return rel.rsplit("/", 1)[-1]


def verificar(grupos: list[Grupo], origem: Path, destino: Path, opcoes: OpcoesCompilacao, modelo_ia: str = "",
              anotacao: Optional[Anotacao] = None) -> list[SituacaoGrupo]:
    """Compara os PDFs da pasta de origem com o que foi compilado (a anotação da pasta de destino), sem
    converter nada. O conteúdo (sha256) só é lido quando o tamanho ou a data mudaram, ou para descobrir se
    um PDF novo é um antigo que mudou de nome ou de pasta."""
    origem = Path(origem)
    anotacao = anotacao if anotacao is not None else Anotacao(destino)
    assinatura = assinatura_conversao(opcoes, modelo_ia)
    situacoes = [SituacaoGrupo(g) for g in grupos]
    atuais: dict[str, tuple[SituacaoGrupo, Path]] = {}
    for s in situacoes:
        for pdf in s.grupo.pdfs:
            try:
                atuais[pdf.relative_to(origem).as_posix()] = (s, pdf)
            except ValueError:
                continue
    ausentes = {rel: dados for rel, dados in anotacao.pdfs.items() if rel not in atuais}
    novos: list[ItemPDF] = []
    itens: dict[str, ItemPDF] = {}

    for rel, (s, pdf) in atuais.items():
        try:
            info = pdf.stat()
            tamanho, data = info.st_size, int(info.st_mtime)
        except OSError:
            tamanho, data = -1, -1
        item = ItemPDF(rel, s.grupo.relativo(pdf), NOVA, pdf, tamanho=tamanho, data=data)
        itens[rel] = item
        anotado = anotacao.pdfs.get(rel)
        if not anotado:
            novos.append(item)
            continue
        item.compilado_em = anotado.get("compilado_em", "")
        if (tamanho, data) == (anotado.get("tamanho"), anotado.get("data")):
            item.estado = SEM_MUDANCA
        else:
            try:
                item.sha = sha256_do_arquivo(pdf)
            except OSError:
                item.sha = ""
            item.estado = SEM_MUDANCA if item.sha and item.sha == anotado.get("sha256") else MODIFICADA
        if item.estado == SEM_MUDANCA:
            if not anotacao.tem_secao(anotado.get("secao")):
                item.estado, item.detalhe = CONVERTER, tr("precisa converter (a conversão guardada se perdeu)")
            elif anotado.get("assinatura") != assinatura:
                item.estado, item.detalhe = CONVERTER, tr("precisa converter (as opções mudaram)")

    # PDFs novos: revisão de um que sumiu (mesmo nome sem a REV, na mesma pasta)?
    por_pasta: dict[tuple[str, str], list[str]] = {}
    for rel in ausentes:
        pasta = rel.rsplit("/", 1)[0] if "/" in rel else ""
        por_pasta.setdefault((pasta, nome_sem_revisao(rel.rsplit("/", 1)[-1])), []).append(rel)
    for item in list(novos):
        numero = _numero_revisao(item.nome)
        if numero is None:
            continue
        pasta = item.rel.rsplit("/", 1)[0] if "/" in item.rel else ""
        candidatos = [r for r in por_pasta.get((pasta, nome_sem_revisao(item.nome)), [])
                      if r in ausentes and _numero_revisao(r) is not None and _numero_revisao(r) != numero]
        if candidatos:
            anterior = max(candidatos, key=lambda r: _numero_revisao(r))
            item.estado, item.anterior = REVISADA, anterior
            item.compilado_em = ausentes[anterior].get("compilado_em", "")
            if _numero_revisao(anterior) > numero:
                item.detalhe = tr("atenção: a revisão nova tem número menor que a anterior")
            del ausentes[anterior]
            novos.remove(item)
    # ...ou um que mudou de nome ou de pasta (mesmo conteúdo)? Só lê o conteúdo se o tamanho bate.
    tamanhos = {}
    for rel, dados in ausentes.items():
        tamanhos.setdefault(dados.get("tamanho"), []).append(rel)
    for item in list(novos):
        candidatos = [r for r in tamanhos.get(item.tamanho, []) if r in ausentes]
        if not candidatos:
            continue
        try:
            item.sha = item.sha or sha256_do_arquivo(item.caminho)
        except OSError:
            continue
        iguais = [r for r in candidatos if ausentes[r].get("sha256") == item.sha]
        if iguais:
            anterior = iguais[0]
            item.estado, item.anterior = MOVIDA, anterior
            item.compilado_em = ausentes[anterior].get("compilado_em", "")
            if ausentes[anterior].get("assinatura") != assinatura or not anotacao.tem_secao(ausentes[anterior].get("secao")):
                item.estado, item.detalhe = CONVERTER, tr("precisa converter (era {anterior})").format(anterior=anterior)
            del ausentes[anterior]
            novos.remove(item)
    # avisos: a revisão anterior continua na pasta
    nomes_por_pasta: dict[tuple[str, str], list[str]] = {}
    for rel in atuais:
        pasta = rel.rsplit("/", 1)[0] if "/" in rel else ""
        nomes_por_pasta.setdefault((pasta, nome_sem_revisao(rel.rsplit("/", 1)[-1])), []).append(rel)
    for item in itens.values():
        numero = _numero_revisao(item.nome)
        if numero is None or item.estado == SEM_MUDANCA:
            continue
        pasta = item.rel.rsplit("/", 1)[0] if "/" in item.rel else ""
        outras = [r for r in nomes_por_pasta.get((pasta, nome_sem_revisao(item.nome)), [])
                  if r != item.rel and (_numero_revisao(r) or -1) < numero]
        if outras:
            aviso = tr("a revisão anterior (") + ", ".join(revisao(r.rsplit("/", 1)[-1]) or r for r in outras) + tr(") continua na pasta")
            item.detalhe = f"{item.detalhe}; {aviso}" if item.detalhe else aviso

    for rel, (s, _pdf) in atuais.items():
        item = itens[rel]
        falha = anotacao.falhas.get(rel)
        if item.mudou and isinstance(falha, dict) and (falha.get("tamanho"), falha.get("data")) == (item.tamanho, item.data):
            item.falhou = str(falha.get("motivo", "erro"))
        s.itens.append(item)

    # os que sumiram de vez: ficam no .md em que estavam (se ele ainda existe) ou no da pasta onde estavam
    dono: dict[str, SituacaoGrupo] = {}
    por_chave = {s.grupo.chave: s for s in situacoes}
    for chave, anotado in anotacao.grupos.items():
        s = por_chave.get(chave)
        if s is not None:
            for rel in anotado.get("pdfs", []):
                dono.setdefault(rel, s)
    for rel, dados in ausentes.items():
        s = dono.get(rel)
        if s is None:
            s = _grupo_da_pasta(situacoes, origem, rel)
        if s is None:
            continue  # a pasta inteira sumiu: o .md dela é uma sobra (veja Anotacao.sobras)
        s.removidos.append(ItemPDF(rel, _mostrado(s.grupo, origem, rel), REMOVIDA, None,
                                   compilado_em=dados.get("compilado_em", "")))
    for s in situacoes:
        s.removidos.sort(key=lambda i: ordem_natural(i.mostrado))
    return situacoes


def _grupo_da_pasta(situacoes: list[SituacaoGrupo], origem: Path, rel: str) -> Optional[SituacaoGrupo]:
    pasta = (Path(origem) / rel).parent
    melhor = None
    for s in situacoes:
        g = s.grupo
        if g.arquivo:
            continue  # um .md por PDF: o PDF que sumiu leva o .md dele junto (vira sobra), não entra em outro
        if (g.raiz and pasta == g.pasta) or (not g.raiz and _dentro(pasta, g.pasta)):
            if melhor is None or len(g.pasta.parts) > len(melhor.grupo.pasta.parts):
                melhor = s
    return melhor


def planejar(situacao: SituacaoGrupo, marcados: set[str], anotacao: Anotacao, origem: Path) -> list[Entrada]:
    """O que vai entrar no .md: os PDFs marcados são convertidos; os outros usam a seção guardada (uma
    alteração não marcada fica para depois: o .md continua com a versão anterior)."""
    entradas: list[Entrada] = []
    for item in situacao.itens:
        if item.rel in marcados:
            entradas.append(Entrada(item.mostrado, item.rel, item, converter=True))
        elif item.estado in (SEM_MUDANCA, CONVERTER, MODIFICADA):
            if anotacao.secao_do_pdf(item.rel):
                entradas.append(Entrada(item.mostrado, item.rel, item, de=item.rel))
            elif item.anterior and anotacao.secao_do_pdf(item.anterior):
                entradas.append(Entrada(_mostrado(situacao.grupo, origem, item.anterior), item.anterior, item,
                                        de=item.anterior))
        elif item.estado == MOVIDA and anotacao.secao_do_pdf(item.anterior):
            entradas.append(Entrada(item.mostrado, item.rel, item, de=item.anterior))
        elif item.estado == REVISADA and anotacao.secao_do_pdf(item.anterior):
            # a revisão nova não foi escolhida: a anterior continua no .md
            entradas.append(Entrada(_mostrado(situacao.grupo, origem, item.anterior), item.anterior, item,
                                    de=item.anterior))
        # NOVA não marcada: fica de fora
    for item in situacao.removidos:
        if item.rel not in marcados and anotacao.secao_do_pdf(item.rel):
            entradas.append(Entrada(item.mostrado, item.rel, item, de=item.rel))
    entradas.sort(key=lambda e: ordem_natural(e.mostrado))
    return entradas


def _composicao(entradas: list[Entrada], anotacao: Anotacao) -> list[list[str]]:
    return [[e.mostrado, e.rel, anotacao.pdfs.get(e.de, {}).get("secao", "") if not e.converter else "?"]
            for e in entradas]


def precisa_montar(situacao: SituacaoGrupo, marcados: set[str], anotacao: Anotacao, origem: Path,
                   limites: Optional[Limites] = None) -> bool:
    """O .md precisa ser gravado de novo: algum PDF dele foi escolhido, ou o que entra nele mudou (um PDF
    mudou de lugar, o nível das subpastas mudou...), ou o .md não existe."""
    entradas = planejar(situacao, marcados, anotacao, origem)
    if any(e.converter for e in entradas) or any(i.rel in marcados for i in situacao.removidos):
        return True
    if not entradas:
        return False
    anotado = anotacao.grupos.get(situacao.grupo.chave)
    if not anotado or not anotacao.md_existe(situacao.grupo.chave):
        return True
    limites = limites or Limites()
    anteriores = anotado.get("limites")
    if anteriores is None and "limite" in anotado:  # anotado pela 0.9.0 (só o limite de palavras)
        anteriores = [anotado["limite"], 0.0]
    if anotado.get("composicao") != _composicao(entradas, anotacao) or anotado.get("descricao") != situacao.grupo.descricao:
        return True
    if anteriores == limites.como_lista():
        return False
    # outro limite: só muda algo se o .md era dividido, ou se agora passaria do limite
    medida = anotado.get("medida")
    if len(anotado.get("arquivos", [])) == 1 and isinstance(medida, list) and len(medida) == 2:
        try:
            return limites.ativo and not limites.cabe(int(medida[0]), int(medida[1]))
        except (TypeError, ValueError):
            return True
    return True


# ------------------------------------------------------------------------------ importar os .md antigos
_CABECALHO_SECAO = re.compile(r"^## [^\n]*\n\n\*Arquivo: (.+) \((\d+) páginas?\)\*(?:\n\n|\n?$)", re.M)


def _secoes_do_md(texto: str) -> dict[str, tuple[int, str]]:
    """As seções de um .md compilado: {caminho escapado: (páginas, corpo)}."""
    achados = list(_CABECALHO_SECAO.finditer(texto))
    saida = {}
    for i, m in enumerate(achados):
        fim = achados[i + 1].start() if i + 1 < len(achados) else len(texto)
        corpo = texto[m.end():fim].rstrip()
        if i + 1 < len(achados) and corpo.endswith("---"):
            corpo = corpo[:-3]
        saida[m.group(1)] = (int(m.group(2)), corpo.strip())
    return saida


def importar_antigos(anotacao: Anotacao, grupos: list[Grupo], origem: Path, opcoes: OpcoesCompilacao,
                     modelo_ia: str = "", registro: Optional[Registro] = None) -> int:
    """Os .md compilados pelas versões 0.8.0 a 0.8.2 não tinham a anotação de cada PDF. Se os PDFs e as
    opções são os mesmos daquela compilação, as seções são lidas do próprio .md (sem converter de novo).
    Devolve quantos PDFs foram aproveitados."""
    if anotacao.antiga is None:
        return 0
    assinatura = assinatura_conversao(opcoes, modelo_ia)
    aproveitados = 0
    antigos = anotacao.antiga.get("grupos", {})
    for grupo in grupos:
        anotado = antigos.get(grupo.chave)
        if not isinstance(anotado, dict) or anotado.get("impressao") not in _impressoes_antigas(grupo, opcoes, modelo_ia):
            continue
        del antigos[grupo.chave]  # não tenta de novo (aproveitado agora, ou não dá mais para aproveitar)
        caminhos = [caminho_seguro(anotacao.destino, a) for a in anotado.get("arquivos", [])]
        if not caminhos or any(c is None or not c.is_file() for c in caminhos):
            continue
        secoes: dict[str, tuple[int, str]] = {}
        try:
            for c in caminhos:
                secoes.update(_secoes_do_md(c.read_text(encoding="utf-8")))
            quando = datetime.fromtimestamp(caminhos[0].stat().st_mtime).isoformat(timespec="seconds")
        except OSError:
            continue
        rels, composicao = [], []
        for pdf in grupo.pdfs:
            mostrado = grupo.relativo(pdf)
            achado = secoes.get(exportar.escapar_markdown(mostrado))
            if achado is None:
                continue  # ficou de fora daquela compilação (protegido, estragado...)
            paginas, corpo = achado
            try:
                sha = sha256_do_arquivo(pdf)
                info = pdf.stat()
            except OSError:
                continue
            chave = hashlib.sha256(f"{sha}|{assinatura}".encode()).hexdigest()[:40]
            anotacao.guardar_secao(chave, corpo)
            rel = pdf.relative_to(origem).as_posix()
            anotacao.pdfs[rel] = {"sha256": sha, "tamanho": info.st_size, "data": int(info.st_mtime),
                                  "secao": chave, "assinatura": assinatura, "paginas": paginas,
                                  "compilado_em": quando}
            rels.append(rel)
            composicao.append([mostrado, rel, chave])
            aproveitados += 1
            if registro is not None:
                registro.anotar(tr("registrado (já estava compilado numa versão anterior)"), rel, grupo.arquivo_md,
                                tr("compilado em {v}").format(v=_data_curta(quando)))
        if rels:
            anotacao.grupos[grupo.chave] = {"arquivos": anotado.get("arquivos", []), "pdfs": rels,
                                            "composicao": composicao, "descricao": grupo.descricao,
                                            "quando": quando}
            if len(anotado.get("arquivos", [])) == 1:
                # as partes da 0.8 ("Nome (parte 1).md") são gravadas de novo com os nomes novos (sem converter)
                anotacao.grupos[grupo.chave]["limites"] = opcoes.limites().como_lista()
    # os que não bateram (outro nível, outras opções...) ficam para uma próxima vez
    if antigos:
        anotacao.dados["antiga_grupos"] = antigos
    else:
        anotacao.dados.pop("antiga_grupos", None)
        anotacao.antiga = None
    anotacao.dados["origem"] = str(origem)
    return aproveitados


# ------------------------------------------------------------------------------- compilar
@dataclass
class ResultadoGrupo:
    grupo: Grupo
    arquivos: list[str] = field(default_factory=list)  # os .md gravados (caminhos a partir da pasta de destino)
    palavras: int = 0
    pdfs_ok: int = 0  # PDFs no .md
    convertidos: int = 0  # PDFs convertidos agora
    problemas: list[str] = field(default_factory=list)  # PDFs que ficaram de fora (e por quê)
    avisos: list[str] = field(default_factory=list)
    resumo: exportar.ResumoTexto = field(default_factory=exportar.ResumoTexto)
    pulado: bool = False  # nada a fazer


def _gravar(texto: str, destino: Path) -> None:
    from leitor.documento import gravar_com_seguranca

    gravar_com_seguranca(texto.encode("utf-8"), destino)


def converter_pdf(pdf: Path, opcoes: OpcoesCompilacao, ocr=None, ia=None, resumo=None, progresso=None,
                  etapa=None, cancelado=None) -> tuple[str, int, str]:
    """Converte um PDF: (corpo da seção, páginas, sha256). Levanta ValueError com o motivo se não der."""
    try:
        dados = pdf.read_bytes()
    except OSError as erro:
        raise ValueError(tr("não abriu ({erro})").format(erro=erro)) from erro
    sha = hashlib.sha256(dados).hexdigest()
    try:
        doc = pymupdf.open(stream=dados, filetype="pdf")
    except Exception as erro:  # noqa: BLE001
        raise ValueError(tr("não abriu ({erro})").format(erro=erro)) from erro
    try:
        if doc.needs_pass and not doc.authenticate(""):
            raise ValueError(tr("protegido por senha"))
        if doc.page_count == 0:
            raise ValueError(tr("sem páginas"))
        try:
            marcadores = mod_marcadores.ler(doc)
        except Exception:  # noqa: BLE001 - marcadores estragados: o PDF entra sem eles
            marcadores = []
        md = exportar.markdown(doc, pdf.name, list(range(doc.page_count)), marcadores, progresso=progresso,
                               cancelado=cancelado, opcoes=opcoes.para_exportar(), ocr=ocr, resumo=resumo, ia=ia,
                               etapa=etapa)
        return corpo_do_pdf(md), doc.page_count, sha
    finally:
        doc.close()


def compilar_grupo(
    situacao: SituacaoGrupo, origem: Path, destino: Path, opcoes: OpcoesCompilacao, anotacao: Anotacao,
    marcados: set[str], ocr=None, ia=None, modelo_ia: str = "", registro: Optional[Registro] = None,
    progresso: Optional[Callable[[int, int, int, int], None]] = None, etapa: Optional[Callable[[str], None]] = None,
    cancelado: Optional[Callable[[], bool]] = None,
) -> ResultadoGrupo:
    """Monta o .md do grupo (sobrescrevendo o que existe): converte os PDFs marcados e usa as seções
    guardadas para os outros. progresso(pdf, total_a_converter, pagina, total_de_paginas)."""
    grupo = situacao.grupo
    origem, destino = Path(origem), Path(destino)
    resultado = ResultadoGrupo(grupo)
    limites = opcoes.limites()
    if not precisa_montar(situacao, marcados, anotacao, origem, limites):
        resultado.pulado = True
        return resultado
    assinatura = assinatura_conversao(opcoes, modelo_ia)
    entradas = planejar(situacao, marcados, anotacao, origem)
    a_converter = [e for e in entradas if e.converter]
    agora = _agora()
    mudancas: list[tuple[str, ItemPDF, str]] = []  # (ação, item, detalhe) para o registro, depois de gravar
    finais: list[Entrada] = []
    feitos = 0
    for entrada in entradas:
        item = entrada.item
        if not entrada.converter:
            finais.append(entrada)
            continue
        if cancelado and cancelado():
            raise CompilacaoCancelada()
        n = feitos
        if progresso:
            progresso(n, len(a_converter), 0, 0)
        try:
            corpo, paginas, sha = converter_pdf(
                item.caminho, opcoes, ocr, ia, resultado.resumo,
                (lambda f, t, n=n: progresso(n, len(a_converter), f, t)) if progresso else None, etapa, cancelado)
        except exportar.ExportacaoCancelada:
            raise CompilacaoCancelada() from None
        except Exception as erro:  # noqa: BLE001 - um PDF com problema não impede os outros
            if not isinstance(erro, ValueError):
                log.exception("Falha ao converter %s", item.caminho)
            motivo = str(erro) if isinstance(erro, ValueError) else tr("falhou na conversão ({erro})").format(erro=erro)
            resultado.problemas.append(f"{item.mostrado}: {motivo}")
            # fica a versão anterior, se havia
            antiga = item.anterior if item.anterior and anotacao.secao_do_pdf(item.anterior) else (
                item.rel if anotacao.secao_do_pdf(item.rel) else "")
            if antiga:
                finais.append(Entrada(_mostrado(grupo, origem, antiga), antiga, item, de=antiga))
                resultado.problemas[-1] += tr(" (ficou a versão anterior no .md)")
            else:
                resultado.problemas[-1] += tr(" (ficou de fora)")
            mudancas.append((tr("não compilado"), item, motivo))
            anotacao.falhas[item.rel] = {"tamanho": item.tamanho, "data": item.data, "motivo": motivo,
                                         "quando": agora}
            feitos += 1
            continue
        chave = hashlib.sha256(f"{sha}|{assinatura}".encode()).hexdigest()[:40]
        anotacao.guardar_secao(chave, corpo)
        try:
            info = item.caminho.stat()
            tamanho, data = info.st_size, int(info.st_mtime)
        except OSError:
            tamanho, data = item.tamanho, item.data
        anotacao.pdfs[item.rel] = {"sha256": sha, "tamanho": tamanho, "data": data, "secao": chave,
                                   "assinatura": assinatura, "paginas": paginas, "compilado_em": agora}
        if item.anterior and item.anterior != item.rel:
            anotacao.pdfs.pop(item.anterior, None)
        anotacao.falhas.pop(item.rel, None)
        finais.append(Entrada(item.mostrado, item.rel, item, de=item.rel))
        acao = {NOVA: tr("compilado (novo)"), REVISADA: tr("compilado (revisão nova)"), MODIFICADA: tr("compilado (modificado)"),
                CONVERTER: tr("compilado de novo"), MOVIDA: tr("compilado de novo")}.get(item.estado, tr("compilado de novo (escolhido)"))
        detalhe = ""
        if item.estado == REVISADA:
            detalhe = tr("{v} → {v2} (antes: {v3})").format(v=revisao(item.anterior.rsplit('/', 1)[-1]), v2=revisao(item.nome), v3=item.anterior.rsplit('/', 1)[-1])
        elif item.estado in (CONVERTER, MOVIDA):
            detalhe = item.detalhe or item.situacao()
        mudancas.append((acao, item, detalhe))
        resultado.convertidos += 1
        feitos += 1
    if progresso and a_converter:
        progresso(len(a_converter), len(a_converter), 0, 0)

    # o que só mudou de lugar passa para o caminho novo; o que não mudou ganha a data nova (se mudou só a data)
    for entrada in finais:
        item = entrada.item
        if item is None or entrada.converter:
            continue
        if item.estado == MOVIDA and entrada.de == item.anterior and entrada.rel == item.rel:
            dados = dict(anotacao.pdfs.pop(item.anterior))
            dados.update(tamanho=item.tamanho, data=item.data)
            anotacao.pdfs[item.rel] = dados
            entrada.de = item.rel
            mudancas.append((tr("mudou de nome ou de pasta (conversão aproveitada)"), item, tr("antes: {anterior}").format(anterior=item.anterior)))
        elif item.estado == SEM_MUDANCA and item.sha and entrada.de == item.rel:
            anotacao.pdfs[item.rel].update(tamanho=item.tamanho, data=item.data)
    for item in situacao.removidos:
        if item.rel in marcados:
            anotacao.pdfs.pop(item.rel, None)
            mudancas.append((tr("retirado do .md (apagado da pasta de origem)"), item, ""))

    finais.sort(key=lambda e: ordem_natural(e.mostrado))
    pedacos: list[Pedaco] = []
    n_pdfs = 0
    for entrada in finais:
        anotado = anotacao.pdfs.get(entrada.de, {})
        corpo = anotacao.ler_secao(anotado.get("secao"))
        if corpo is None:
            resultado.problemas.append(tr("{mostrado}: a conversão guardada se perdeu (marque para converter)").format(mostrado=entrada.mostrado))
            continue
        try:
            paginas = int(anotado.get("paginas", 0))
        except (TypeError, ValueError):
            paginas = 0
        pedacos.extend(pedacos_da_secao(entrada.mostrado, paginas, corpo, limites))
        n_pdfs += 1
    if cancelado and cancelado():
        raise CompilacaoCancelada()
    velhos = anotacao.arquivos(grupo.chave)
    if not pedacos:
        resultado.avisos.append(tr("Nenhum PDF pôde entrar no .md: nada foi gravado."))
        if registro is not None:
            for acao, item, detalhe in mudancas:
                registro.anotar(acao, item.rel, "", detalhe)
        return resultado

    partes = dividir_em_partes(pedacos, limites)
    nomes = [nome_da_parte(grupo.nome, i, len(partes)) for i in range(1, len(partes) + 1)]
    nomes = [f"{grupo.saida}/{n}" if grupo.saida else n for n in nomes]  # a partir da pasta de destino
    for i, (nome, parte) in enumerate(zip(nomes, partes), start=1):
        caminho = caminho_seguro(destino, nome)
        if caminho is None:  # não acontece: os nomes já passaram por nome_de_arquivo
            raise ValueError(tr("Nome de arquivo inválido: {nome}").format(nome=nome))
        caminho.parent.mkdir(parents=True, exist_ok=True)
        texto = montar(grupo.nome, grupo.descricao, parte, i, len(partes), n_pdfs)
        _gravar(texto, caminho)
        if limites.ativo and limites.peso(contar_palavras(texto), tamanho_em_bytes(texto)) > 1:
            resultado.avisos.append(tr("{nome} passou um pouco do limite (os avisos e o índice da parte).").format(nome=nome))
    resultado.arquivos = nomes
    resultado.pdfs_ok = n_pdfs
    resultado.palavras = sum(p.palavras for p in pedacos)
    cortados = list(dict.fromkeys(p.rel for p in pedacos if p.pedacos > 1))
    if cortados:
        resultado.avisos.append(tr("Grande demais para caber numa parte sozinho, dividido em trechos (entre parágrafos): ") + ", ".join(cortados))
    # partes de uma compilação anterior que não existem mais nesta (ex.: eram 3, agora são 2)
    for velho in velhos:
        caminho = caminho_seguro(destino, velho)
        if velho not in nomes and caminho is not None:
            try:
                caminho.unlink(missing_ok=True)
            except OSError:
                resultado.avisos.append(tr("Não consegui apagar o arquivo antigo {velho}.").format(velho=velho))
    anotacao.grupos[grupo.chave] = {
        "arquivos": nomes, "pdfs": [e.de for e in finais], "composicao": _composicao(finais, anotacao),
        "descricao": grupo.descricao, "pasta": str(grupo.pasta), "quando": agora, "limites": limites.como_lista(),
        "medida": [sum(p.palavras for p in pedacos), sum(p.tamanho for p in pedacos)],
    }
    anotacao.dados["origem"] = str(origem)
    if registro is not None:
        md = nomes[0] if len(nomes) == 1 else tr("{chave}.md ({v} partes)").format(chave=grupo.chave, v=len(nomes))
        for acao, item, detalhe in mudancas:
            registro.anotar(acao, item.rel, md, detalhe)
    return resultado


def relatorio(situacoes: list[SituacaoGrupo], arquivo: Path) -> None:
    """A verificação em .csv (abre no Excel): cada PDF, a revisão, o .md, a situação e quando foi compilado."""
    with open(arquivo, "w", encoding="utf-8-sig", newline="") as saida:
        escritor = csv.writer(saida, delimiter=";")
        escritor.writerow(["PDF", tr("Revisão"), tr("Pasta"), tr("Arquivo .md"), tr("Mudou?"), tr("Situação"), tr("Compilado em")])
        for s in situacoes:
            for item in s.todos:
                pasta = item.rel.rsplit("/", 1)[0].replace("/", "\\") if "/" in item.rel else ""
                escritor.writerow([_celula(v) for v in (
                    item.nome, revisao(item.nome), pasta, s.grupo.arquivo_md.replace("/", "\\"),
                    tr("sim") if item.mudou else tr("não"), item.situacao(), _data_curta(item.compilado_em))])
