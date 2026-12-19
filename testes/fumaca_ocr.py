"""Teste de fumaça do OCR na janela (sem tela: QT_QPA_PLATFORM=offscreen).

Uso: python testes/fumaca_ocr.py <pasta_de_saida>

Cria um PDF "escaneado" (páginas só com imagem), lê uma página, lê uma
área, torna o documento pesquisável, busca uma palavra, desfaz e salva.
Grava capturas da janela em PNG.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pymupdf  # noqa: E402
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

erros: list[str] = []

TEXTO = [
    "Relatório de vistoria do imóvel",
    "A vistoria foi realizada em 3 de abril, às 14h, com a presença do síndico.",
    "Foram encontradas infiltrações na cobertura e fissuras na fachada leste.",
    "O orçamento de reparo é de R$ 12.450,00, a ser aprovado em assembleia.",
]


def gancho(tipo, valor, rastro):
    import traceback

    erros.append("".join(traceback.format_exception(tipo, valor, rastro)))


def criar_escaneado(caminho: Path, paginas: int = 3) -> None:
    """PDF com páginas que são só imagem (como um escaneamento)."""
    saida = pymupdf.open()
    for n in range(paginas):
        origem = pymupdf.open()
        p = origem.new_page(width=595, height=842)
        y = 90
        for i, linha in enumerate(TEXTO):
            p.insert_text((60, y), linha + (f" (folha {n + 1})" if i == 0 else ""), fontsize=16 if i == 0 else 11)
            y += 34 if i == 0 else 20
        pix = p.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
        nova = saida.new_page(width=595, height=842)
        nova.insert_image(nova.rect, pixmap=pix)
    saida.save(caminho)


def esperar_ocr(janela, app, limite=240.0) -> None:
    inicio = time.time()
    while janela._trabalho is not None:
        app.processEvents()
        time.sleep(0.05)
        if time.time() - inicio > limite:
            raise TimeoutError("OCR demorou demais")
    for _ in range(5):
        app.processEvents()


def arrastar(widget, inicio: QPointF, fim: QPointF) -> None:
    def ev(tipo, pos, botoes):
        return QMouseEvent(tipo, pos, widget.mapToGlobal(pos), Qt.MouseButton.LeftButton, botoes,
                           Qt.KeyboardModifier.NoModifier)

    app = QApplication.instance()
    app.sendEvent(widget, ev(QEvent.Type.MouseButtonPress, inicio, Qt.MouseButton.LeftButton))
    app.sendEvent(widget, ev(QEvent.Type.MouseMove, fim, Qt.MouseButton.LeftButton))
    app.sendEvent(widget, ev(QEvent.Type.MouseButtonRelease, fim, Qt.MouseButton.NoButton))


def main() -> int:
    saida = Path(sys.argv[1] if len(sys.argv) > 1 else "saida_fumaca_ocr")
    saida.mkdir(parents=True, exist_ok=True)
    amostra = saida / "escaneado.pdf"
    criar_escaneado(amostra)
    os.environ["LOCALAPPDATA"] = str(saida / "appdata")  # memória do OCR isolada no teste
    os.environ["XDG_CACHE_HOME"] = str(saida / "appdata")

    from leitor import registro
    from leitor.janela import Janela

    registro.configurar()
    app = QApplication([])
    sys.excepthook = gancho
    janela = Janela()
    janela.resize(1400, 900)
    janela.show()
    janela.abrir(amostra)
    for _ in range(5):
        app.processEvents()
    doc = janela.documento
    assert not doc.tem_texto(0), "a amostra deveria ser só imagem"

    # 1) ler a página atual
    t = time.time()
    janela.ocr_ler_paginas([0])
    esperar_ocr(janela, app)
    texto = janela.painel_ocr.texto_exibido()
    print(f"página 1 lida em {time.time() - t:.1f}s; painel começa com:", repr(texto[:120]))
    assert "vistoria" in texto.lower() and "R$ 12.450,00" in texto, "texto esperado não apareceu no painel"
    janela.grab().save(str(saida / "1_pagina_lida.png"))

    # 2) ler de novo: deve vir da memória (rápido)
    t = time.time()
    janela.ocr_ler_paginas([0])
    esperar_ocr(janela, app)
    segundos = time.time() - t
    print(f"segunda leitura (memória): {segundos:.2f}s")

    # 3) ler uma área com a ferramenta "Ler área" (arrastando)
    janela.a_ocr_area.setChecked(True)
    v = janela.visualizador
    area_pdf = pymupdf.Rect(50, 155, 545, 200)  # linhas 3 e 4 do texto
    r = v.para_tela(0, area_pdf)
    arrastar(v._paginas[0], r.topLeft(), r.bottomRight())
    esperar_ocr(janela, app)
    texto_area = janela.painel_ocr.texto_exibido()
    print("área:", repr(texto_area[:160]))
    assert "orçamento" in texto_area.lower(), "a área não trouxe o texto esperado"
    janela.a_selecionar.setChecked(True)
    janela.grab().save(str(saida / "2_area_lida.png"))

    # 4) tornar pesquisável (sem o diálogo) e buscar
    janela._iniciar_ocr("pesquisavel", [0, 1, 2])
    esperar_ocr(janela, app)
    assert doc.tem_texto(0) and doc.tem_texto(2), "a camada de texto não foi aplicada"
    achados = doc.buscar("infiltrações")
    print("busca por 'infiltrações' depois de tornar pesquisável:", len(achados), "achado(s)")
    assert len(achados) == 3
    print("desfazer disponível:", janela.a_desfazer.text())
    janela.grab().save(str(saida / "3_pesquisavel.png"))

    # 5) desfazer tira a camada; refazer põe de volta
    janela.desfazer()
    assert not doc.tem_texto(0)
    janela.refazer()
    assert doc.tem_texto(0)

    # 6) mudar a ordem das páginas: o painel continua mostrando o texto certo
    janela._mover([0], 3)
    v.ir_para_pagina(2)
    app.processEvents()
    texto_movido = janela.painel_ocr.texto_exibido()
    print("depois de mover a página 1 para o fim, a página 3 mostra:", repr(texto_movido[:80]))
    assert "folha 1" in texto_movido

    # 7) salvar e conferir que o texto ficou no arquivo
    destino = saida / "pesquisavel.pdf"
    ok, _ = janela._tentar(doc.salvar, destino)
    assert ok
    salvo = pymupdf.open(destino)
    print("texto no arquivo salvo (pág. 1):", repr(salvo[0].get_text()[:80]))
    assert "vistoria" in salvo[0].get_text().lower()
    salvo.close()

    # 8) cancelar uma leitura longa não trava
    janela.ocr_ler_paginas([0, 1, 2])
    janela.ocr_cancelar()
    esperar_ocr(janela, app)
    print("cancelamento ok")

    janela.fechar_documento()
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
