"""Teste de fumaça da conversão com IA na janela (sem tela: QT_QPA_PLATFORM=offscreen).

Uso: python testes/fumaca_ia.py <pasta_de_saida>

Usa uma IA "de mentira" (que transcreve a camada de texto da página em DocTags),
para testar o caminho da janela sem o modelo de verdade: menu, diálogo, trabalho
em segundo plano, painel (IA x OCR comum), memória, cancelamento, abas e salvar.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pymupdf  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

erros: list[str] = []


def gancho(tipo, valor, rastro):
    import traceback

    erros.append("".join(traceback.format_exception(tipo, valor, rastro)))


def criar_pdf(caminho: Path, paginas: int = 3) -> None:
    doc = pymupdf.open()
    for n in range(paginas):
        p = doc.new_page(width=595, height=842)
        p.insert_text((60, 90), f"Relatório da folha {n + 1}", fontsize=16)
        p.insert_text((60, 130), "Foram encontradas infiltrações na cobertura.", fontsize=11)
    doc.save(caminho)


class MotorFalso:
    """Faz o papel do MotorDocling: "lê" a camada de texto e devolve DocTags (com uma tabela)."""

    dispositivo = "processador"
    aviso_dispositivo = ""

    def __init__(self, demora: float = 0.02):
        self.chamadas = 0
        self.demora = demora

    def converter(self, pagina, progresso=None, cancelado=None, max_palavras=0):
        from leitor.ocr.docling import ConversaoCancelada
        from leitor.ocr.ia import ResultadoIA

        self.chamadas += 1
        for k in range(10):
            if cancelado and cancelado():
                raise ConversaoCancelada()
            if progresso:
                progresso(f"escrevendo ({k * 32} palavras)...", k * 32)
            time.sleep(self.demora)
        linhas = [linha for linha in pagina.get_text().splitlines() if linha.strip()]
        doctags = (f"<doctag><title><loc_10><loc_10><loc_300><loc_30>{linhas[0]}</title>"
                   + "".join(f"<text>{linha}</text>" for linha in linhas[1:])
                   + "<otsl><ched>Item<ched>Valor<nl><fcel>Reparo<fcel>R$ 12.450,00<nl></otsl></doctag>")
        return ResultadoIA(pagina.number, doctags, 75.0, 120, True, False, 13, "processador")


def esperar(janela, app, limite=60.0) -> None:
    inicio = time.time()
    while janela._trabalho is not None:
        app.processEvents()
        time.sleep(0.02)
        if time.time() - inicio > limite:
            raise TimeoutError("demorou demais")
    for _ in range(5):
        app.processEvents()


def main() -> int:  # noqa: C901 - roteiro do teste
    saida = Path(sys.argv[1] if len(sys.argv) > 1 else "saida_fumaca_ia")
    saida.mkdir(parents=True, exist_ok=True)
    amostra = saida / "relatorio.pdf"
    outro = saida / "outro.pdf"
    criar_pdf(amostra)
    criar_pdf(outro, 1)
    os.environ["LOCALAPPDATA"] = str(saida / "appdata")  # memória isolada no teste
    os.environ["XDG_CACHE_HOME"] = str(saida / "appdata")

    from leitor import registro
    from leitor.janela import Janela
    from leitor.ocr import ia, servico
    from leitor.ocr.resultado import Linha, Palavra, ResultadoPagina
    from leitor import painel_ocr

    registro.configurar()
    app = QApplication([])
    sys.excepthook = gancho
    mensagens: list[str] = []
    QMessageBox.information = staticmethod(lambda *a, **k: mensagens.append(a[2]) or QMessageBox.StandardButton.Ok)
    escolha = {"paginas": [0]}

    def exec_falso(dialogo):
        dialogo.paginas = list(escolha["paginas"])
        return True

    painel_ocr.DialogoConverterIA.exec = exec_falso

    janela = Janela()
    janela.resize(1400, 900)
    janela.show()
    janela.abrir(amostra)
    for _ in range(5):
        app.processEvents()
    if not ia.ARQUIVOS:  # versão sem o modelo configurado: a opção fica escondida
        assert not janela.a_ocr_ia.isVisible()
        ia.ARQUIVOS["config.json"] = "0" * 64  # daqui em diante, finge uma versão configurada
        janela.a_ocr_ia.setVisible(True)
        janela.atualizar_interface()
    assert janela.a_ocr_ia.isEnabled(), "a opção de IA deveria estar ativa com um documento aberto"

    # 1) modelo ainda não baixado: explica como baixar e não começa nada
    ia.baixado = lambda pasta=None: False
    janela.ocr_converter_ia()
    assert mensagens and "baixar_ia.bat" in mensagens[-1] and janela._trabalho is None
    print("sem o modelo: mensagem ok")

    # 2) converter a página atual
    motor = MotorFalso()
    ia.baixado = lambda pasta=None: True
    servico.motor_ia = lambda: motor
    estados = []
    janela.ocr_converter_ia()
    assert janela._trabalho is not None and janela._trabalho_tipo == "ia"
    while janela._trabalho is not None:
        app.processEvents()
        estados.append(janela.painel_ocr.estado.text())
        time.sleep(0.01)
    esperar(janela, app)
    texto = janela.painel_ocr.texto_exibido()
    titulo = janela.painel_ocr.titulo.text()
    print("estados do progresso:", sorted(set(e for e in estados if e))[:4])
    print("título:", titulo)
    print("painel:", repr(texto[:140]))
    assert texto.startswith("# Relatório da folha 1\n") and "| Reparo | R$ 12.450,00 |" in texto
    assert "convertida pela IA" in titulo and "1 min 15 s" in titulo
    assert any("IA, página 1" in e for e in estados)
    assert not janela.painel_ocr.duvidas.isEnabled() and not janela.painel_ocr.linha_origem.isVisible()
    janela.painel_ocr.modo.setCurrentIndex(1)
    simples = janela.painel_ocr.texto_exibido()
    assert simples.startswith("Relatório da folha 1\n") and "Reparo\tR$ 12.450,00" in simples
    janela.painel_ocr.modo.setCurrentIndex(0)
    janela.grab().save(str(saida / "1_convertida.png"))

    # 3) de novo: vem da memória, sem chamar a IA
    janela.ocr_converter_ia()
    esperar(janela, app)
    assert motor.chamadas == 1 and "da memória" in janela.painel_ocr.titulo.text()
    print("segunda vez: da memória")

    # 4) a mesma página também lida pelo OCR comum: dá para escolher qual mostrar
    aba = janela.aba
    xref = janela.documento.xref_pagina(0)
    quad = ((60.0, 80.0), (300.0, 80.0), (300.0, 96.0), (60.0, 96.0))
    palavras = [Palavra(p, quad, 0.9) for p in "Texto do OCR comum".split()]
    aba.ocr_paginas[xref] = ResultadoPagina(0, 595, 842, [Linha("Texto do OCR comum", quad, 0.9, palavras)])
    janela.painel_ocr.mostrar(0)
    assert janela.painel_ocr.linha_origem.isVisible() and "convertida pela IA" in janela.painel_ocr.titulo.text()
    janela.painel_ocr.origem.setCurrentIndex(1)
    assert "Texto do OCR comum" in janela.painel_ocr.texto_exibido()
    janela.painel_ocr.origem.setCurrentIndex(0)
    assert janela.painel_ocr.texto_exibido().startswith("# Relatório da folha 1")
    print("escolha entre IA e OCR comum: ok")

    # 5) converter as 3 páginas e cancelar no meio: as já convertidas ficam
    motor.demora = 0.15
    escolha["paginas"] = [0, 1, 2]
    janela.ocr_converter_ia()
    inicio = time.time()
    while motor.chamadas < 2 and time.time() - inicio < 20:
        app.processEvents()
        time.sleep(0.01)
    janela.ocr_cancelar()
    esperar(janela, app)
    print("cancelado; status:", janela.statusBar().currentMessage())
    assert "cancelada" in janela.statusBar().currentMessage()
    assert len(aba.ocr_ia) == 1, "a página 2 não deveria ter terminado"

    # 6) converter tudo; salvar o texto de todas as páginas
    motor.demora = 0.0
    janela.ocr_converter_ia()
    esperar(janela, app)
    assert len(aba.ocr_ia) == 3
    assert "3 páginas convertidas com IA" in janela.statusBar().currentMessage()
    documento_md = janela.painel_ocr.texto_documento(markdown=True)
    assert documento_md.count("## Página") == 3 and "# Relatório da folha 3" in documento_md
    print("texto do documento:", documento_md.count("## Página"), "páginas")

    # 7) outra aba: o painel acompanha; ao voltar, a conversão continua lá
    janela.abrir(outro)
    for _ in range(5):
        app.processEvents()
    janela.painel_ocr.mostrar(0)
    assert janela.painel_ocr.texto_exibido() == ""
    janela._mudar_para(aba)
    janela.painel_ocr.mostrar(2)
    assert janela.painel_ocr.texto_exibido().startswith("# Relatório da folha 3")
    print("troca de aba: ok")

    # 8) salvar (os números internos das páginas podem mudar): a conversão segue a página certa
    destino = saida / "salvo.pdf"
    janela.documento.caminho = destino
    assert janela.salvar()
    janela.painel_ocr.mostrar(1)
    assert janela.painel_ocr.texto_exibido().startswith("# Relatório da folha 2")
    print("depois de salvar: ok")

    # 9) mover páginas: a conversão acompanha a página
    janela._mover([0], 3)
    janela.painel_ocr.mostrar(2)
    assert janela.painel_ocr.texto_exibido().startswith("# Relatório da folha 1")
    print("depois de mover: ok")

    # 10) fechar no meio de uma conversão não trava nem quebra
    motor.demora = 0.2
    motor.chamadas = 0
    for xref in list(aba.ocr_ia):
        del aba.ocr_ia[xref]
    from leitor.ocr.cache import CacheOCR

    CacheOCR().limpar()  # apaga também a memória da IA
    janela.ocr_converter_ia()
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)
    janela._confirmar_descarte = lambda: True  # as páginas mudaram de lugar: não perguntar se quer salvar
    janela.fechar_documento()
    for _ in range(10):
        app.processEvents()
    assert janela._trabalho is None
    print("fechar no meio: ok")

    janela._confirmar_descarte = lambda: True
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
