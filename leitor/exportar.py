"""Arquivos a partir do documento: cópia menor, páginas como imagem e o texto em Markdown.

- diminuir(): recomprime as imagens (na resolução escolhida), deixa só as letras
  usadas de cada fonte e regrava o arquivo do zero.
- imagens(): cada página vira um PNG ou JPG.
- markdown(): o texto, página por página. Os marcadores (ou, sem eles, os títulos
  reconhecidos como no índice automático) viram os títulos do texto (#, ##, ###),
  o que ajuda ferramentas como o NotebookLM. As imagens podem entrar descritas
  pelo OCR inteligente (o texto delas, o tipo e o que está em destaque). Páginas
  escaneadas usam a conversão da IA ou o texto do OCR.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import pymupdf

from leitor.marcadores import Marcador
from leitor.ocr.texto_markdown import escapar_markdown
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

# nível -> (resolução das imagens em dpi, qualidade JPEG, descrição)
NIVEIS = {
    "qualidade": (200, 85, tr("Boa qualidade (imagens até 200 dpi)")),
    "equilibrado": (150, 75, tr("Equilibrado (imagens até 150 dpi)")),
    "menor": (100, 60, tr("Arquivo menor (imagens até 100 dpi; bom para tela, não para imprimir)")),
}
FORMATOS_IMAGEM = {"PNG": "png", "JPG": "jpg"}


class ExportacaoCancelada(Exception):
    pass


# ------------------------------------------------------------- cópia menor


def diminuir(doc: pymupdf.Document, nivel: str) -> None:
    """Diminui o documento dado (use uma cópia!)."""
    dpi, qualidade, _ = NIVEIS[nivel]
    doc.rewrite_images(dpi_threshold=dpi + 20, dpi_target=dpi, quality=qualidade, lossy=True, lossless=True,
                       bitonal=True, color=True, gray=True)
    try:
        doc.subset_fonts()  # só as letras usadas de cada fonte
    except Exception:  # noqa: BLE001 - se não der, as fontes ficam inteiras (o arquivo só fica maior)
        log.exception("Não consegui reduzir as fontes")


# ------------------------------------------------------- páginas como imagem


def imagens(
    doc: pymupdf.Document, paginas: list[int], pasta: Path, nome_base: str, formato: str = "png", dpi: int = 150,
    progresso: Optional[Callable[[int, int], None]] = None, cancelado: Optional[Callable[[], bool]] = None,
) -> list[Path]:
    """Grava cada página como imagem na pasta. Devolve os arquivos criados."""
    from leitor.documento import gravar_com_seguranca

    feitos = []
    digitos = max(3, len(str(doc.page_count)))
    for k, indice in enumerate(paginas):
        if cancelado and cancelado():
            raise ExportacaoCancelada()
        pix = doc[indice].get_pixmap(dpi=dpi, alpha=False, annots=True)
        if formato == "jpg":
            dados = pix.tobytes("jpg", jpg_quality=90)
        else:
            dados = pix.tobytes("png")
        destino = pasta / tr("{nome_base} - página {n}.{formato}").format(nome_base=nome_base, n=f"{indice + 1:0{digitos}d}", formato=formato)
        gravar_com_seguranca(dados, destino)
        feitos.append(destino)
        if progresso:
            progresso(k + 1, len(paginas))
    return feitos


# ------------------------------------------------------------ texto (Markdown)

LADO_MINIMO_IMAGEM = 40.0  # pontos (1,4 cm): menores que isso são ícones e marcadores de lista
FRACAO_MINIMA_IMAGEM = 0.006  # da área da página
FRACAO_FUNDO = 0.6  # numa página com texto, imagem que cobre mais que isso é fundo (marca d'água, papel)
REPETICOES_DECORATIVAS = 3  # a mesma imagem em 3 páginas ou mais: logotipo, cabeçalho, rodapé


@dataclass
class OpcoesTexto:
    descrever_imagens: bool = False  # o OCR inteligente lê cada imagem e diz o tipo dela e o que está em destaque
    ler_escaneadas: bool = False  # páginas sem texto que o OCR ainda não leu: lê agora
    usar_marcadores: bool = True  # os marcadores viram títulos (#, ##, ###...)
    titulos_automaticos: bool = False  # sem marcadores: reconhece os títulos como o índice automático
    transcrever_formulas: bool = False  # imagens de fórmulas viram LaTeX ($$ ... $$), lidas pela IA


@dataclass
class ResumoTexto:
    """O que aconteceu na exportação (para avisar no fim)."""

    imagens_descritas: int = 0
    imagens_repetidas: int = 0
    imagens_sem_leitura: int = 0
    paginas_ocr: int = 0  # páginas escaneadas que entraram com o texto do OCR
    paginas_ia: int = 0  # páginas escaneadas que entraram com a conversão da IA
    paginas_sem_texto: int = 0
    titulos: int = 0
    titulos_automaticos: bool = False
    formulas: int = 0  # fórmulas transcritas (em LaTeX)
    formulas_incompletas: int = 0  # a IA não terminou direito: conferir
    formulas_sem_leitura: int = 0  # pareciam fórmulas, mas a IA não conseguiu ler


def _paragrafo(texto: str) -> str:
    """Junta as linhas de um bloco num parágrafo (desfazendo as palavras quebradas com hífen)."""
    linhas = [linha.strip() for linha in texto.splitlines() if linha.strip()]
    saida = ""
    for linha in linhas:
        if saida.endswith("-") and linha[:1].islower():
            saida = saida[:-1] + linha
        else:
            saida = f"{saida} {linha}".strip()
    return saida


def _area_util(pagina: pymupdf.Page) -> pymupdf.Rect:
    """O retângulo da página no sistema sem giro (o mesmo das imagens, do texto e do OCR)."""
    return pagina.rect * pagina.derotation_matrix if pagina.rotation else pagina.rect


def _imagens_da_pagina(pagina: pymupdf.Page) -> list[tuple[pymupdf.Rect, str]]:
    """As imagens desenhadas na página: (onde, impressão digital do conteúdo)."""
    limite = _area_util(pagina)
    saida = []
    for info in pagina.get_image_info(hashes=True):
        area = pymupdf.Rect(info["bbox"]) & limite
        if area.is_empty or area.is_infinite:
            continue
        digest = info.get("digest")
        saida.append((area, digest.hex() if isinstance(digest, (bytes, bytearray)) else str(digest or "")))
    return saida


def _imagem_relevante(area: pymupdf.Rect, pagina: pymupdf.Rect) -> bool:
    if area.width < LADO_MINIMO_IMAGEM or area.height < LADO_MINIMO_IMAGEM:
        return False
    fracao = (area.width * area.height) / max(1.0, pagina.width * pagina.height)
    return FRACAO_MINIMA_IMAGEM <= fracao <= FRACAO_FUNDO


class _LeitorOCR:
    """O OCR com memória: o que já foi lido (no painel ou numa exportação) não é lido de novo."""

    def __init__(self, motor=None, cancelado: Optional[Callable[[], bool]] = None):
        self.motor = motor
        self.cancelado = cancelado
        self._cache = None

    def _memoria(self):
        if self._cache is None:
            from leitor.ocr.cache import CacheOCR

            self._cache = CacheOCR()
        return self._cache

    def ler(self, pagina: pymupdf.Page, chave_de, area: Optional[pymupdf.Rect] = None, pode_ler: bool = True):
        """ResultadoPagina da página (ou da área), da memória ou lido agora; None se não der."""
        tupla = (round(area.x0, 2), round(area.y0, 2), round(area.x1, 2), round(area.y1, 2)) if area else None
        try:
            chave = chave_de(tupla)
            resultado = self._memoria().ler(chave)
        except Exception:  # noqa: BLE001 - sem a memória, só não aproveita o que já foi lido
            log.exception("Não consegui ler a memória do OCR")
            chave, resultado = None, None
        if resultado is not None or not pode_ler or self.motor is None:
            return resultado
        try:
            resultado = self.motor.ler_pagina(pagina, area=area, cancelado=self.cancelado)
        except Exception:  # noqa: BLE001
            if self.cancelado and self.cancelado():
                raise ExportacaoCancelada() from None
            log.exception("O OCR falhou na página %d", pagina.number + 1)
            return None
        if chave:
            self._memoria().gravar(chave, resultado)
        return resultado


class _LeitorFormulas:
    """A IA lendo fórmulas, com memória: a mesma imagem não é lida duas vezes (nem nesta exportação,
    nem nas próximas)."""

    def __init__(self, motor, cancelado: Optional[Callable[[], bool]] = None):
        self.motor = motor
        self.cancelado = cancelado
        self._ja_lidas: dict[str, object] = {}
        self._cache = None
        self.falhas = 0

    def ler(self, pagina: pymupdf.Page, area: pymupdf.Rect):
        """A Formula da área (None se a IA não conseguiu ler uma fórmula)."""
        from leitor.ocr import docling, formulas, ia

        try:
            folha = docling.folha_da_formula(pagina, area)
        except Exception:  # noqa: BLE001
            log.exception("Não consegui recortar a fórmula da página %d", pagina.number + 1)
            return None
        if folha.impressao in self._ja_lidas:
            return self._ja_lidas[folha.impressao]
        chave = ia.chave_formula(folha.impressao)
        if self._cache is None:
            self._cache = ia.CacheIA()
        resultado = self._cache.ler(chave)
        if resultado is None:
            try:
                resultado = self.motor.ler_formula(folha, cancelado=self.cancelado)
            except docling.ConversaoCancelada:
                raise ExportacaoCancelada() from None
            except Exception:  # noqa: BLE001 - uma fórmula que falha não impede o resto
                if self.cancelado and self.cancelado():
                    raise ExportacaoCancelada() from None
                log.exception("A IA não conseguiu ler a fórmula da página %d", pagina.number + 1)
                self.falhas += 1
                return None
            self._cache.gravar(chave, resultado)
        formula = formulas.ler_resultado(resultado.doctags, simbolo=folha.simbolo)
        self._ja_lidas[folha.impressao] = formula
        return formula


def _texto_da_ia(pagina: pymupdf.Page) -> Optional[str]:
    """A página convertida pela IA (só se já estiver na memória: a exportação não roda a IA)."""
    try:
        from leitor.ocr import ia

        if not ia.ARQUIVOS:
            return None
        resultado = ia.CacheIA().ler(ia.chave_ia(pagina))
        return resultado.markdown().strip() if resultado is not None else None
    except Exception:  # noqa: BLE001
        log.exception("Não consegui ler a memória da IA")
        return None


def _titulos_automaticos(doc: pymupdf.Document, paginas: list[int],
                         cancelado: Optional[Callable[[], bool]]) -> list[Marcador]:
    from leitor import indice_automatico

    try:
        propostas, _avisos = indice_automatico.gerar(doc, cancelado=cancelado)
    except indice_automatico.Cancelado:
        raise ExportacaoCancelada() from None
    escolhidas = set(paginas)
    for proposta in propostas:  # a mais confiável primeiro (o sumário impresso, depois os títulos)
        marcadores = [m for m in proposta.marcadores if m.tem_destino and m.pagina in escolhidas]
        if marcadores:
            return marcadores
    return []


def _titulo(m: Marcador) -> str:
    return f"{'#' * min(6, m.nivel + 1)} {escapar_markdown(m.titulo)}"


def markdown(
    doc: pymupdf.Document, nome: str, paginas: list[int], marcadores: Optional[list[Marcador]] = None,
    progresso: Optional[Callable[[int, int], None]] = None, cancelado: Optional[Callable[[], bool]] = None,
    opcoes: Optional[OpcoesTexto] = None, ocr=None, resumo: Optional[ResumoTexto] = None,
    ia=None, etapa: Optional[Callable[[str], None]] = None,
) -> str:
    """O texto das páginas em Markdown.

    - Os marcadores viram títulos (#, ##, ###, um nível para cada nível de marcador) ou, sem marcadores,
      os títulos reconhecidos como no índice automático (opcoes.titulos_automaticos).
    - opcoes.descrever_imagens: cada imagem entra no lugar dela, descrita pelo OCR inteligente
      (`ocr` é o motor do OCR; o que já foi lido vem da memória).
    - Páginas escaneadas usam a conversão da IA ou o texto do OCR (da memória ou, com
      opcoes.ler_escaneadas, lido agora).
    - opcoes.transcrever_formulas: imagens que parecem fórmulas são lidas pela IA (`ia` é o modelo,
      leitor/ocr/docling.py) e entram em LaTeX: $$ ... $$ sozinhas, $ ... $ no meio do texto (um
      símbolo numa tabela). `etapa` recebe o que está sendo feito ("fórmula 3 de 12").
    """
    from leitor.ocr import formulas
    from leitor.ocr.cache import chaveador

    opcoes = opcoes or OpcoesTexto()
    resumo = resumo if resumo is not None else ResumoTexto()
    leitor_ocr = _LeitorOCR(ocr, cancelado)
    leitor_formulas = _LeitorFormulas(ia, cancelado) if (opcoes.transcrever_formulas and ia is not None) else None

    def conferir() -> None:
        if cancelado and cancelado():
            raise ExportacaoCancelada()

    titulos = [m for m in (marcadores or []) if m.tem_destino and m.pagina in paginas] if opcoes.usar_marcadores else []
    if not titulos and opcoes.titulos_automaticos:
        titulos = _titulos_automaticos(doc, paginas, cancelado)
        resumo.titulos_automaticos = bool(titulos)
    resumo.titulos = len(titulos)
    por_pagina: dict[int, list[Marcador]] = {}
    for m in titulos:
        por_pagina.setdefault(m.pagina, []).append(m)
    com_titulos = bool(por_pagina)
    estilo_titulos_lidos = "negrito" if com_titulos else "abaixo"

    imagens: dict[int, list[tuple[pymupdf.Rect, str]]] = {}
    decorativas: set[str] = set()
    if opcoes.descrever_imagens or leitor_formulas is not None:
        contagem: dict[str, int] = {}
        for indice in paginas:
            conferir()
            imagens[indice] = _imagens_da_pagina(doc[indice])
            for digest in {d for _, d in imagens[indice] if d}:
                contagem[digest] = contagem.get(digest, 0) + 1
        decorativas = {d for d, n in contagem.items() if n >= REPETICOES_DECORATIVAS}
    numero_da_imagem: dict[str, int] = {}
    total_imagens = 0

    partes = [f"# {escapar_markdown(Path(nome).stem)}", tr("*Texto exportado do PDF em {v:%d/%m/%Y}.*").format(v=datetime.now())]
    for k, indice in enumerate(paginas):
        conferir()
        pagina = doc[indice]
        memoria_chave: list = []

        def chave_de(area, pagina=pagina, memoria_chave=memoria_chave):  # desenha a página só se precisar
            if not memoria_chave:
                memoria_chave.append(chaveador(pagina))
            return memoria_chave[0](area)

        partes.append(tr("*Página {v}*").format(v=indice + 1) if com_titulos else tr("## Página {v}").format(v=indice + 1))
        pendentes = sorted(por_pagina.get(indice, []), key=lambda m: (m.ponto or (0, 0))[1])
        blocos = [b for b in pagina.get_text("blocks", sort=True) if b[6] == 0 and b[4].strip()]
        if not blocos:  # página escaneada (ou só com imagem): o texto vem da IA ou do OCR
            for m in pendentes:
                partes.append(_titulo(m))
            texto_ia = _texto_da_ia(pagina)
            if texto_ia:
                from leitor.ocr.descrever import ajustar_titulos

                partes.append(ajustar_titulos(texto_ia, estilo_titulos_lidos))
                resumo.paginas_ia += 1
            else:
                from leitor.ocr.descrever import texto_da_pagina

                resultado = leitor_ocr.ler(pagina, chave_de, None, pode_ler=opcoes.ler_escaneadas)
                texto = texto_da_pagina(resultado, estilo_titulos_lidos) if resultado is not None else ""
                if texto:
                    partes.append(texto)
                    resumo.paginas_ocr += 1
                else:
                    resumo.paginas_sem_texto += 1
                    if resultado is None:
                        partes.append(tr("*(Página sem texto. Use o OCR para ler o texto dela antes de exportar.)*"))
                    else:
                        partes.append(tr("*(Página sem texto legível.)*"))
            if progresso:
                progresso(k + 1, len(paginas))
            continue
        # o que vai na página, de cima para baixo: blocos de texto, imagens e fórmulas
        itens: list[tuple[float, float, str, object]] = [
            (b[1], b[0], "texto", escapar_markdown(_paragrafo(b[4]))) for b in blocos
        ]
        area_pagina = _area_util(pagina)
        for area, digest in imagens.get(indice, []):
            if digest in decorativas:
                continue
            if leitor_formulas is not None and formulas.parece_imagem_de_formula(pagina, area):
                no_meio = formulas.no_meio_do_texto(area, blocos)
                y = area.y0
                if no_meio:  # um símbolo no começo de uma linha de tabela: vai antes do primeiro texto à direita
                    centro = (area.y0 + area.y1) / 2
                    na_linha = [b for b in blocos if b[1] - 2 <= centro <= b[3] + 2 and b[0] >= area.x1 - 2]
                    if na_linha:
                        y = min(na_linha, key=lambda b: b[0])[1] - 0.01
                itens.append((y, area.x0, "formula", (area, digest, no_meio)))
            elif opcoes.descrever_imagens and _imagem_relevante(area, area_pagina):
                itens.append((area.y0, area.x0, "imagem", (area, digest)))
        itens.sort(key=lambda item: (round(item[0], 1), item[1]))
        total_formulas = sum(1 for item in itens if item[2] == "formula")
        formula_da_pagina = 0
        prefixo = ""  # um símbolo lido, esperando o texto da linha dele
        for y0, _x0, tipo, conteudo in itens:
            if prefixo and tipo != "texto":
                partes.append(prefixo)
                prefixo = ""
            while pendentes and (pendentes[0].ponto is None or pendentes[0].ponto[1] <= y0 + 2):
                m = pendentes.pop(0)
                partes.append(_titulo(m))
                if tipo == "texto" and _igual(conteudo, m.titulo):
                    conteudo = ""  # o próprio título: já saiu como título
            if tipo == "texto":
                if conteudo:
                    partes.append(f"{prefixo}: {conteudo}" if prefixo else conteudo)
                    prefixo = ""
                continue
            conferir()
            if tipo == "formula":
                area, digest, no_meio = conteudo
                formula_da_pagina += 1
                if etapa:
                    etapa(tr("fórmula {formula_da_pagina} de {total_formulas} da página {v}").format(formula_da_pagina=formula_da_pagina, total_formulas=total_formulas, v=indice + 1))
                formula = leitor_formulas.ler(pagina, area)
                if formula is None:
                    resumo.formulas_sem_leitura += 1
                    if not (opcoes.descrever_imagens and _imagem_relevante(area, area_pagina)):
                        continue
                    conteudo = (area, digest)  # não era fórmula (ou a IA não leu): entra como imagem
                else:
                    resumo.formulas += 1
                    md = formula.markdown(no_meio_do_texto=no_meio)
                    if not formula.completa:
                        resumo.formulas_incompletas += 1
                        md += tr(" *(fórmula lida pela IA, talvez incompleta: confira no PDF)*")
                    if no_meio:
                        prefixo = f"{prefixo} {md}".strip()
                    else:
                        partes.append(md)
                    continue
            area, digest = conteudo
            total_imagens += 1
            from leitor.ocr import descrever

            if digest and digest in numero_da_imagem:
                partes.append(descrever.imagem_repetida(total_imagens, numero_da_imagem[digest]))
                resumo.imagens_repetidas += 1
                continue
            if digest:
                numero_da_imagem[digest] = total_imagens
            resultado = leitor_ocr.ler(pagina, chave_de, area)
            if resultado is None:
                partes.append(descrever.imagem_sem_leitura(total_imagens))
                resumo.imagens_sem_leitura += 1
            else:
                partes.append(descrever.descrever_imagem(resultado, total_imagens))
                resumo.imagens_descritas += 1
        if prefixo:
            partes.append(prefixo)
        for m in pendentes:
            partes.append(_titulo(m))
        if progresso:
            progresso(k + 1, len(paginas))
    if leitor_formulas is not None:
        resumo.formulas_sem_leitura = max(resumo.formulas_sem_leitura, leitor_formulas.falhas)
    return "\n\n".join(partes).strip() + "\n"


def _igual(a: str, b: str) -> bool:
    simples = lambda t: re.sub(r"\W+", " ", t).strip().lower()  # noqa: E731
    return simples(a) == simples(b)
