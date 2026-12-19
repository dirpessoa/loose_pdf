"""Teste de fumaça das abas (vários documentos abertos), sem tela: QT_QPA_PLATFORM=offscreen.

Uso: python testes/fumaca_abas.py <pasta_de_saida>

Confere: cada documento abre na sua aba; abrir o mesmo arquivo de novo mostra a
aba dele; cada aba guarda página, zoom, desfazer e marcadores; a busca (Ctrl+F)
acompanha a aba; o OCR de uma aba continua quando se troca de aba e o texto
fica na aba certa; fechar uma aba com mudanças pergunta; fechar a última volta
à tela inicial; fechar a janela pergunta por cada documento com mudanças.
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

saida = Path(sys.argv[1] if len(sys.argv) > 1 else "fumaca_abas")
saida.mkdir(parents=True, exist_ok=True)
os.environ["LOCALAPPDATA"] = str(saida / "appdata")
os.environ["XDG_CACHE_HOME"] = str(saida / "appdata")

import pymupdf  # noqa: E402
from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from docs_exemplo import criar_livro, criar_pagina_de_site  # noqa: E402
from fumaca_ocr import criar_escaneado, esperar_ocr  # noqa: E402
from leitor import registro  # noqa: E402
from leitor.visualizador import Ferramenta  # noqa: E402


def processar(app, vezes=10):
    for _ in range(vezes):
        app.processEvents()


def principal() -> None:
    registro.configurar()
    for formato in (QSettings.Format.NativeFormat, QSettings.Format.IniFormat):  # configuração só do teste
        QSettings.setPath(formato, QSettings.Scope.UserScope, str(saida / "config"))
    app = QApplication.instance() or QApplication([])

    from leitor.janela import Janela

    livro = criar_livro(saida / "livro.pdf")
    site = criar_pagina_de_site(saida / "site.pdf")
    escaneado = saida / "escaneado.pdf"
    criar_escaneado(escaneado, paginas=2)
    janela = Janela()
    janela.resize(1300, 850)
    janela.show()
    processar(app)
    assert not janela.barra_abas.isVisible() and janela.barra_abas.count() == 1

    # 1) cada documento na sua aba
    janela.abrir(livro)
    processar(app)
    aba_livro = janela.aba
    assert janela.barra_abas.isVisible() and janela.barra_abas.count() == 1
    janela.visualizador.definir_zoom(1.25)
    janela.visualizador.ir_para_pagina(5)
    processar(app)
    janela.abrir(site)
    processar(app)
    aba_site = janela.aba
    assert janela.barra_abas.count() == 2 and aba_site is not aba_livro
    assert janela.documento.nome == "site.pdf" and janela.windowTitle().startswith("site.pdf")
    assert [janela.barra_abas.tabText(i) for i in range(2)] == ["livro.pdf", "site.pdf"]
    janela.grab().save(str(saida / "1_duas_abas.png"))

    # 2) abrir o mesmo arquivo de novo só mostra a aba dele (com a página e o zoom de antes)
    janela.abrir(livro)
    processar(app)
    assert janela.barra_abas.count() == 2 and janela.aba is aba_livro
    assert janela.visualizador.pagina_atual == 5 and abs(janela.visualizador.zoom - 1.25) < 0.01
    print("de volta ao livro: página", janela.visualizador.pagina_atual + 1, "zoom", janela.visualizador.zoom)

    # 3) desfazer e "modificado" são de cada documento; a ferramenta escolhida vale para todas
    janela.proxima_aba()
    processar(app)
    assert janela.aba is aba_site
    janela.girar(90, [0])
    processar(app)
    assert janela.documento.modificado and janela.barra_abas.tabText(1) == "site.pdf *"
    janela.a_destacar.setChecked(True)
    janela.proxima_aba(-1)
    processar(app)
    assert janela.aba is aba_livro and not janela.documento.modificado and not janela.a_desfazer.isEnabled()
    assert janela.visualizador.ferramenta == Ferramenta.DESTACAR
    janela.a_selecionar.setChecked(True)

    # 4) Ctrl+F: os destaques ficam na aba da tela; ao trocar, a busca é refeita no outro documento
    janela.barra_busca.abrir()
    janela._buscar("contratado", +1)
    processar(app)
    achados_livro = len(janela._busca_resultados)
    assert achados_livro > 0 and aba_livro.visualizador._busca
    janela._mudar_para(aba_site)
    processar(app)
    assert not aba_livro.visualizador._busca  # destaques da aba anterior apagados
    print("busca 'contratado': livro", achados_livro, "| site", len(janela._busca_resultados))
    janela.barra_busca.fechar()

    # 5) marcadores e anotações: cada aba tem os seus painéis
    janela.mostrar_marcadores()
    processar(app)
    assert janela.lateral.currentWidget() is janela.pilha_marcadores
    assert janela.pilha_marcadores.currentWidget() is aba_site.painel_marcadores

    # 6) o OCR continua quando se troca de aba e o texto fica na aba do documento lido
    janela.abrir(escaneado)
    processar(app)
    aba_escaneado = janela.aba
    janela.ocr_ler_paginas([0])
    janela._mudar_para(aba_livro)
    processar(app)
    esperar_ocr(janela, app)
    assert len(aba_escaneado.ocr_paginas) == 1 and not aba_livro.ocr_paginas
    assert janela.painel_ocr.texto_exibido() == ""  # o livro não tem texto lido pelo OCR
    janela._mudar_para(aba_escaneado)
    processar(app)
    texto = janela.painel_ocr.texto_exibido()
    print("OCR feito em outra aba, depois mostrado:", repr(texto[:60]))
    assert "vistoria" in texto.lower()
    janela.grab().save(str(saida / "2_ocr_em_outra_aba.png"))

    # 7) clique com o botão do meio fecha a aba (o escaneado não tem mudanças: fecha sem perguntar)
    perguntas: list[str] = []

    def responder(resposta):
        def pergunta(*args, **kwargs):
            perguntas.append(args[2])
            return resposta
        return staticmethod(pergunta)

    QMessageBox.question = responder(QMessageBox.StandardButton.Cancel)
    indice = janela.abas().index(aba_escaneado)
    QTest.mouseClick(janela.barra_abas, Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier,
                     janela.barra_abas.tabRect(indice).center())
    processar(app)
    assert janela.barra_abas.count() == 2 and aba_escaneado not in janela.abas() and not perguntas

    # 8) fechar a aba com mudanças pergunta; "Cancelar" mantém a aba
    janela._mudar_para(aba_livro)
    janela._fechar_aba_pelo_indice(janela.abas().index(aba_site))
    processar(app)
    assert perguntas and "site.pdf" in perguntas[-1] and aba_site in janela.abas() and janela.aba is aba_site

    # 9) fechar a janela: pergunta por cada documento com mudanças ("Cancelar" deixa a janela aberta)
    perguntas.clear()
    janela._mudar_para(aba_livro)
    janela.close()
    processar(app)
    assert janela.isVisible() and len(perguntas) == 1 and janela.aba is aba_site

    # 10) "Descartar" fecha a aba; fechar a última aba volta à tela inicial
    QMessageBox.question = responder(QMessageBox.StandardButton.Discard)
    janela.fechar_documento()
    processar(app)
    assert janela.barra_abas.count() == 1 and janela.aba is aba_livro
    pagina_ao_fechar = janela.visualizador.posicao_no_topo()[0]
    janela.fechar_documento()
    processar(app)
    assert janela.barra_abas.count() == 1 and not janela.documento.aberto
    assert janela.pilha.currentIndex() == 0 and not janela.barra_abas.isVisible()

    # 11) a posição de cada documento foi guardada ao fechar: reabrir o livro volta à mesma página
    janela.abrir(livro)
    processar(app)
    assert janela.visualizador.posicao_no_topo()[0] == pagina_ao_fechar and pagina_ao_fechar >= 4
    janela.abrir(site)
    processar(app)
    janela.abrir(livro)  # já aberto: só mostra
    processar(app)
    assert janela.barra_abas.count() == 2

    # 12) o modo noturno vale para todas as abas
    janela.a_noturno.trigger()
    processar(app)
    assert all(a.visualizador.noturno for a in janela.abas())
    janela.a_noturno.trigger()
    janela.close()
    processar(app)
    assert not janela.isVisible()
    pymupdf.TOOLS.mupdf_display_errors(False)
    print("OK, sem erros.")


if __name__ == "__main__":
    try:
        principal()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
