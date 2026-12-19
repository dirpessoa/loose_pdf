"""Teste de fumaça das funções da versão 0.5 na janela (sem tela: QT_QPA_PLATFORM=offscreen).

Uso: python testes/fumaca_novidades.py <pasta_de_saida>

Confere: reabrir onde parou, modo noturno, tela cheia, impressão (num PDF, no
lugar da impressora), sublinhar, tachar, cores, caixa de texto, a lista de
anotações (ir, editar, exportar, excluir), o aviso de PDF arriscado, tarjas,
salvar com senha e limpar antes de enviar. Grava capturas da janela em PNG.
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

saida = Path(sys.argv[1] if len(sys.argv) > 1 else "fumaca_novidades")
saida.mkdir(parents=True, exist_ok=True)
os.environ["LOCALAPPDATA"] = str(saida / "appdata")
os.environ["XDG_CACHE_HOME"] = str(saida / "appdata")

import pymupdf  # noqa: E402
import PySide6.QtPrintSupport as suporte_impressao  # noqa: E402
from PySide6.QtCore import QPointF, QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from docs_exemplo import criar_livro  # noqa: E402
from leitor import registro  # noqa: E402


def processar(app, vezes=10):
    for _ in range(vezes):
        app.processEvents()


def principal() -> None:
    registro.configurar()
    QSettings.setPath(QSettings.Format.NativeFormat, QSettings.Scope.UserScope, str(saida / "config"))
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(saida / "config"))
    app = QApplication.instance() or QApplication([])

    from leitor.janela import Janela

    livro = criar_livro(saida / "livro.pdf")
    janela = Janela()
    janela.resize(1300, 850)
    janela.show()
    processar(app)
    v = janela.visualizador

    # 1) reabrir onde parou (página e zoom)
    janela.abrir(livro)
    processar(app)
    v.definir_zoom(1.5)
    v.ir_para_pagina(4, 0.3)
    processar(app)
    janela.fechar_documento()
    janela.abrir(livro)
    processar(app)
    print("reaberto na página", v.pagina_atual + 1, "zoom", round(v.zoom, 2))
    assert v.pagina_atual == 4 and abs(v.zoom - 1.5) < 0.01
    v.definir_zoom(1, ajustar_a_largura=True)

    # 2) modo noturno: fundo escuro na tela, sem mexer no arquivo
    janela.a_noturno.trigger()
    processar(app)
    imagem = v.imagem(0, 1.0)
    fundo = imagem.pixelColor(5, 5)
    print("modo noturno, cor do fundo da página:", fundo.name())
    assert fundo.red() < 60 and fundo.green() < 60 and fundo.blue() < 60
    janela.grab().save(str(saida / "1_noturno.png"))
    janela.a_noturno.trigger()
    processar(app)
    assert v.imagem(0, 1.0).pixelColor(5, 5).red() > 240
    assert not janela.documento.modificado

    # 3) tela cheia: só a página; Esc volta como estava
    assert janela.menuBar().isVisible() and janela.lateral.isVisible()
    janela.a_tela_cheia.trigger()
    processar(app)
    assert janela.isFullScreen() and not janela.menuBar().isVisible() and not janela.lateral.isVisible()
    janela.grab().save(str(saida / "2_tela_cheia.png"))
    janela._esc()
    processar(app)
    assert not janela.isFullScreen() and janela.menuBar().isVisible() and janela.lateral.isVisible()
    assert not janela.a_tela_cheia.isChecked()

    # 4) imprimir: num PDF no lugar da impressora, páginas 2 a 4 (a 3 deitada)
    janela.documento.girar([2], 90)
    janela._apos_mudanca()
    impresso = saida / "impresso.pdf"

    class DialogoFalso(suporte_impressao.QPrintDialog):
        def exec(self):
            impressora = self.printer()
            impressora.setOutputFormat(suporte_impressao.QPrinter.OutputFormat.PdfFormat)
            impressora.setOutputFileName(str(impresso))
            impressora.setPrintRange(suporte_impressao.QPrinter.PrintRange.PageRange)
            impressora.setFromTo(2, 4)
            return QDialog.DialogCode.Accepted

    suporte_impressao.QPrintDialog = DialogoFalso
    janela.imprimir()
    processar(app)
    resultado = pymupdf.open(impresso)
    tamanhos = [(round(p.rect.width), round(p.rect.height)) for p in resultado]
    print("impresso:", resultado.page_count, "páginas", tamanhos)
    assert resultado.page_count == 3
    assert all(altura > largura for largura, altura in tamanhos)  # papel em pé; a página deitada foi girada
    for pagina in resultado:  # cada folha tem a página desenhada (não está em branco)
        pix = pagina.get_pixmap(dpi=30)
        assert min(pix.samples) < 100
    janela.documento.desfazer()
    janela._apos_mudanca()

    # 5) marcações: sublinhar em azul, tachar em rosa e destacar em verde
    import leitor.janela as modulo_janela
    import leitor.painel_anotacoes as modulo_painel

    def selecionar(indice: int, trecho: str) -> None:
        caixa = janela.documento.pagina(indice).search_for(trecho)[0]
        e = v._escala_pagina(indice)
        v.atualizar_selecao(indice, QPointF(caixa.x0 * e + 1, caixa.y0 * e + 2), QPointF(caixa.x1 * e - 1, caixa.y1 * e - 2))

    for estilo, cor, trecho in (("sublinhar", "azul", "Prazos de entrega"), ("tachar", "rosa", "Pagamentos"),
                                ("destacar", "verde", "Multas por atraso")):
        janela._escolher_marcacao(estilo=estilo, cor=cor)
        indice = next(i for i in range(janela.documento.num_paginas) if janela.documento.pagina(i).search_for(trecho))
        selecionar(indice, trecho)
        v.destacar_selecao()
        processar(app)
    assert janela.a_destacar.text() == "Destacar" and janela.a_destacar.isChecked()
    resumo = janela.documento.resumo_anotacoes()
    print("marcações:", [(a["nome"], a["cor"], a["texto"]) for a in resumo])
    assert [(a["nome"], a["cor"], a["texto"]) for a in resumo] == [
        ("Sublinhado", "azul", "Prazos de entrega"), ("Tachado", "rosa", "Pagamentos"),
        ("Destaque", "verde", "Multas por atraso")]

    # 6) caixa de texto: um clique; o texto define o tamanho; dois cliques para editar
    modulo_janela.pedir_texto_nota = lambda *a, **k: "Conferir este prazo com o setor de compras"
    janela.a_texto.trigger()
    v.pedirCaixaTexto.emit(4, pymupdf.Rect(80, 700, 80, 700))
    processar(app)
    caixa = next(a for a in janela.documento.resumo_anotacoes() if a["tipo"] == "FreeText")
    assert caixa["texto"] == "Conferir este prazo com o setor de compras" and caixa["rect"].width > 150
    modulo_janela.pedir_texto_nota = lambda *a, **k: ("Conferir este prazo com o setor de compras antes de "
                                                        "assinar o contrato e avisar a equipe")
    janela._editar_nota(4, caixa["xref"])
    processar(app)
    editada = next(a for a in janela.documento.resumo_anotacoes() if a["tipo"] == "FreeText")
    print("caixa de texto:", editada["texto"][:40], "| altura", round(caixa["rect"].height), "->",
          round(editada["rect"].height))
    assert editada["texto"].endswith("avisar a equipe") and editada["rect"].height > caixa["rect"].height
    janela.grab().save(str(saida / "3_marcacoes.png"))

    # 7) lista de anotações: ir, exportar e excluir
    janela.a_selecionar.setChecked(True)
    janela.mostrar_anotacoes()
    processar(app)
    painel = janela.painel_anotacoes
    itens = [painel.arvore.topLevelItem(g).child(k) for g in range(painel.arvore.topLevelItemCount())
             for k in range(painel.arvore.topLevelItem(g).childCount())]
    print("lista:", [i.text(0)[:40] for i in itens])
    assert len(itens) == 4
    v.ir_para_pagina(0)
    processar(app)
    painel._ir(itens[2])
    processar(app)
    assert v.pagina_atual == itens[2].data(0, modulo_painel.PAPEL)["pagina"] and janela.a_voltar.isEnabled()
    exportado = saida / "anotacoes.md"
    modulo_painel.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(exportado), ""))
    painel.exportar()
    texto = exportado.read_text(encoding="utf-8")
    print(texto)
    assert "**Sublinhado (azul):** “Prazos de entrega”" in texto and "**Caixa de texto:** Conferir" in texto
    janela.grab().save(str(saida / "4_lista_anotacoes.png"))
    assert "”\n\n## Página 5" in texto  # linha em branco antes de cada página
    painel.arvore.setCurrentItem(painel.arvore.topLevelItem(0).child(1))  # a lista foi refeita ao exportar
    painel.excluir()
    processar(app)
    assert len(janela.documento.resumo_anotacoes()) == 3 and painel.resumo.text().startswith("3 anotação")
    janela.documento.desfazer()  # deixa o documento como estava (sem perguntar ao fechar)
    while janela.documento.pode_desfazer:
        janela.documento.desfazer()
    janela._apos_mudanca()

    # 8) PDF arriscado: faixa amarela de aviso (a análise roda em segundo plano)
    import time

    import leitor.dialogos_seguranca as modulo_dialogos
    from leitor import seguranca
    from PySide6.QtWidgets import QMessageBox
    from test_seguranca import _pdf_arriscado

    arriscado = _pdf_arriscado(saida / "arriscado.pdf")
    janela.abrir(arriscado)
    v = janela.visualizador  # cada documento abre na sua aba
    limite = time.monotonic() + 20
    while not janela.barra_aviso.isVisible() and time.monotonic() < limite:
        processar(app)
        time.sleep(0.05)
    print("aviso:", janela.barra_aviso.texto.text().splitlines()[0])
    assert janela.barra_aviso.isVisible() and "JavaScript" in janela.barra_aviso.texto.text()
    janela.grab().save(str(saida / "5_aviso.png"))

    respostas: dict[str, str] = {}  # pedaço do texto da caixa -> botão a clicar
    mostradas: list[str] = []

    def responder(caixa):
        mostradas.append(caixa.text())
        for trecho, botao in respostas.items():
            if trecho in caixa.text():
                next(b for b in caixa.buttons() if b.text() == botao).click()
                return 0
        caixa.buttons()[-1].click()
        return 0

    QMessageBox.exec = responder
    janela.mostrar_analise()
    assert "programas embutidos (JavaScript)" in mostradas[-1]

    # 9) tarja pela ferramenta; ao salvar, o programa oferece aplicar
    janela.a_tarjar.trigger()
    selecionar(0, "Maria Souza")
    v.tarjar_selecao()
    processar(app)
    assert janela.documento.tarjas_pendentes() == 1
    janela.grab().save(str(saida / "6_tarja_marcada.png"))
    tarjado = saida / "tarjado.pdf"
    modulo_janela.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(tarjado), ""))
    respostas["ainda não aplicada"] = "Aplicar as tarjas e salvar"
    assert janela.salvar_como()
    salvo = pymupdf.open(tarjado)
    assert "Maria Souza" not in salvo[0].get_text() and "Contrato de" in salvo[0].get_text()
    assert janela.documento.tarjas_pendentes() == 0

    # 10) tarjar tudo que for igual (CPF)
    modulo_dialogos.DialogoTarjarIguais.escolha = lambda self: (seguranca.PADROES["CPF"], True, "CPF")
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    janela.tarjar_iguais()
    processar(app)
    assert janela.documento.tarjas_pendentes() == 2
    janela.aplicar_tarjas()
    assert janela.documento.tarjas_pendentes() == 0 and "123.456.789-09" not in janela.documento.pagina(0).get_text()

    # 11) salvar com senha
    modulo_dialogos.DialogoSenha.valor = lambda self: "Segredo#2026"
    protegido = saida / "protegido.pdf"
    modulo_janela.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(protegido), ""))
    janela.salvar_com_senha()
    teste = pymupdf.open(protegido)
    assert teste.needs_pass and teste.authenticate("Segredo#2026") and janela.a_tirar_senha.isEnabled()

    # 12) limpar antes de enviar, apagando também as anotações
    modulo_dialogos.DialogoLimpeza.exec = lambda self: QDialog.DialogCode.Accepted
    modulo_dialogos.DialogoLimpeza.escolhidas = lambda self: seguranca.OpcoesLimpeza(anotacoes=True)
    limpo = saida / "limpo.pdf"
    modulo_janela.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(limpo), ""))
    respostas["Cópia limpa salva"] = "Fechar"
    janela.limpar_antes_de_enviar()
    copia = pymupdf.open(limpo)
    assert copia.needs_pass and copia.authenticate("Segredo#2026")  # a senha continua
    assert not seguranca.analisar(copia).tem_risco and not list(copia[0].annots())
    assert not copia.metadata.get("author")
    print("cópia limpa:", [linha for linha in mostradas[-1].splitlines() if linha.startswith("•")])

    # 13) diminuir o tamanho de um documento escaneado; se já estiver compacto, não salva nada
    import leitor.dialogos as modulo_dialogos_gerais
    from test_exportar import criar_escaneado

    escaneado = criar_escaneado(saida / "escaneado.pdf")
    janela.abrir(escaneado)
    v = janela.visualizador
    processar(app)
    assert janela.a_diminuir.isEnabled() and janela.a_exportar_texto.isEnabled()
    modulo_dialogos_gerais.DialogoDiminuir.nivel = lambda self: "equilibrado"
    menor = saida / "escaneado (menor).pdf"
    modulo_janela.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(menor), ""))
    respostas["Cópia menor salva"] = "Fechar"
    janela.diminuir_tamanho()
    print("cópia menor:", " ".join(mostradas[-1].split()[-6:]))
    assert menor.exists() and menor.stat().st_size < escaneado.stat().st_size * 0.2
    assert pymupdf.open(menor).page_count == 2 and not janela.documento.modificado
    janela.abrir(menor)
    v = janela.visualizador
    processar(app)
    informacoes: list[str] = []
    QMessageBox.information = staticmethod(lambda *a, **k: informacoes.append(a[2]))
    de_novo = saida / "de novo.pdf"
    modulo_janela.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(de_novo), ""))
    janela.diminuir_tamanho()
    print("de novo:", informacoes[-1])
    assert "Não deu para diminuir" in informacoes[-1] and not de_novo.exists()
    # o arquivo novo não pode ficar no lugar do documento aberto
    modulo_janela.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(menor), ""))
    erros: list[str] = []
    janela._erro = lambda texto: erros.append(texto)
    janela.diminuir_tamanho()
    assert erros and "não pode ficar no lugar" in erros[-1]

    # 14) exportar páginas como imagem
    janela.abrir(livro)
    v = janela.visualizador
    processar(app)
    modulo_dialogos_gerais.DialogoExportar.escolha = lambda self: ([0, 2], "png", 96)
    pasta_imagens = saida / "imagens"
    pasta_imagens.mkdir(exist_ok=True)
    for antigo in pasta_imagens.iterdir():
        antigo.unlink()
    modulo_janela.QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: str(pasta_imagens))
    janela.exportar_imagens()
    processar(app)
    arquivos = sorted(p.name for p in pasta_imagens.iterdir())
    print("imagens:", arquivos)
    assert arquivos == ["livro - página 001.png", "livro - página 003.png"]
    assert abs(pymupdf.Pixmap(str(pasta_imagens / arquivos[0])).width - 595 * 96 / 72) <= 1

    # 15) exportar o texto: com marcadores, eles viram os títulos
    from leitor.marcadores import Marcador

    marcadores = []
    for indice in range(2, janela.documento.num_paginas):
        for nivel, titulo in ((1, "1 Introdução"), (2, "1.1 Objetivos do documento"), (2, "1.2 Definições")):
            achado = janela.documento.pagina(indice).search_for(titulo)
            if achado:
                marcadores.append(Marcador(titulo, nivel, indice, (achado[0].x0, achado[0].y0)))
    janela.documento.definir_marcadores(marcadores)
    janela._apos_mudanca()
    from leitor import dialogo_exportar_texto, exportar as modulo_exportar

    dialogo_exportar_texto.DialogoExportarTexto.escolha = lambda self: ([2, 3], modulo_exportar.OpcoesTexto())
    texto_md = saida / "livro - texto.md"
    modulo_janela.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(texto_md), ""))
    janela.exportar_texto()
    exportado = texto_md.read_text(encoding="utf-8")
    print(exportado[:300])
    assert "## 1 Introdução" in exportado and "### 1.2 Definições" in exportado
    assert "O contratado deverá" in exportado
    janela.documento.desfazer()
    janela._apos_mudanca()
    assert not janela.documento.modificado

    print("OK, sem erros.")


if __name__ == "__main__":
    try:
        principal()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
