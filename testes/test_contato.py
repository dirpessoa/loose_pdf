"""Relatar um problema: nada é enviado; o texto técnico não leva o nome do usuário. E o guia em PDF."""
from __future__ import annotations

import os

import pymupdf
import pytest
from PySide6.QtWidgets import QApplication

from leitor import EMAIL_SUPORTE, RELATOS, __version__, ajuda, contato, idioma


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def em_portugues():
    anterior = idioma.atual()
    idioma.definir("pt")
    yield
    idioma.definir(anterior)


def test_informacoes_tecnicas(tmp_path, em_portugues):
    log = tmp_path / "loose_pdf.log"
    casa = os.path.expanduser("~")
    linhas = [f"linha {i}" for i in range(100)] + [f"ERRO ao abrir {os.path.join(casa, 'Documentos', 'x.pdf')}"]
    log.write_text("\n".join(linhas), encoding="utf-8")
    texto = contato.informacoes_tecnicas(log)
    assert texto.startswith(f"Loose PDF {__version__}\n")
    assert "Instalado pela Microsoft Store: não" in texto
    assert "linha 99" in texto and "linha 50" not in texto  # só as últimas linhas
    assert casa not in texto and os.path.join("~", "Documentos", "x.pdf") in texto


def test_informacoes_sem_registro(tmp_path, em_portugues):
    texto = contato.informacoes_tecnicas(tmp_path / "nao_existe.log")
    assert "Últimas linhas do registro" not in texto


def test_dialogo_mostra_os_enderecos(app):
    dialogo = contato.DialogoContato()
    assert dialogo.campo_email.text() == EMAIL_SUPORTE
    assert dialogo.campo_relatos.text() == RELATOS
    assert dialogo.campo_email.isReadOnly()


def test_guias_citam_o_suporte_e_nao_o_leia_me(em_portugues):
    for html in (ajuda.html_do_guia(), ajuda.html_do_guia_do_compilador()):
        assert EMAIL_SUPORTE in html and "LEIA-ME" not in html


def test_salvar_guia_em_pdf(tmp_path, app, em_portugues):
    destino = tmp_path / "Guia do Compilador.pdf"
    ajuda.salvar_guia_em_pdf(ajuda.html_do_guia_do_compilador(), destino, "Guia do Compilador")
    with pymupdf.open(destino) as pdf:
        texto = "".join(p.get_text() for p in pdf)
        assert pdf.metadata["title"] == "Guia do Compilador"
    assert "Guia do Compilador" in texto and "Verificar alterações" in texto and EMAIL_SUPORTE in texto
