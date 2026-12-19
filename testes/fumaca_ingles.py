"""Teste de fumaça em inglês: abre o programa com o idioma "en", aciona todos os comandos dos menus (as
caixas que se abrem são fechadas sozinhas) e abre o Compilador. No fim, confere:
- nenhum texto pedido ficou sem tradução (idioma.faltando);
- nenhum texto visível (menus, dicas, caixas, botões) parece português.

Uso: python testes/fumaca_ingles.py [pasta de saída]
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["LOOSE_IDIOMA"] = "en"
saida = Path(sys.argv[1] if len(sys.argv) > 1 else "saida_ingles").resolve()
shutil.rmtree(saida, ignore_errors=True)
saida.mkdir(parents=True)
for nome in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME"):
    os.environ[nome] = str(saida / nome.lower())
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractButton, QApplication, QDialog, QLabel, QMessageBox, QWidget,
)

from leitor import idioma  # noqa: E402

idioma.iniciar()
assert idioma.atual() == "en"

PORTUGUES = re.compile(
    r"[ãõçÃÕÇ]|\b(?:não|página|arquivo|abrir|salvar|fechar|escolha|documento|marcador|anotaç|tarja|senha|"
    r"pasta|nenhum|aguarde|lendo|conferir|limpar|cópia|imprimir|buscar|busca|sumário|em|de|do|da|para|com|desfazer|"
    r"refazer|converter|inteligente|retirar|parte)\b", re.I)
erros: list[str] = []
vistos: list[tuple[str, str]] = []  # (onde, texto)


def gancho(tipo, valor, rastro):
    erros.append("".join(traceback.format_exception(tipo, valor, rastro)))


sys.excepthook = gancho


def textos_de(widget: QWidget) -> list[str]:
    saida_textos = [widget.windowTitle()]
    for rotulo in widget.findChildren(QLabel):
        saida_textos.append(rotulo.text())
    for botao in widget.findChildren(QAbstractButton):
        saida_textos += [botao.text(), botao.toolTip()]
    if isinstance(widget, QMessageBox):
        saida_textos += [widget.text(), widget.informativeText()]
    return [t for t in saida_textos if t]


def fechar_caixas() -> None:
    app = QApplication.instance()
    caixa = app.activeModalWidget()
    if caixa is None:
        return
    for t in textos_de(caixa):
        vistos.append((f"caixa “{caixa.windowTitle()}”", t))
    n = len(list(saida.glob("caixa_*.png")))
    if n < 40:
        caixa.grab().save(str(saida / f"caixa_{n:02d}.png"))
    if isinstance(caixa, QDialog):
        caixa.reject()
    else:
        caixa.close()


def principal() -> None:
    app = QApplication.instance() or QApplication([])
    idioma.instalar_traducao_do_qt(app, "en")
    from docs_exemplo import criar_formulario, criar_livro
    from leitor.janela import Janela

    relogio = QTimer()
    relogio.timeout.connect(fechar_caixas)
    relogio.start(150)

    livro = criar_livro(saida / "book.pdf")
    janela = Janela()
    janela.resize(1300, 900)
    janela.show()
    app.processEvents()
    janela.grab().save(str(saida / "1_vazia.png"))
    janela.abrir(livro)
    for _ in range(10):
        app.processEvents()
    janela.grab().save(str(saida / "2_documento.png"))
    for t in textos_de(janela):  # barra de ferramentas, abas e painéis
        vistos.append(("janela", t))
    from PySide6.QtWidgets import QDockWidget
    for painel in janela.findChildren(QDockWidget):
        vistos.append(("painel", painel.windowTitle()))

    # menus, dicas e barra de ferramentas
    for menu_acao in janela.menuBar().actions():
        vistos.append(("menu", menu_acao.text()))
        menu = menu_acao.menu()
        for acao in menu.actions() if menu else []:
            vistos.extend([("menu", acao.text()), ("dica", acao.toolTip())])
            if acao.menu():
                for sub in acao.menu().actions():
                    vistos.append(("submenu", sub.text()))

    # aciona cada comando (menos sair e fechar); as caixas se fecham sozinhas
    pular = {janela.a_sair, janela.a_fechar}
    acoes = [a for m in janela.menuBar().actions() if m.menu() for a in m.menu().actions()
             if not a.isSeparator() and not a.menu() and a not in pular]
    for acao in acoes:
        if not acao.isEnabled():
            continue
        try:
            acao.trigger()
        except Exception:  # noqa: BLE001
            erros.append(f"{acao.text()}: {traceback.format_exc()}")
        for _ in range(5):
            app.processEvents()
        if janela.documento.num_paginas == 0 or not janela.documento.aberto:
            janela.abrir(livro)
            app.processEvents()

    # um formulário
    formulario = criar_formulario(saida / "form.pdf")
    janela.abrir(formulario)
    for _ in range(10):
        app.processEvents()
    janela.grab().save(str(saida / "3_formulario.png"))

    # o Compilador
    from leitor.app_compilador import JanelaCompilador

    (saida / "ITs" / "Area 1").mkdir(parents=True)
    shutil.copy(livro, saida / "ITs" / "Area 1" / "IT_001_REV02_Book.pdf")
    comp = JanelaCompilador()
    comp.resize(1100, 850)
    comp.show()
    comp.origem.setText(str(saida / "ITs"))
    comp.destino.setText(str(saida / "md"))
    comp.atualizar_lista(anunciar=True)
    app.processEvents()
    comp.grab().save(str(saida / "4_compilador.png"))
    for t in textos_de(comp):
        vistos.append(("compilador", t))
    vistos.append(("compilador", comp.detalhe.text()))
    for i in range(comp.lista.topLevelItemCount()):
        item = comp.lista.topLevelItem(i)
        for j in range(item.childCount() + 1):
            alvo = item if j == 0 else item.child(j - 1)
            vistos.extend(("compilador", alvo.text(k)) for k in range(comp.lista.columnCount()))
    for k in range(comp.lista.columnCount()):
        vistos.append(("compilador", comp.lista.headerItem().text(k)))
    relogio.stop()

    # o que parece português
    suspeitos = sorted({(onde, t) for onde, t in vistos if PORTUGUES.search(re.sub(r"https?://\S+", "", t))
                        and "baixar_ia" not in t and "instalar.bat" not in t
                        and "Português" not in t and "Idioma" not in t})
    for onde, t in suspeitos:
        print(f"  parece português ({onde}): {t[:120]!r}")
    if idioma.faltando:
        print("Sem tradução:", sorted(idioma.faltando))
    for e in erros:
        print("ERRO:", e)
    print(f"{len(vistos)} textos vistos, {len(suspeitos)} suspeitos, {len(idioma.faltando)} sem tradução, "
          f"{len(erros)} erro(s)")
    assert not erros and not idioma.faltando
    print("OK, sem erros.", flush=True)
    os._exit(0)  # sem esperar o Qt desmontar as janelas (no modo sem tela ele pode travar no fim)


if __name__ == "__main__":
    try:
        principal()
    except BaseException:
        traceback.print_exc()
        for e in erros:
            print("ERRO:", e)
        raise SystemExit(1)
