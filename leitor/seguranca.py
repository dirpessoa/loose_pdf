"""Segurança do PDF: o que ele traz de arriscado, cópia limpa para enviar e tarjas.

- analisar(): procura no arquivo programas embutidos (JavaScript), ações que
  rodam sozinhas, arquivos anexados, formulários que mandam dados para fora e
  conteúdo multimídia. O Loose PDF não executa nem abre nada disso; o
  aviso serve para você saber o que o arquivo leva antes de passá-lo adiante.
- limpar(): tira do documento o que não precisa ir junto (informações do
  arquivo, programas, anexos, miniaturas, links para fora e, se pedido, todas as
  anotações e o texto invisível).
- Tarjas: escondem um trecho apagando de verdade o que está debaixo (texto,
  pedaço de imagem e desenhos), e não só cobrindo com um retângulo preto.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

import pymupdf
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

MAX_OBJETOS_ANALISADOS = 300_000  # arquivos gigantes: olha só até aqui (o resto é raro de ter algo)

# o que procurar dentro dos objetos do PDF: chave -> (expressão, descrição)
_RISCOS = {
    "javascript": (re.compile(r"/(?:JavaScript|JS)\b"), tr("programas embutidos (JavaScript)")),
    "programa": (re.compile(r"/S\s*/Launch\b"), tr("comandos para abrir outros programas ou arquivos")),
    "envio": (re.compile(r"/S\s*/(?:SubmitForm|ImportData)\b"), tr("formulário que manda ou busca dados fora")),
    "multimidia": (re.compile(r"/(?:RichMedia|Movie|Sound|3D)\b"), tr("conteúdo multimídia (vídeo, som, 3D)")),
    "xfa": (re.compile(r"/XFA\b"), tr("formulário dinâmico (XFA)")),
    "outro_pdf": (re.compile(r"/S\s*/(?:GoToR|GoToE)\b"), tr("links que abrem outros PDFs")),
}


_ACAO_AUTOMATICA = tr("ações que rodam sozinhas ao abrir o arquivo ou uma página")


def _tem_acao_automatica(doc: pymupdf.Document) -> bool:
    """Ação que roda ao abrir o arquivo (que não seja só "abrir na página tal") ou ao abrir uma página."""
    catalogo = doc.pdf_catalog()
    tipo, valor = doc.xref_get_key(catalogo, "OpenAction")
    acao = None
    if tipo == "xref":
        alvo = int(valor.split()[0])
        tipo_s, nome = doc.xref_get_key(alvo, "S")
        acao = nome.lstrip("/") if tipo_s == "name" else None
    elif tipo == "dict":
        achado = re.search(r"/S\s*/(\w+)", valor)
        acao = achado.group(1) if achado else None
    if acao and acao != "GoTo":
        return True
    if doc.xref_get_key(catalogo, "AA")[0] != "null":
        return True
    return any(doc.xref_get_key(doc.page_xref(i), "AA")[0] != "null" for i in range(min(doc.page_count, 5000)))


@dataclass
class Analise:
    achados: dict[str, str] = field(default_factory=dict)  # chave -> descrição
    anexos: int = 0
    links_externos: int = 0
    completa: bool = True  # False se o arquivo era grande demais para olhar tudo

    @property
    def tem_risco(self) -> bool:
        return bool(self.achados) or self.anexos > 0

    def descricoes(self) -> list[str]:
        itens = list(self.achados.values())
        if self.anexos:
            itens.append(tr("{n} arquivo(s) anexado(s)").format(n=self.anexos))
        return itens


def analisar(doc: pymupdf.Document, cancelado: Optional[Callable[[], bool]] = None) -> Analise:
    """Procura o que o arquivo leva de arriscado. Não muda nada no documento."""
    analise = Analise()
    try:
        analise.anexos = doc.embfile_count()
    except Exception:  # noqa: BLE001
        analise.anexos = 0
    try:
        if _tem_acao_automatica(doc):
            analise.achados["abrir_sozinho"] = _ACAO_AUTOMATICA
    except Exception:  # noqa: BLE001 - catálogo estranho: segue com o resto da análise
        log.exception("Falha ao conferir as ações automáticas")
    total = doc.xref_length()
    if total > MAX_OBJETOS_ANALISADOS:
        analise.completa = False
        total = MAX_OBJETOS_ANALISADOS
    for xref in range(1, total):
        if cancelado and xref % 2000 == 0 and cancelado():
            break
        try:
            texto = doc.xref_object(xref, compressed=True)
        except Exception:  # noqa: BLE001 - objeto estragado: segue para o próximo
            continue
        if "/" not in texto:
            continue
        for chave, (expressao, descricao) in _RISCOS.items():
            if chave not in analise.achados and expressao.search(texto):
                analise.achados[chave] = descricao
        if "/FileAttachment" in texto and analise.anexos == 0:
            analise.anexos = 1  # anexo preso numa anotação (não aparece na lista do arquivo)
    return analise


# ------------------------------------------------------------- cópia limpa


@dataclass
class OpcoesLimpeza:
    informacoes: bool = True  # autor, título, programa, datas (e os metadados XMP)
    programas: bool = True  # JavaScript e ações automáticas
    anexos: bool = True
    miniaturas: bool = True
    links_externos: bool = True  # links para sites e outros arquivos (os internos ficam)
    anotacoes: bool = False  # todas: destaques, notas, caixas de texto, tarjas não aplicadas
    texto_invisivel: bool = False  # atenção: tira também o texto do OCR que deixa o PDF pesquisável


def _tirar_links_externos(doc: pymupdf.Document) -> int:
    tirados = 0
    externos = (pymupdf.LINK_URI, pymupdf.LINK_LAUNCH, pymupdf.LINK_GOTOR)
    for pagina in doc:
        for link in pagina.get_links():
            if link.get("kind") in externos:
                pagina.delete_link(link)
                tirados += 1
    return tirados


def _tirar_anotacoes(doc: pymupdf.Document) -> int:
    tiradas = 0
    for pagina in doc:
        for anotacao in list(pagina.annots()):
            if anotacao.type[1] in ("Link", "Widget"):
                continue
            pagina.delete_annot(anotacao)
            tiradas += 1
    return tiradas


def _tirar_acoes_automaticas(doc: pymupdf.Document) -> None:
    """Ações que rodam sozinhas: ao abrir o arquivo e as "ações adicionais" (/AA)."""
    catalogo = doc.pdf_catalog()
    for chave in ("OpenAction", "AA"):
        if doc.xref_get_key(catalogo, chave)[0] != "null":
            doc.xref_set_key(catalogo, chave, "null")
    for indice in range(doc.page_count):
        xref = doc.page_xref(indice)
        if doc.xref_get_key(xref, "AA")[0] != "null":
            doc.xref_set_key(xref, "AA", "null")


def limpar(doc: pymupdf.Document, opcoes: OpcoesLimpeza) -> list[str]:
    """Limpa o documento dado (use uma cópia!). Devolve o que foi feito, em frases curtas."""
    feito: list[str] = []
    antes = analisar(doc)
    if opcoes.anotacoes:
        quantas = _tirar_anotacoes(doc)
        if quantas:
            feito.append(tr("{n} anotação(ões) apagada(s)").format(n=quantas))
    if opcoes.links_externos:
        quantos = _tirar_links_externos(doc)
        if quantos:
            feito.append(tr("{quantos} link(s) para fora do documento apagado(s)").format(quantos=quantos))
    if opcoes.programas:
        _tirar_acoes_automaticas(doc)
        riscos = [antes.achados[c] for c in ("javascript", "abrir_sozinho", "programa", "envio")
                  if c in antes.achados]
        if riscos:
            feito.append("tirado(s): " + "; ".join(riscos))
    if opcoes.informacoes:
        nomes = {"title": tr("título"), "author": "autor", "subject": "assunto", "keywords": "palavras-chave",
                 "creator": tr("programa que criou"), "producer": tr("programa que gerou o PDF"),
                 "creationDate": tr("data de criação"), "modDate": tr("data de modificação")}
        informacoes = [nomes.get(k, k) for k, v in (doc.metadata or {}).items()
                       if v and k not in ("format", "encryption", "trapped")]
        if informacoes:
            feito.append(tr("informações do arquivo apagadas (") + ", ".join(informacoes) + ")")
    if opcoes.anexos and antes.anexos:
        feito.append(tr("{n} arquivo(s) anexado(s) apagado(s)").format(n=antes.anexos))
    doc.scrub(
        attached_files=opcoes.anexos,
        clean_pages=True,
        embedded_files=opcoes.anexos,
        hidden_text=opcoes.texto_invisivel,
        javascript=opcoes.programas,
        metadata=opcoes.informacoes,
        redactions=False,  # tarjas pendentes: só com o comando próprio (e se a pessoa pedir)
        remove_links=False,  # os links internos (sumário, índice) ficam; os de fora saíram acima
        reset_fields=False,  # o que foi preenchido em formulários fica
        reset_responses=False,
        thumbnails=opcoes.miniaturas,
        xml_metadata=opcoes.informacoes,
    )
    if opcoes.texto_invisivel:
        feito.append(tr("texto invisível apagado"))
    if opcoes.miniaturas:
        feito.append(tr("miniaturas guardadas no arquivo apagadas (se havia)"))
    feito.append(tr("versões antigas guardadas dentro do arquivo descartadas (o arquivo é regravado do zero)"))
    return feito


# --------------------------------------------------------------------- tarjas

# Padrões prontos para "tarjar tudo que for igual"
PADROES = {
    "CPF": r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b",
    "CNPJ": r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b",
    "E-mail": r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b",
    "Telefone": r"(?<!\d)(?:\(?\d{2}\)?\s?)?9?\d{4}[-\s]?\d{4}(?!\d)",
    "CEP": r"\b\d{5}-?\d{3}\b",
}


def tarjas_pendentes(doc: pymupdf.Document) -> int:
    """Quantas tarjas foram marcadas e ainda não aplicadas (o texto debaixo delas continua no arquivo)."""
    quantas = 0
    for indice in range(doc.page_count):
        if doc.xref_get_key(doc.page_xref(indice), "Annots")[0] == "null":
            continue
        quantas += sum(1 for a in doc[indice].annots(types=[pymupdf.PDF_ANNOT_REDACT]))
    return quantas


def marcar_tarja(pagina: pymupdf.Page, retangulos) -> int:
    for retangulo in retangulos:
        anotacao = pagina.add_redact_annot(pymupdf.Rect(retangulo), fill=(0, 0, 0), cross_out=True)
        anotacao.set_colors(stroke=(0.85, 0.0, 0.0))
        anotacao.update()
    return len(retangulos)


def aplicar_tarjas(doc: pymupdf.Document) -> int:
    """Aplica todas as tarjas: o texto, o pedaço das imagens e os desenhos debaixo delas somem.

    Marcações de texto (destaques etc.) que encostam numa tarja também saem.
    """
    aplicadas = 0
    for indice in range(doc.page_count):
        if doc.xref_get_key(doc.page_xref(indice), "Annots")[0] == "null":
            continue
        pagina = doc[indice]
        areas = [pymupdf.Rect(a.rect) for a in pagina.annots(types=[pymupdf.PDF_ANNOT_REDACT])]
        if not areas:
            continue
        for anotacao in list(pagina.annots()):
            tipo = anotacao.type[1]
            if tipo in ("Highlight", "Underline", "StrikeOut", "Squiggly") and any(
                pymupdf.Rect(anotacao.rect).intersects(area) for area in areas
            ):
                pagina.delete_annot(anotacao)
        pagina.apply_redactions(
            images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
            graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
            text=pymupdf.PDF_REDACT_TEXT_REMOVE,
        )
        aplicadas += len(areas)
    return aplicadas


def procurar(doc: pymupdf.Document, padrao: str, expressao: bool = False) -> list[tuple[int, list[pymupdf.Rect]]]:
    """Onde aparece o texto (ou a expressão): uma lista de (página, retângulos de uma ocorrência)."""
    achados: list[tuple[int, list[pymupdf.Rect]]] = []
    if not padrao.strip():
        return achados
    if not expressao:
        for indice in range(doc.page_count):
            for quad in doc[indice].search_for(padrao.strip(), quads=True):
                achados.append((indice, [quad.rect]))
        return achados
    regra = re.compile(padrao)
    for indice in range(doc.page_count):
        palavras = doc[indice].get_text("words", sort=True)
        if not palavras:
            continue
        # o texto da página com a posição de cada palavra, para achar de volta as caixas
        partes, inicios = [], []
        posicao = 0
        for palavra in palavras:
            inicios.append(posicao)
            partes.append(palavra[4])
            posicao += len(palavra[4]) + 1
        texto = " ".join(partes)
        for achado in regra.finditer(texto):
            caixas = [pymupdf.Rect(p[:4]) for p, inicio in zip(palavras, inicios)
                      if inicio < achado.end() and inicio + len(p[4]) > achado.start()]
            if caixas:
                achados.append((indice, _juntar_por_linha(caixas)))
    return achados


def _juntar_por_linha(caixas: list[pymupdf.Rect]) -> list[pymupdf.Rect]:
    """Palavras da mesma linha viram um retângulo só."""
    linhas: list[pymupdf.Rect] = []
    for caixa in caixas:
        for k, linha in enumerate(linhas):
            if abs(linha.y0 - caixa.y0) < 3 and abs(linha.y1 - caixa.y1) < 3:
                linhas[k] = linha | caixa
                break
        else:
            linhas.append(pymupdf.Rect(caixa))
    return linhas
