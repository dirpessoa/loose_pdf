"""Teste de fumaça dos marcadores na janela (sem tela: QT_QPA_PLATFORM=offscreen).

Uso: python testes/fumaca_marcadores.py <pasta_de_saida>

Abre um livro de exemplo, cria um marcador à mão, gera o índice automático,
navega, renomeia, muda níveis, arrasta, exclui, insere a página de sumário,
clica nos links dela e volta (Alt+←), cria marcadores pelo botão direito,
troca e exclui o sumário, salva e confere o arquivo salvo. Grava capturas da
janela em PNG.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pymupdf  # noqa: E402
from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QMessageBox  # noqa: E402

from docs_exemplo import ESTRUTURA, criar_livro, pagina_esperada  # noqa: E402

erros: list[str] = []


def gancho(tipo, valor, rastro):
    import traceback

    texto = "".join(traceback.format_exception(tipo, valor, rastro))
    erros.append(texto)
    print(texto, file=sys.stderr)


def processar(app, vezes=8):
    for _ in range(vezes):
        app.processEvents()


def main() -> int:
    saida = Path(sys.argv[1] if len(sys.argv) > 1 else "saida_fumaca_marcadores")
    saida.mkdir(parents=True, exist_ok=True)
    livro = criar_livro(saida / "livro.pdf")
    os.environ["LOCALAPPDATA"] = str(saida / "appdata")
    os.environ["XDG_CACHE_HOME"] = str(saida / "appdata")

    from leitor import dialogo_indice, registro
    from leitor.janela import Janela

    registro.configurar()
    app = QApplication([])
    sys.excepthook = gancho
    janela = Janela()
    janela.resize(1400, 900)
    janela.show()
    janela.abrir(livro)
    processar(app)
    painel = janela.painel_marcadores
    v = janela.visualizador

    # 1) sem marcadores: o painel mostra a explicação
    janela.mostrar_marcadores()
    processar(app)
    assert janela.lateral.currentWidget() is janela.pilha_marcadores and painel.isVisible()
    assert painel.pilha.currentIndex() == 0

    # 2) marcador à mão no ponto do alto da tela (nome sugerido = linha do topo)
    v.ir_para_ponto(pagina_esperada(2), pymupdf.Point(0, 60))
    processar(app)
    pagina, ponto = v.posicao_no_topo()
    sugestao = janela._titulo_sugerido(pagina, ponto)
    print("posição:", pagina + 1, round(ponto.y), "| sugestão:", sugestao)
    assert pagina == pagina_esperada(2) and sugestao == "2 Condições gerais"
    painel.novo(titulo=sugestao)
    processar(app)
    assert [m.titulo for m in janela.documento.marcadores()] == ["2 Condições gerais"]
    janela.documento.desfazer()
    janela._apos_mudanca()
    assert janela.documento.marcadores() == [] and painel.pilha.currentIndex() == 0

    # 3) índice automático: o diálogo de conferência é aceito como veio
    dialogo_indice.DialogoIndice.exec = lambda self: QDialog.DialogCode.Accepted
    janela.gerar_indice()
    processar(app)
    marcadores = janela.documento.marcadores()
    print("índice automático:", [(m.titulo, m.nivel, m.pagina + 1) for m in marcadores])
    assert [(m.titulo, m.nivel, m.pagina) for m in marcadores] == [
        (t, n, pagina_esperada(i)) for n, t, i in ESTRUTURA
    ]
    assert painel.arvore.topLevelItemCount() == 3 and painel.arvore.topLevelItem(0).childCount() == 2
    janela.grab().save(str(saida / "1_indice.png"))

    # 4) clicar num marcador leva até ele
    alvo = painel.arvore.topLevelItem(2).child(1)  # 3.2 Rescisão do contrato
    painel.arvore.setCurrentItem(alvo)
    painel._ir(alvo)
    processar(app)
    print("depois do clique: página", v.pagina_atual + 1)
    assert v.pagina_atual == pagina_esperada(5)

    # 5) renomear (como se tivesse editado na árvore)
    alvo.setText(0, "3.2 Rescisão")
    processar(app)
    assert janela.documento.marcadores()[-1].titulo == "3.2 Rescisão"

    # 6) níveis: "3.2" desce para dentro do "3.1" e depois volta
    item = painel.arvore.topLevelItem(2).child(1)
    painel.arvore.setCurrentItem(item)
    painel.mudar_nivel(+1)
    processar(app)
    assert janela.documento.marcadores()[-1].nivel == 3
    painel.mudar_nivel(-1)
    processar(app)
    assert janela.documento.marcadores()[-1].nivel == 2

    # 7) arrastar: o capítulo 3 (com as seções) vai para o começo
    cap3 = painel.arvore.takeTopLevelItem(2)
    painel.arvore.insertTopLevelItem(0, cap3)
    painel.arvore.estruturaMudou.emit()
    processar(app)
    assert janela.documento.marcadores()[0].titulo == "3 Penalidades"
    assert janela.documento.descricao_desfazer == "Mover marcador"
    janela.desfazer()
    processar(app)
    assert janela.documento.marcadores()[0].titulo == "1 Introdução"

    # 8) excluir um marcador sem filhos
    item = painel.arvore.topLevelItem(0).child(1)  # 1.2 Definições
    painel.arvore.setCurrentItem(item)
    painel.excluir()
    processar(app)
    assert "1.2 Definições" not in [m.titulo for m in janela.documento.marcadores()]

    # 9) página de sumário no começo, com links
    QInputDialog.getItem = staticmethod(lambda *a, **k: ("No começo do documento", True))
    paginas_antes = janela.documento.num_paginas
    janela.inserir_sumario()
    processar(app)
    assert janela.documento.num_paginas == paginas_antes + 1
    assert janela.documento.marcadores()[0].titulo == "Sumário"
    janela.grab().save(str(saida / "2_sumario.png"))

    # 9b) clicar numa linha do sumário leva ao trecho; Alt+← volta
    v.ir_para_pagina(0)
    processar(app)
    links = v.links(0)
    alvo = next(l for l in links if l.pagina == pagina_esperada(2) + 1)  # 2 Condições gerais
    escala = v._escala_pagina(0)
    centro = QPointF((alvo.area.x0 + alvo.area.x1) / 2 * escala, (alvo.area.y0 + alvo.area.y1) / 2 * escala)
    pagina0 = v._paginas[0]
    QTest.mouseMove(pagina0, centro.toPoint())
    processar(app)
    print("cursor sobre o link:", pagina0.cursor().shape())
    assert pagina0.cursor().shape() == Qt.CursorShape.PointingHandCursor
    assert not janela.a_voltar.isEnabled()
    QTest.mouseClick(pagina0, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centro.toPoint())
    processar(app)
    print("depois de clicar no link do sumário: página", v.pagina_atual + 1)
    assert v.pagina_atual == pagina_esperada(2) + 1 and janela.a_voltar.isEnabled()
    janela.a_voltar.trigger()
    processar(app)
    assert v.pagina_atual == 0 and not janela.a_voltar.isEnabled()

    # 9c) botão direito com texto selecionado: "Criar marcador com este texto"
    QInputDialog.getText = staticmethod(lambda *a, **k: (k.get("text", ""), True))
    indice = pagina_esperada(1) + 1  # página do "1.2 Definições" (o marcador dele foi excluído no passo 8)
    titulo = janela.documento.pagina(indice).search_for("1.2 Definições")[0]
    escala = v._escala_pagina(indice)
    v.atualizar_selecao(indice, QPointF(titulo.x0 * escala + 1, titulo.y0 * escala + 2),
                        QPointF(titulo.x1 * escala - 1, titulo.y1 * escala - 2))
    assert v.texto_selecionado() == "1.2 Definições"
    v.marcador_da_selecao()
    processar(app)
    novo = next(m for m in janela.documento.marcadores() if m.titulo == "1.2 Definições")
    print("marcador pelo botão direito:", novo.titulo, "página", novo.pagina + 1, "y", novo.ponto[1])
    assert novo.pagina == indice and abs(novo.ponto[1] - (titulo.y0 - 6)) < 3
    janela.documento.desfazer()
    janela._apos_mudanca()

    # 9d) sem seleção: "Criar marcador aqui" (o nome sugerido é a linha clicada)
    v.limpar_selecao()
    v.marcador_no_ponto(indice, QPointF(titulo.x0 * escala + 5, (titulo.y0 + titulo.y1) / 2 * escala))
    processar(app)
    assert "1.2 Definições" in [m.titulo for m in janela.documento.marcadores()]
    janela.documento.desfazer()
    janela._apos_mudanca()

    # 9e) link para fora do documento: não abre; mostra o endereço e copia
    from leitor.links import SITE, Link

    mostrado = []

    def clicar_copiar(caixa):
        mostrado.append(caixa.text())
        next(b for b in caixa.buttons() if b.text() == "Copiar endereço").click()
        return 0

    QMessageBox.exec = clicar_copiar
    v.seguir_link(Link(pymupdf.Rect(0, 0, 10, 10), SITE, endereco="https://exemplo.gov.br/<b>x</b>"))
    processar(app)
    assert "não abre links" in mostrado[0] and QApplication.clipboard().text() == "https://exemplo.gov.br/<b>x</b>"

    # 9f) inserir de novo: oferece trocar o sumário antigo (fica um só, no mesmo lugar)
    QMessageBox.exec = lambda caixa: (caixa.defaultButton().click(), 0)[1]  # "Trocar"
    paginas_antes = janela.documento.num_paginas
    janela.inserir_sumario()
    processar(app)
    assert janela.documento.paginas_de_sumario() == [0] and janela.documento.num_paginas == paginas_antes
    assert janela.documento.descricao_desfazer == "Trocar sumário"

    # 9g) excluir o sumário (e desfazer, para os passos seguintes)
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    janela.excluir_sumario()
    processar(app)
    assert janela.documento.paginas_de_sumario() == [] and janela.documento.num_paginas == paginas_antes - 1
    assert "Sumário" not in [m.titulo for m in janela.documento.marcadores()]
    janela.desfazer()
    processar(app)
    assert janela.documento.paginas_de_sumario() == [0]

    # 10) excluir as páginas do capítulo 1 leva junto os marcadores delas
    inicio = pagina_esperada(0) + 1  # +1 por causa do sumário
    janela.documento.excluir([inicio, inicio + 1])
    janela._apos_mudanca()
    titulos = [m.titulo for m in janela.documento.marcadores()]
    print("depois de excluir o capítulo 1:", titulos)
    assert "1 Introdução" not in titulos and "2 Condições gerais" in titulos

    # 11) salvar e conferir o arquivo
    destino = saida / "salvo.pdf"
    janela.documento.salvar(destino)
    salvo = pymupdf.open(destino)
    print("marcadores no arquivo salvo:", salvo.get_toc())
    assert [t[1] for t in salvo.get_toc()] == titulos

    janela._confirmar_descarte = lambda: True
    janela.fechar_documento()
    processar(app)
    assert painel.pilha.currentIndex() == 0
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
