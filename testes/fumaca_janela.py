"""Teste de fumaça da janela: abre, mexe e salva sem tela (QT_QPA_PLATFORM=offscreen).

Uso: python testes/fumaca_janela.py <pasta_de_saida>
Grava capturas da janela em PNG para conferir a aparência.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pymupdf  # noqa: E402
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

erros: list[str] = []


def gancho(tipo, valor, rastro):
    import traceback

    erros.append("".join(traceback.format_exception(tipo, valor, rastro)))


def criar_amostra(caminho: Path) -> None:
    doc = pymupdf.open()
    for i in range(6):
        largura, altura = (842, 595) if i == 3 else (595, 842)
        p = doc.new_page(width=largura, height=altura)
        p.insert_text((60, 80), f"Contrato de prestação de serviços — página {i + 1}", fontsize=18)
        y = 120
        for linha in range(18):
            p.insert_text(
                (60, y),
                f"Linha {linha + 1}: cláusula de rescisão, prazos, multa e foro da comarca.",
                fontsize=11,
            )
            y += 20
        p.draw_rect(pymupdf.Rect(60, y + 10, 300, y + 90), color=(0.2, 0.4, 0.8), width=1.5)
    doc.save(caminho)


def arrastar(widget, inicio: QPointF, fim: QPointF) -> None:
    def ev(tipo, pos, botoes):
        return QMouseEvent(tipo, pos, widget.mapToGlobal(pos), Qt.MouseButton.LeftButton, botoes,
                           Qt.KeyboardModifier.NoModifier)

    app = QApplication.instance()
    app.sendEvent(widget, ev(QEvent.Type.MouseButtonPress, inicio, Qt.MouseButton.LeftButton))
    meio = QPointF((inicio.x() + fim.x()) / 2, (inicio.y() + fim.y()) / 2)
    app.sendEvent(widget, ev(QEvent.Type.MouseMove, meio, Qt.MouseButton.LeftButton))
    app.sendEvent(widget, ev(QEvent.Type.MouseMove, fim, Qt.MouseButton.LeftButton))
    app.sendEvent(widget, ev(QEvent.Type.MouseButtonRelease, fim, Qt.MouseButton.NoButton))


def main() -> int:
    saida = Path(sys.argv[1] if len(sys.argv) > 1 else "saida_fumaca")
    saida.mkdir(parents=True, exist_ok=True)
    amostra = saida / "amostra.pdf"
    criar_amostra(amostra)

    from leitor import registro
    from leitor.janela import Janela
    from leitor.visualizador import Ferramenta

    registro.configurar()
    app = QApplication([])
    sys.excepthook = gancho
    janela = Janela()
    janela.resize(1280, 860)
    janela.show()
    app.processEvents()
    janela.grab().save(str(saida / "0_inicial.png"))

    janela.abrir(amostra)
    for _ in range(5):
        app.processEvents()
    v = janela.visualizador
    janela.grab().save(str(saida / "1_aberto.png"))
    print("páginas:", janela.documento.num_paginas, "zoom:", round(v.zoom, 3), "atual:", v.pagina_atual)

    # Selecionar texto arrastando na página 1 e copiar
    pagina1 = v._paginas[0]
    palavras = v.palavras(0)
    alvo_ini = v.para_tela(0, pymupdf.Rect(palavras[12][:4])).center()
    alvo_fim = v.para_tela(0, pymupdf.Rect(palavras[40][:4])).center()
    arrastar(pagina1, alvo_ini, alvo_fim)
    print("selecionado:", repr(v.texto_selecionado()[:70]))
    assert v.texto_selecionado(), "seleção vazia"
    v.copiar_selecao()
    print("área de transferência:", repr(QApplication.clipboard().text()[:40]))
    janela.grab().save(str(saida / "2_selecao.png"))

    # Destacar com a ferramenta Destacar
    janela.a_destacar.setChecked(True)
    assert v.ferramenta == Ferramenta.DESTACAR
    a = v.para_tela(0, pymupdf.Rect(palavras[60][:4])).center()
    b = v.para_tela(0, pymupdf.Rect(palavras[75][:4])).center()
    arrastar(pagina1, a, b)
    app.processEvents()
    print("anotações pág. 1:", [x["tipo"] for x in janela.documento.anotacoes(0)])
    assert any(x["tipo"] == "Highlight" for x in janela.documento.anotacoes(0))

    # Nota (sem a janela de texto: chama o documento direto e atualiza)
    janela.documento.adicionar_nota(0, pymupdf.Point(400, 300), "Conferir esta cláusula")
    janela._apos_mudanca()
    janela.a_selecionar.setChecked(True)
    app.processEvents()
    janela.grab().save(str(saida / "3_anotacoes.png"))

    # Girar página 2 e ir para ela
    janela.girar(90, [1])
    v.ir_para_pagina(1)
    app.processEvents()
    assert janela.documento.pagina(1).rotation == 90
    # destacar numa página girada pela interface
    janela.a_destacar.setChecked(True)
    pal2 = v.palavras(1)
    a = v.para_tela(1, pymupdf.Rect(pal2[5][:4])).center()
    b = v.para_tela(1, pymupdf.Rect(pal2[20][:4])).center()
    arrastar(v._paginas[1], a, b)
    janela.a_selecionar.setChecked(True)
    app.processEvents()
    print("anotações pág. 2 (girada):", [x["tipo"] for x in janela.documento.anotacoes(1)])
    janela.grab().save(str(saida / "4_girada.png"))

    # Busca
    janela.barra_busca.abrir()
    janela.barra_busca.campo.setText("rescisão")
    janela._buscar("rescisão", +1)
    janela._buscar("rescisão", +1)
    app.processEvents()
    print("busca:", janela.barra_busca.resultado.text())
    janela.grab().save(str(saida / "5_busca.png"))
    janela.barra_busca.fechar()

    # Zoom
    janela.visualizador.definir_zoom(1.5)
    app.processEvents()
    print("zoom 150%:", janela.campo_zoom.currentText())
    janela.visualizador.definir_zoom(1, ajustar_a_largura=True)

    # Mover, excluir, desfazer, refazer
    janela._mover([5], 0)
    print("depois de mover, pág.1:", janela.documento.pagina(0).get_text().split("\n")[0][-10:])
    janela.excluir([2])
    print("páginas após excluir:", janela.documento.num_paginas)
    janela.desfazer()
    janela.desfazer()
    janela.refazer()
    print("após desfazer/refazer:", janela.documento.num_paginas, "| desfazer:", janela.a_desfazer.text())

    # Reordenar pelas miniaturas (simula o resultado de uma arrastada)
    janela.miniaturas.clearSelection()
    janela.miniaturas.item(4).setSelected(True)
    janela._reordenar([4, 0, 1, 2, 3, 5])
    print("após reordenar, selecionadas:", janela.miniaturas.indices_selecionados())

    # Salvar como e reabrir
    destino = saida / "resultado.pdf"
    ok, _ = janela._tentar(janela.documento.salvar, destino)
    assert ok and destino.exists()
    janela.atualizar_interface()
    print("título:", janela.windowTitle(), "| modificado:", janela.isWindowModified())
    janela.grab().save(str(saida / "6_final.png"))

    janela.fechar_documento()
    app.processEvents()
    janela.grab().save(str(saida / "7_fechado.png"))
    janela.close()

    if erros:
        print("ERROS:")
        for e in erros:
            print(e)
        return 1
    print("OK, sem erros.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
