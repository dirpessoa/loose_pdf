"""Formulários: ler os campos, preencher cada tipo, desfazer, limpar, fixar e salvar."""
import sys
from pathlib import Path

import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from docs_exemplo import criar_formulario  # noqa: E402
from leitor import formulario  # noqa: E402
from leitor.documento import Documento, ErroDocumento  # noqa: E402


@pytest.fixture
def doc(tmp_path):
    d = Documento()
    d.abrir(criar_formulario(tmp_path / "form.pdf"))
    return d


def _campo(d, nome, pagina=0, numero=0):
    return [c for c in d.campos(pagina) if c.nome == nome][numero]


def test_le_todos_os_tipos(doc):
    assert doc.tem_formulario
    tipos = {c.nome: c.tipo for c in doc.campos(0)}
    assert tipos == {
        "nome": "texto", "obs": "texto", "cpf": "texto", "aceito": "marcar", "estado": "escolha",
        "cor": "lista", "protocolo": "texto", "assinatura": "assinatura", "concorda": "opcao",
    }
    assert _campo(doc, "nome").rotulo == "Nome completo"
    assert _campo(doc, "obs").multilinha
    assert _campo(doc, "cpf").max_letras == 14
    assert _campo(doc, "protocolo").bloqueado and not _campo(doc, "protocolo").preenchivel
    assert not _campo(doc, "assinatura").preenchivel
    assert [o[0] for o in _campo(doc, "estado").opcoes] == ["PR", "SP", "RJ"]


def test_preenche_texto_com_acentos_e_desfaz(doc):
    c = _campo(doc, "nome")
    assert doc.preencher_campo(0, c.xref, "João da Conceição — ação")
    assert _campo(doc, "nome").valor == "João da Conceição — ação"
    assert "João da Conceição" in doc.pagina(0).get_text()  # o texto aparece na página
    assert doc.descricao_desfazer == "Preencher “Nome completo”"
    assert doc.preencher_campo(0, c.xref, "João da Conceição — ação") is False  # nada mudou
    doc.desfazer()
    assert _campo(doc, "nome").valor == ""


def test_texto_de_uma_linha_e_limite_de_letras(doc):
    doc.preencher_campo(0, _campo(doc, "nome").xref, "linha 1\nlinha 2")
    assert _campo(doc, "nome").valor == "linha 1 linha 2"
    doc.preencher_campo(0, _campo(doc, "obs").xref, "linha 1\r\nlinha 2")
    assert _campo(doc, "obs").valor == "linha 1\nlinha 2"
    doc.preencher_campo(0, _campo(doc, "cpf").xref, "123.456.789-0999999")
    assert _campo(doc, "cpf").valor == "123.456.789-09"


def test_caixa_de_marcar(doc):
    c = _campo(doc, "aceito")
    assert doc.preencher_campo(0, c.xref, True)
    assert _campo(doc, "aceito").valor is True
    assert doc.preencher_campo(0, c.xref, False)
    assert _campo(doc, "aceito").valor is False


def test_grupo_de_opcoes_marca_um_so(doc):
    sim, nao = _campo(doc, "concorda", numero=0), _campo(doc, "concorda", numero=1)
    doc.preencher_campo(0, nao.xref, True)
    assert [c.valor for c in doc.campos(0) if c.nome == "concorda"] == [False, True]
    doc.preencher_campo(0, sim.xref, True)
    assert [c.valor for c in doc.campos(0) if c.nome == "concorda"] == [True, False]
    # o valor do grupo é gravado como nome (/Sim), como os outros programas esperam
    pai = int(doc.doc.xref_get_key(sim.xref, "Parent")[1].split()[0])
    assert doc.doc.xref_get_key(pai, "V") == ("name", "/Sim")
    assert doc.preencher_campo(0, sim.xref, False) is False  # só desmarca escolhendo outro


def test_escolha_e_lista(doc):
    doc.preencher_campo(0, _campo(doc, "estado").xref, "SP")
    doc.preencher_campo(0, _campo(doc, "cor").xref, "Verde")
    assert (_campo(doc, "estado").valor, _campo(doc, "cor").valor) == ("SP", "Verde")
    with pytest.raises(ErroDocumento, match="não é uma das opções"):
        doc.preencher_campo(0, _campo(doc, "estado").xref, "XX")
    doc.preencher_campo(0, _campo(doc, "estado").xref, "")
    assert _campo(doc, "estado").valor == ""


def test_campo_bloqueado_e_assinatura_nao_mudam(doc):
    with pytest.raises(ErroDocumento, match="bloqueado"):
        doc.preencher_campo(0, _campo(doc, "protocolo").xref, "outro")
    with pytest.raises(ErroDocumento, match="não é para preencher"):
        doc.preencher_campo(0, _campo(doc, "assinatura").xref, "x")
    assert not doc.pode_desfazer


def test_salvar_e_reabrir_mantem_as_respostas(doc, tmp_path):
    doc.preencher_campo(0, _campo(doc, "nome").xref, "Maria")
    doc.preencher_campo(0, _campo(doc, "aceito").xref, True)
    doc.preencher_campo(0, _campo(doc, "concorda", numero=1).xref, True)
    doc.preencher_campo(1, _campo(doc, "cidade", pagina=1).xref, "Curitiba")
    destino = doc.salvar(tmp_path / "preenchido.pdf")
    outro = Documento()
    outro.abrir(destino)
    valores = {(c.nome, c.valor) for c in outro.campos(0)}
    assert {("nome", "Maria"), ("aceito", True), ("concorda", True), ("concorda", False)} <= valores
    assert _campo(outro, "cidade", pagina=1).valor == "Curitiba"
    # o arquivo salvo também é lido igual por outro leitor (sem o Loose PDF)
    bruto = pymupdf.open(destino)
    assert {w.field_name: w.field_value for w in bruto[0].widgets()}["nome"] == "Maria"


def test_limpar_mantem_os_bloqueados(doc):
    doc.preencher_campo(0, _campo(doc, "nome").xref, "Maria")
    doc.preencher_campo(0, _campo(doc, "aceito").xref, True)
    doc.preencher_campo(0, _campo(doc, "concorda", numero=0).xref, True)
    assert doc.limpar_formulario() == 5  # nome, aceito, concorda, e a escolha e a lista que já vinham
    valores = {c.nome: c.valor for c in doc.campos(0) if c.nome != "concorda"}
    assert valores["nome"] == "" and valores["aceito"] is False
    assert not any(c.valor for c in doc.campos(0) if c.nome == "concorda")
    assert valores["protocolo"] == "2026-0042"
    doc.desfazer()
    assert _campo(doc, "nome").valor == "Maria"


def test_fixar_transforma_em_texto_da_pagina(doc, tmp_path):
    doc.preencher_campo(0, _campo(doc, "nome").xref, "Maria Fixada")
    pagina = doc.pagina(0)
    nota = pagina.add_text_annot((500, 500), "nota continua")
    nota.update()
    del nota, pagina
    assert doc.fixar_formulario() == 11
    assert not doc.tem_formulario and doc.campos(0) == []
    assert "Maria Fixada" in doc.pagina(0).get_text()
    assert [a["tipo"] for a in doc.anotacoes(0)] == ["Text"]  # a nota não foi fixada
    destino = doc.salvar(tmp_path / "fixado.pdf")
    assert not pymupdf.open(destino).is_form_pdf


def test_xfa_sai_no_primeiro_preenchimento(tmp_path):
    d = Documento()
    d.abrir(criar_formulario(tmp_path / "xfa.pdf", xfa=True))
    assert formulario.tem_xfa(d.doc)
    d.preencher_campo(0, _campo(d, "nome").xref, "Ana")
    assert not formulario.tem_xfa(d.doc)
    d.desfazer()
    assert formulario.tem_xfa(d.doc)


def test_programas_do_pdf_ficam_desligados(doc):
    from pymupdf import mupdf

    doc.preencher_campo(0, _campo(doc, "nome").xref, "Ana")
    assert not mupdf.pdf_js_supported(pymupdf._as_pdf_document(doc.doc))


def test_pdf_sem_formulario(tmp_path):
    simples = pymupdf.open()
    simples.new_page().insert_text((50, 50), "sem campos")
    simples.save(tmp_path / "s.pdf")
    d = Documento()
    d.abrir(tmp_path / "s.pdf")
    assert not d.tem_formulario and d.campos(0) == []
    with pytest.raises(ErroDocumento, match="não tem campos"):
        d.limpar_formulario()
    with pytest.raises(ErroDocumento, match="não tem campos"):
        d.fixar_formulario()


def _formulario_valor_repetido(caminho: Path) -> Path:
    """Como o REG do Word preenchido em outro programa: o campo "data1" é um pai (com o nome e o valor
    "/11/2026") e a caixa da página é um filho que também guarda um valor ("25/11/2026")."""
    doc = pymupdf.open()
    pagina = doc.new_page()
    w = pymupdf.Widget()
    w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    w.field_name = "data1"
    w.rect = pymupdf.Rect(50, 50, 200, 70)
    w.field_value = "25/11/2026"
    pagina.add_widget(w)
    filho = [x for x in pagina.widgets()][0].xref
    pai = doc.get_new_xref()
    doc.update_object(pai, f"<< /FT /Tx /T (data1) /V (/11/2026) /MaxLen 10 /Kids [ {filho} 0 R ] >>")
    doc.xref_set_key(filho, "T", "null")
    doc.xref_set_key(filho, "FT", "null")
    doc.xref_set_key(filho, "Parent", f"{pai} 0 R")
    doc.xref_set_key(doc.pdf_catalog(), "AcroForm/Fields", f"[ {pai} 0 R ]")
    doc.save(caminho)
    return caminho


def test_campo_com_valor_repetido_no_filho_aceita_mudanca(tmp_path):
    d = Documento()
    d.abrir(_formulario_valor_repetido(tmp_path / "reg.pdf"))
    campo = _campo(d, "data1")
    assert campo.valor == "25/11/2026"  # o que aparece na página
    assert d.preencher_campo(0, campo.xref, "01/12/2026")
    assert _campo(d, "data1").valor == "01/12/2026"
    pagina = d.doc[0]
    assert "01/12/2026" in pagina.get_text("text", clip=campo.rect + (-2, -2, 2, 2))
    destino = d.salvar(tmp_path / "salvo.pdf")
    reaberto = pymupdf.open(destino)
    assert [w.field_value for w in reaberto[0].widgets()] == ["01/12/2026"]
    # limpar também vale para esse campo (antes o valor do filho voltava a aparecer)
    d.limpar_formulario()
    assert _campo(d, "data1").valor == ""
