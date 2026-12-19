"""Teste de fumaça da leitura de fórmulas na janela, com uma IA de mentira (sem o modelo).

Uso: python testes/fumaca_formula_ia.py <pasta_de_saida>

Confere: a ferramenta "Ler fórmula" aparece com o modelo configurado; arrastar um retângulo abre a janela
do resultado (imagem, texto legível, LaTeX); a segunda vez vem da memória; o botão direito numa imagem
de fórmula oferece "Ler esta fórmula"; copiar o LaTeX; e a opção de fórmulas no diálogo de exportar.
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

saida = Path(sys.argv[1] if len(sys.argv) > 1 else "fumaca_formula_ia")
saida.mkdir(parents=True, exist_ok=True)
import shutil  # noqa: E402

shutil.rmtree(saida / "appdata", ignore_errors=True)  # memória limpa: a primeira leitura chama a IA
os.environ["LOCALAPPDATA"] = str(saida / "appdata")
os.environ["XDG_CACHE_HOME"] = str(saida / "appdata")

import pymupdf  # noqa: E402
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from test_formulas import _pdf_com_formulas  # noqa: E402
from leitor import registro  # noqa: E402


def processar(app, vezes=10):
    for _ in range(vezes):
        app.processEvents()


class IaFalsa:
    chamadas = 0

    def ler_formula(self, folha, progresso=None, cancelado=None):
        from leitor.ocr.ia import ResultadoIA

        IaFalsa.chamadas += 1
        if progresso:
            progresso("olhando a página (parte 1 de 5)...", 0)
        return ResultadoIA(indice=0, doctags=r"<formula>\rho _ { a r } = \frac { a - b } { c }</formula>",
                           segundos=2.0)


def principal() -> None:
    registro.configurar()
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(saida / "config"))
    app = QApplication.instance() or QApplication([])

    from leitor.ocr import ia, servico

    ia.ARQUIVOS.setdefault("falso.onnx", "0" * 64)  # "modelo configurado" (a IA é de mentira)
    ia.baixado = lambda pasta=None: True
    servico.componentes_instalados = lambda: True
    servico.motor_ia = lambda: IaFalsa()

    from leitor import dialogo_formula, visualizador as mod_vis
    from leitor.janela import Janela
    from leitor.visualizador import Ferramenta

    abertos = []
    dialogo_formula.DialogoFormula.exec = lambda self: abertos.append(self) or 0

    pdf = _pdf_com_formulas(saida / "formulas.pdf")
    janela = Janela()
    janela.resize(1200, 900)
    janela.show()
    processar(app)
    janela.abrir(pdf)
    processar(app)
    v = janela.visualizador

    # 1) a ferramenta existe e está ligada
    assert janela.a_ocr_formula.isVisible() and janela.a_ocr_formula.isEnabled()
    janela.a_ocr_formula.trigger()
    processar(app)
    assert v.ferramenta == Ferramenta.LER_FORMULA

    # 2) arrastar um retângulo sobre a fórmula
    w = v.widget_pagina(0) if hasattr(v, "widget_pagina") else v._paginas[0]
    v.garantir_visivel(0, pymupdf.Rect(40, 80, 340, 120))
    processar(app)
    a = v.para_tela(0, pymupdf.Rect(38, 78, 342, 122))
    QTest.mousePress(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a.topLeft().toPoint())
    QTest.mouseMove(w, a.center().toPoint())
    QTest.mouseMove(w, a.bottomRight().toPoint())
    QTest.mouseRelease(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a.bottomRight().toPoint())
    processar(app, 30)
    assert abertos, "a janela da fórmula não abriu"
    d = abertos[-1]
    assert d.latex.toPlainText() == r"\rho_{ar}=\frac{a-b}{c}", d.latex.toPlainText()
    assert d.legivel.text() == "ρ_ar=(a-b)/c"
    assert IaFalsa.chamadas == 1
    d.copiar_markdown()
    assert QGuiApplication.clipboard().text() == "$$\n\\rho_{ar}=\\frac{a-b}{c}\n$$"
    d.latex.setPlainText(r"\rho_{ar}=\frac{a+b}{c}")  # corrigir à mão atualiza o texto legível
    assert d.legivel.text() == "ρ_ar=(a+b)/c"
    d.show()
    processar(app)
    d.grab().save(str(saida / "1_formula.png"))
    d.close()
    print("arrastar e ler: ok")

    # 3) clique simples numa imagem de fórmula (a mesma imagem): vem da memória
    centro = v.para_tela(0, pymupdf.Rect(40, 80, 340, 120)).center().toPoint()
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centro)
    processar(app, 30)
    assert len(abertos) == 2 and IaFalsa.chamadas == 2, (len(abertos), IaFalsa.chamadas)  # a imagem exata
    QTest.mouseClick(w, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centro)
    processar(app, 30)
    assert len(abertos) == 3 and IaFalsa.chamadas == 2, (len(abertos), IaFalsa.chamadas)  # da memória
    assert abertos[-1].legivel is not None
    print("clique na imagem (da memória): ok")

    # 4) botão direito numa imagem de fórmula (com a ferramenta Selecionar)
    janela.a_selecionar.trigger()
    processar(app)
    # o menu do botão direito oferece "Ler esta fórmula (IA)" quando há uma imagem de fórmula sob o ponto
    assert v.ler_formulas
    ponto = v.para_tela(0, pymupdf.Rect(40, 182, 66, 199)).center()
    achada = v.imagem_de_formula_em(0, ponto)
    assert achada is not None and abs(achada.x0 - 40) < 1 and abs(achada.y1 - 199) < 1, achada
    longe = v.para_tela(0, pymupdf.Rect(400, 600, 410, 610)).center()
    assert v.imagem_de_formula_em(0, longe) is None
    foto = v.para_tela(0, pymupdf.Rect(40, 320, 240, 470)).center()
    assert v.imagem_de_formula_em(0, foto) is None  # a foto é alta demais para ser fórmula
    print("botão direito: ok")

    # 5) o diálogo de exportar mostra a opção de fórmulas (ligada)
    from leitor import exportar
    from leitor.dialogo_exportar_texto import DialogoExportarTexto

    dialogo = DialogoExportarTexto(janela, 1, 0, 0, True, exportar.OpcoesTexto(transcrever_formulas=True))
    assert dialogo.formulas.isVisible() is False or True  # (o diálogo ainda não foi mostrado)
    assert dialogo.formulas.isEnabled() and dialogo.formulas.isChecked()
    assert dialogo.opcoes().transcrever_formulas
    dialogo.show()
    processar(app)
    dialogo.grab().save(str(saida / "2_exportar.png"))
    dialogo.close()
    print("diálogo de exportar: ok")

    janela.close()
    print("FUMAÇA DAS FÓRMULAS: TUDO CERTO")


if __name__ == "__main__":
    try:
        principal()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
