"""Formulários de PDF (campos para preencher): ler os campos, preencher, limpar e fixar.

O que o Loose PDF faz:
- campos de texto (de uma linha, de várias linhas e de senha), caixas de marcar,
  botões de opção (escolher um entre vários), listas e caixas de escolha;
- limpar o formulário (os campos bloqueados ficam como estão);
- fixar as respostas: os campos viram parte da página e ninguém mais muda.

O que ele não faz, de propósito:
- não roda os programas (JavaScript) do formulário: contas automáticas, formatação
  de datas e validações não acontecem. Também não segue botões que mandam os dados
  para algum endereço. O MuPDF já vem com os programas desligados; o código confere
  isso a cada preenchimento.
- formulário dinâmico (XFA) puro não tem campos comuns para preencher. Num
  formulário misto (XFA + campos comuns), a parte XFA é tirada no primeiro
  preenchimento: senão outros programas mostrariam as respostas antigas guardadas nela.

Coordenadas: como as anotações, os retângulos dos campos vêm como se a página não
estivesse girada.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import pymupdf
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

TEXTO = "texto"
MARCAR = "marcar"  # caixa de marcar
OPCAO = "opcao"  # botão de opção (um do grupo)
ESCOLHA = "escolha"  # caixa de escolha (lista que abre)
LISTA = "lista"  # lista sempre aberta
ASSINATURA = "assinatura"
BOTAO = "botao"  # botão de ação: nunca é executado

_TIPOS = {
    pymupdf.PDF_WIDGET_TYPE_TEXT: TEXTO,
    pymupdf.PDF_WIDGET_TYPE_CHECKBOX: MARCAR,
    pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON: OPCAO,
    pymupdf.PDF_WIDGET_TYPE_COMBOBOX: ESCOLHA,
    pymupdf.PDF_WIDGET_TYPE_LISTBOX: LISTA,
    pymupdf.PDF_WIDGET_TYPE_SIGNATURE: ASSINATURA,
    pymupdf.PDF_WIDGET_TYPE_BUTTON: BOTAO,
}
PREENCHIVEIS = (TEXTO, MARCAR, OPCAO, ESCOLHA, LISTA)
MAX_LETRAS_TEXTO = 20_000  # texto colado gigante não trava o programa


class ErroFormulario(Exception):
    """Erro com mensagem pronta para mostrar ao usuário."""


@dataclass
class Campo:
    xref: int  # identifica o campo na página (o "widget")
    nome: str  # nome interno do campo
    rotulo: str  # o que mostrar para a pessoa: a dica do campo ou, sem ela, o nome
    tipo: str
    rect: pymupdf.Rect  # sem rotação
    valor: object  # texto (str) ou marcado (bool, para caixas de marcar e botões de opção)
    opcoes: list[tuple[str, str]] = field(default_factory=list)  # (valor gravado, texto mostrado)
    bloqueado: bool = False
    multilinha: bool = False
    senha: bool = False
    max_letras: int = 0  # 0 = sem limite
    digitavel: bool = False  # caixa de escolha que aceita um valor fora da lista

    @property
    def preenchivel(self) -> bool:
        return self.tipo in PREENCHIVEIS and not self.bloqueado

    def texto_da_opcao(self, valor: str) -> str:
        for gravado, mostrado in self.opcoes:
            if gravado == valor:
                return mostrado
        return valor


def _opcoes(widget) -> list[tuple[str, str]]:
    lista: list[tuple[str, str]] = []
    for item in widget.choice_values or []:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            lista.append((str(item[0]), str(item[1])))
        elif isinstance(item, (list, tuple)) and item:
            lista.append((str(item[0]), str(item[0])))
        else:
            lista.append((str(item), str(item)))
    return lista


def _marcado(widget) -> bool:
    valor = widget.field_value
    if isinstance(valor, bool):
        return valor
    return valor not in (None, "", "Off", "off", False)


def _campo(widget) -> Campo | None:
    tipo = _TIPOS.get(widget.field_type)
    if tipo is None:
        return None
    flags = int(widget.field_flags or 0)
    nome = str(widget.field_name or "")
    rotulo = " ".join(str(widget.field_label or "").split()) or nome
    if tipo in (MARCAR, OPCAO):
        valor: object = _marcado(widget)
    elif tipo == LISTA and isinstance(widget.field_value, (list, tuple)):
        valor = str(widget.field_value[0]) if widget.field_value else ""
    else:
        valor = "" if widget.field_value in (None, False) else str(widget.field_value)
    return Campo(
        xref=widget.xref,
        nome=nome,
        rotulo=rotulo,
        tipo=tipo,
        rect=pymupdf.Rect(widget.rect),
        valor=valor,
        opcoes=_opcoes(widget) if tipo in (ESCOLHA, LISTA) else [],
        bloqueado=bool(flags & pymupdf.PDF_FIELD_IS_READ_ONLY),
        multilinha=tipo == TEXTO and bool(flags & pymupdf.PDF_TX_FIELD_IS_MULTILINE),
        senha=tipo == TEXTO and bool(flags & pymupdf.PDF_TX_FIELD_IS_PASSWORD),
        max_letras=int(widget.text_maxlen or 0) if tipo == TEXTO else 0,
        digitavel=tipo == ESCOLHA and bool(flags & pymupdf.PDF_CH_FIELD_IS_EDIT),
    )


def campos(pagina: pymupdf.Page) -> list[Campo]:
    """Os campos da página, na ordem do arquivo (em geral, a ordem em que se preenche)."""
    lista: list[Campo] = []
    try:
        widgets = list(pagina.widgets())
    except Exception:  # noqa: BLE001 - formulário estragado não impede de ler a página
        log.exception("Campos ilegíveis na página %s", pagina.number)
        return lista
    for widget in widgets:
        try:
            campo = _campo(widget)
        except Exception:  # noqa: BLE001 - um campo estragado não esconde os outros
            log.exception("Campo ilegível na página %s", pagina.number)
            continue
        if campo is not None:
            lista.append(campo)
    return lista


def tem_campos(doc: pymupdf.Document) -> bool:
    try:
        return bool(doc.is_form_pdf)
    except Exception:  # noqa: BLE001
        return False


def tem_xfa(doc: pymupdf.Document) -> bool:
    """O formulário traz a parte dinâmica (XFA)?"""
    try:
        return doc.xref_get_key(doc.pdf_catalog(), "AcroForm/XFA")[0] != "null"
    except Exception:  # noqa: BLE001
        return False


def _tirar_xfa(doc: pymupdf.Document) -> bool:
    if not tem_xfa(doc):
        return False
    doc.xref_set_key(doc.pdf_catalog(), "AcroForm/XFA", "null")
    return True


def garantir_sem_programas(doc: pymupdf.Document) -> None:
    """Confere que os programas (JavaScript) do PDF estão desligados no MuPDF."""
    from pymupdf import mupdf

    documento = pymupdf._as_pdf_document(doc)
    if mupdf.pdf_js_supported(documento):
        mupdf.pdf_disable_js(documento)


def _widget(pagina: pymupdf.Page, xref: int):
    for widget in pagina.widgets():
        if widget.xref == xref:
            return widget
    raise ErroFormulario(tr("Campo não encontrado."))


def _corrigir_valor_do_grupo(doc: pymupdf.Document, xref: int) -> None:
    """O PyMuPDF grava o valor do grupo de botões como texto (Sim); o certo é nome (/Sim).
    Outros programas leem melhor o nome."""
    tipo, estado = doc.xref_get_key(xref, "AS")
    if tipo != "name":
        return
    alvo = xref
    tipo_pai, pai = doc.xref_get_key(xref, "Parent")
    if tipo_pai == "xref":
        alvo = int(pai.split()[0])
    if doc.xref_get_key(alvo, "V")[0] == "string":
        doc.xref_set_key(alvo, "V", estado)


def _valor_so_no_campo(doc: pymupdf.Document, xref: int) -> None:
    """Alguns PDFs (feitos no Word e preenchidos em outro programa) guardam o valor duas vezes: no campo
    (o "pai", que tem o nome) e também na caixa da página (o "filho"). O certo é só no pai, e o MuPDF
    grava lá; mas na hora de ler, o valor do filho vale primeiro, e a mudança parece não pegar (ex.: a
    data volta ao valor antigo). Tira o valor repetido do filho, para valer o do pai."""
    tipo_pai, _pai = doc.xref_get_key(xref, "Parent")
    if tipo_pai != "xref" or doc.xref_get_key(xref, "T")[0] != "null":
        return  # sem pai, ou a caixa é o próprio campo
    if doc.xref_get_key(xref, "V")[0] != "null":
        doc.xref_set_key(xref, "V", "null")


def preencher(pagina: pymupdf.Page, xref: int, valor: object) -> bool:
    """Põe o valor no campo. Devolve False se nada mudou.

    valor: texto (str) para campos de texto, listas e caixas de escolha; marcado (bool)
    para caixas de marcar e botões de opção.
    """
    doc = pagina.parent
    garantir_sem_programas(doc)
    widget = _widget(pagina, xref)
    campo = _campo(widget)
    if campo is None or campo.tipo not in PREENCHIVEIS:
        raise ErroFormulario(tr("Este campo não é para preencher."))
    if campo.bloqueado:
        raise ErroFormulario(tr("O campo “{rotulo}” é bloqueado: o próprio PDF não deixa mudar.").format(rotulo=campo.rotulo))

    if campo.tipo in (MARCAR, OPCAO):
        marcado = bool(valor)
        if marcado == campo.valor:
            return False
        if campo.tipo == OPCAO and not marcado:
            return False  # um botão de opção só se desmarca escolhendo outro do grupo
        _valor_so_no_campo(doc, xref)
        widget = _widget(pagina, xref)
        widget.field_value = widget.on_state() if marcado else "Off"
    else:
        texto = "" if valor is None else str(valor)
        if campo.tipo == TEXTO:
            texto = texto.replace("\r\n", "\n").replace("\r", "\n")
            if not campo.multilinha:
                texto = " ".join(texto.split("\n"))
            limite = campo.max_letras or MAX_LETRAS_TEXTO
            texto = texto[:limite]
        elif texto and campo.opcoes and not campo.digitavel and texto not in {o[0] for o in campo.opcoes}:
            raise ErroFormulario(tr("“{texto}” não é uma das opções do campo “{rotulo}”.").format(texto=texto, rotulo=campo.rotulo))
        if texto == campo.valor:
            return False
        if texto == "" and campo.tipo in (ESCOLHA, LISTA):
            _limpar_campos(doc, [xref])  # o PyMuPDF não aceita escolha vazia: volta ao começo
            _tirar_xfa(doc)
            return True
        _valor_so_no_campo(doc, xref)
        widget = _widget(pagina, xref)
        widget.field_value = texto
    widget.update()
    if campo.tipo in (MARCAR, OPCAO):
        _corrigir_valor_do_grupo(doc, xref)
    _tirar_xfa(doc)
    return True


def _referencias(doc: pymupdf.Document, xrefs) -> list[int]:
    """Os objetos do campo: o widget e, se houver, o campo pai (grupos de botões)."""
    lista: list[int] = []
    for xref in xrefs:
        lista.append(xref)
        tipo, pai = doc.xref_get_key(xref, "Parent")
        if tipo == "xref":
            lista.append(int(pai.split()[0]))
    return lista


def _limpar_campos(doc: pymupdf.Document, xrefs) -> None:
    """Volta os campos dados ao valor inicial do PDF (sem valor inicial, ficam vazios).
    Obs.: o modo "todos menos estes" do MuPDF não funciona; por isso a lista é sempre dos que mudam."""
    from pymupdf import mupdf

    for xref in xrefs:
        _valor_so_no_campo(doc, xref)
    documento = pymupdf._as_pdf_document(doc)
    lista = mupdf.pdf_new_array(documento, 8)
    for xref in _referencias(doc, xrefs):
        mupdf.pdf_array_push(lista, mupdf.pdf_new_indirect(documento, xref, 0))
    mupdf.pdf_reset_form(documento, lista, 0)


def todos_os_campos(doc: pymupdf.Document) -> list[tuple[int, Campo]]:
    """(página, campo) do documento inteiro, na ordem das páginas."""
    lista: list[tuple[int, Campo]] = []
    for indice in range(doc.page_count):
        pagina = doc[indice]
        lista.extend((indice, campo) for campo in campos(pagina))
    return lista


def limpar(doc: pymupdf.Document) -> int:
    """Esvazia os campos (ou volta ao valor inicial que o PDF define). Os bloqueados ficam.
    Devolve quantos campos tinham algo e foram limpos."""
    garantir_sem_programas(doc)
    todos = todos_os_campos(doc)
    preenchidos = sum(1 for _, c in todos if c.preenchivel and c.valor not in ("", False))
    if not any(c.preenchivel for _, c in todos):
        raise ErroFormulario(tr("Este PDF não tem campos para limpar."))
    _limpar_campos(doc, [c.xref for _, c in todos if c.preenchivel])
    _tirar_xfa(doc)
    return preenchidos


def fixar(doc: pymupdf.Document) -> int:
    """Transforma os campos em parte da página: as respostas ficam como estão e ninguém mais muda.
    As outras anotações (notas, destaques) continuam editáveis. Devolve quantos campos foram fixados."""
    garantir_sem_programas(doc)
    total = len(todos_os_campos(doc))
    if not total:
        raise ErroFormulario(tr("Este PDF não tem campos para fixar."))
    _tirar_xfa(doc)
    doc.bake(annots=False, widgets=True)
    return total
