"""Teste de fumaça do preenchimento de formulários na janela (sem tela: QT_QPA_PLATFORM=offscreen).

Uso: python testes/fumaca_formulario.py <pasta_de_saida>

Confere: aviso ao abrir, clicar num campo de texto e digitar, Tab para o próximo,
várias linhas com Ctrl+Enter, Esc desiste, caixa de marcar, grupo de opções, caixa
de escolha e lista (menu), campo bloqueado, salvar com o campo ainda em edição,
página girada, desfazer, limpar e fixar. Grava capturas da janela em PNG.
"""
from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

saida = Path(sys.argv[1] if len(sys.argv) > 1 else "fumaca_formulario")
saida.mkdir(parents=True, exist_ok=True)
os.environ["LOCALAPPDATA"] = str(saida / "appdata")
os.environ["XDG_CACHE_HOME"] = str(saida / "appdata")

import pymupdf  # noqa: E402
from PySide6.QtCore import QPoint, QSettings, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox, QPlainTextEdit  # noqa: E402

from docs_exemplo import criar_formulario  # noqa: E402
from leitor import registro  # noqa: E402


def processar(app, vezes=10):
    for _ in range(vezes):
        app.processEvents()


def principal() -> None:
    registro.configurar()
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(saida / "config"))
    app = QApplication.instance() or QApplication([])

    from leitor.janela import Janela

    arquivo = criar_formulario(saida / "formulario.pdf")
    janela = Janela()
    janela.resize(1300, 900)
    janela.show()
    processar(app)
    janela.abrir(arquivo)
    processar(app)
    v = janela.visualizador
    doc = janela.documento

    def campo(nome, pagina=0, numero=0):
        return [c for c in v.campos(pagina) if c.nome == nome][numero]

    def clicar(nome, pagina=0, numero=0):
        c = campo(nome, pagina, numero)
        v.garantir_visivel(pagina, c.rect)
        processar(app)
        centro = v.para_tela(pagina, c.rect).center().toPoint()
        QTest.mouseClick(v.widget_pagina(pagina), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centro)
        processar(app)

    def editor():
        return v._editor.caixa if v._editor is not None else None

    # 1) aviso e menu habilitado
    assert "formulário" in janela.statusBar().currentMessage(), janela.statusBar().currentMessage()
    assert janela.a_limpar_formulario.isEnabled() and janela.a_fixar_formulario.isEnabled()
    print("aviso:", janela.statusBar().currentMessage())

    # 2) texto: clicar, digitar, Tab vai para o próximo (Observações, várias linhas)
    clicar("nome")
    assert isinstance(editor(), QLineEdit), "o clique não abriu a caixa de digitação"
    QTest.keyClicks(editor(), "Jo")
    editor().insert("ão da Conceição")  # o QTest só digita letras sem acento
    janela.grab().save(str(saida / "1_digitando.png"))
    QTest.keyClick(editor(), Qt.Key.Key_Tab)
    processar(app)
    assert campo("nome").valor == "João da Conceição", campo("nome").valor
    assert isinstance(editor(), QPlainTextEdit), "o Tab não abriu o campo seguinte"
    QTest.keyClicks(editor(), "primeira linha")
    QTest.keyClick(editor(), Qt.Key.Key_Return)  # Enter num campo de várias linhas: pula linha
    QTest.keyClicks(editor(), "segunda linha")
    QTest.keyClick(editor(), Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    processar(app)
    assert editor() is None
    assert campo("obs").valor == "primeira linha\nsegunda linha", repr(campo("obs").valor)
    print("texto e várias linhas: ok; desfazer diz:", doc.descricao_desfazer)

    # 3) Esc desiste
    clicar("cpf")
    QTest.keyClicks(editor(), "999")
    QTest.keyClick(editor(), Qt.Key.Key_Escape)
    processar(app)
    assert editor() is None and campo("cpf").valor == ""
    assert doc.pagina(0) is not None and janela.documento.aberto  # o Esc não fechou nada da janela

    # 4) caixa de marcar e grupo de opções
    clicar("aceito")
    assert campo("aceito").valor is True
    clicar("aceito")
    assert campo("aceito").valor is False
    clicar("aceito")
    clicar("concorda", numero=1)
    assert [c.valor for c in v.campos(0) if c.nome == "concorda"] == [False, True]
    clicar("concorda", numero=0)
    assert [c.valor for c in v.campos(0) if c.nome == "concorda"] == [True, False]
    print("marcar e opções: ok")

    # 5) caixa de escolha e lista: o menu de opções (escolhe sem abrir o menu de verdade)
    from leitor import visualizador as mod_visualizador

    exec_original = mod_visualizador.executar_menu
    escolha = {"texto": "SP"}
    mod_visualizador.executar_menu = lambda menu, ponto: next(x for x in menu.actions() if x.text() == escolha["texto"])
    try:
        clicar("estado")
        escolha["texto"] = "Vermelho"
        clicar("cor")
    finally:
        mod_visualizador.executar_menu = exec_original
    assert campo("estado").valor == "SP" and campo("cor").valor == "Vermelho"
    print("escolha e lista: ok")

    # 6) campo bloqueado e assinatura: só avisam
    passos = len(doc._desfazer)
    clicar("protocolo")
    assert editor() is None and campo("protocolo").valor == "2026-0042"
    clicar("assinatura")
    assert len(doc._desfazer) == passos

    # 7) página girada: o campo abre no lugar certo
    clicar("cidade", pagina=1)
    assert editor() is not None
    caixa = editor().geometry()
    esperado = v.para_tela(1, campo("cidade", pagina=1).rect).toRect()
    assert abs(caixa.y() - esperado.y()) <= 2, (caixa, esperado)
    assert caixa.width() > caixa.height() * 3, caixa  # deitada, para ler o que se digita
    assert caixa.right() <= v.widget_pagina(1).width(), caixa  # não sai da página
    QTest.keyClicks(editor(), "Curitiba")
    janela.grab().save(str(saida / "2_girada.png"))

    # 8) salvar com o campo ainda aberto: o que foi digitado entra no arquivo
    janela.a_salvar.trigger()
    processar(app)
    assert not doc.modificado
    salvo = pymupdf.open(arquivo)
    valores = {w.field_name: w.field_value for p in salvo for w in p.widgets()}
    assert valores["cidade"] == "Curitiba" and valores["nome"] == "João da Conceição", valores
    print("salvar com o campo aberto: ok")

    # 9) desfazer volta o campo
    v.ir_para_pagina(0)
    processar(app)
    clicar("cpf")
    QTest.keyClicks(editor(), "123.456.789-09")
    QTest.keyClick(editor(), Qt.Key.Key_Return)
    processar(app)
    assert campo("cpf").valor == "123.456.789-09"
    janela.a_desfazer.trigger()
    processar(app)
    assert campo("cpf").valor == ""

    # 10) próximo campo vazio
    janela.a_proximo_campo.trigger()
    processar(app)
    assert editor() is not None and v._editor.campo.nome == "cpf", v._editor and v._editor.campo.nome
    QTest.keyClick(editor(), Qt.Key.Key_Escape)
    processar(app)
    janela.grab().save(str(saida / "3_preenchido.png"))

    # 11) limpar e fixar (as perguntas respondem "Sim")
    pergunta_original = QMessageBox.question
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    try:
        janela.a_limpar_formulario.trigger()
        processar(app)
        assert campo("nome").valor == "" and campo("protocolo").valor == "2026-0042"
        janela.a_desfazer.trigger()
        processar(app)
        assert campo("nome").valor == "João da Conceição"
        janela.a_fixar_formulario.trigger()
        processar(app)
    finally:
        QMessageBox.question = pergunta_original
    assert v.campos(0) == [] and not janela.a_fixar_formulario.isEnabled()
    assert "João da Conceição" in doc.pagina(0).get_text()
    janela.grab().save(str(saida / "4_fixado.png"))
    print("limpar e fixar: ok")

    # 12) o modo de destacar não abre os campos (só a ferramenta Selecionar)
    janela.a_desfazer.trigger()
    processar(app)
    janela.a_destacar.trigger()
    processar(app)
    clicar("cpf")
    assert editor() is None
    janela.a_selecionar.trigger()

    janela.documento._id_salvo = janela.documento._id  # fecha sem perguntar
    janela.close()
    print("FUMAÇA DO FORMULÁRIO: TUDO CERTO")


if __name__ == "__main__":
    try:
        principal()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
