"""Teste de fumaça da comparação de versões na janela (sem tela: QT_QPA_PLATFORM=offscreen).

Uso: python testes/fumaca_comparar.py <pasta_de_saida>

Confere: comparar com um arquivo; a lista de diferenças e as marcas nas páginas;
anterior/próxima; exportar a lista; "ver no outro arquivo" (abre numa aba, com
as diferenças vistas do outro lado); a comparação se refaz sozinha quando o
documento muda; comparar com o que está salvo (mudanças ainda não salvas);
fechar a comparação. Grava capturas da janela em PNG.
"""
from __future__ import annotations

import os
import sys
import time
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

saida = Path(sys.argv[1] if len(sys.argv) > 1 else "fumaca_comparar")
saida.mkdir(parents=True, exist_ok=True)
os.environ["LOCALAPPDATA"] = str(saida / "appdata")
os.environ["XDG_CACHE_HOME"] = str(saida / "appdata")

import pymupdf  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from leitor import registro  # noqa: E402
from leitor.comparar import MUDOU, SO_AQUI, SO_NO_OUTRO  # noqa: E402

VERSAO_1 = [
    ["CONTRATO DE PRESTAÇÃO DE SERVIÇOS", "Cláusula 1. O prazo de entrega é de 30 dias úteis.",
     "Cláusula 2. O valor total é de R$ 10.000,00.", "Cláusula 3. A multa por atraso é de 2% ao mês.",
     "Cláusula 4. Os pagamentos serão mensais."],
    ["Cláusula 5. A fiscalização será feita pela equipe técnica.", "Cláusula 6. Este contrato vale por 12 meses."],
]
VERSAO_2 = [
    ["CONTRATO DE PRESTAÇÃO DE SERVIÇOS", "Cláusula 1. O prazo de entrega é de 45 dias corridos.",
     "Cláusula 2. O valor total é de R$ 10.000,00.", "Cláusula 4. Os pagamentos serão mensais."],
    ["Cláusula 5. A fiscalização será feita pela equipe técnica.", "Cláusula 6. Este contrato vale por 12 meses.",
     "Cláusula 7. Fica eleito o foro da capital."],
]


def criar(caminho: Path, paginas: list[list[str]]) -> Path:
    doc = pymupdf.open()
    for linhas in paginas:
        pagina = doc.new_page(width=595, height=842)
        y = 90
        for linha in linhas:
            pagina.insert_text((60, y), linha, fontsize=12)
            y += 24
    doc.save(caminho)
    return caminho


def processar(app, vezes=10):
    for _ in range(vezes):
        app.processEvents()


def esperar(janela, app, limite=60.0) -> None:
    inicio = time.time()
    while janela._comparacao_trabalho is not None or janela._timer_comparacao.isActive():
        app.processEvents()
        time.sleep(0.02)
        if time.time() - inicio > limite:
            raise TimeoutError("a comparação demorou demais")
    processar(app)


def principal() -> None:
    registro.configurar()
    for formato in (QSettings.Format.NativeFormat, QSettings.Format.IniFormat):
        QSettings.setPath(formato, QSettings.Scope.UserScope, str(saida / "config"))
    app = QApplication.instance() or QApplication([])

    import leitor.janela as modulo_janela
    from leitor.janela import Janela

    v1 = criar(saida / "contrato v1.pdf", VERSAO_1)
    v2 = criar(saida / "contrato v2.pdf", VERSAO_2)
    janela = Janela()
    janela.resize(1400, 900)
    janela.show()
    processar(app)

    # 1) comparar com um arquivo
    janela.abrir(v1)
    processar(app)
    aba_v1 = janela.aba
    modulo_janela.QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(v2), ""))
    janela.comparar_versoes()
    esperar(janela, app)
    comparacao = aba_v1.comparacao
    assert comparacao is not None
    lista = [(d.tipo, d.texto_aqui, d.texto_outro, d.pagina) for d in comparacao.resultado.diferencas]
    print("diferenças:", lista)
    assert lista == [
        (MUDOU, "30 dias úteis.", "45 dias corridos.", 0),
        (SO_AQUI, "Cláusula 3. A multa por atraso é de 2% ao mês.", "", 0),
        (SO_NO_OUTRO, "", "Cláusula 7. Fica eleito o foro da capital.", 1),
    ]
    painel = janela.painel_diferencas
    assert painel.isVisible() and "3 diferença(s)" in painel.resumo.text()
    assert comparacao.atual == 0 and painel.posicao.text() == "1 de 3"
    v = janela.visualizador
    assert len(v.realces(0)) == 2 and len(v.realces(1)) == 1
    assert [r[2] for r in v.realces(0)][0] == True  # noqa: E712 - a atual tem contorno
    janela.grab().save(str(saida / "1_diferencas.png"))

    # 2) próxima: vai para a página 2 (o que falta aqui)
    painel.passo(+1)
    painel.passo(+1)
    processar(app)
    assert comparacao.atual == 2 and v.pagina_atual == 1 and painel.posicao.text() == "3 de 3"
    janela.grab().save(str(saida / "2_so_no_outro.png"))

    # 3) exportar a lista
    relatorio = saida / "diferencas.md"
    modulo_janela.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(relatorio), ""))
    janela.exportar_comparacao()
    texto = relatorio.read_text(encoding="utf-8")
    assert "# Comparação: “contrato v1.pdf” × “contrato v2.pdf”" in texto and "Fica eleito o foro" in texto

    # 4) ver no outro arquivo: abre a v2 numa aba, com as diferenças vistas do lado dela
    janela.ver_no_outro(1)
    processar(app)
    aba_v2 = janela.aba
    assert aba_v2 is not aba_v1 and janela.documento.nome == "contrato v2.pdf"
    inversa = aba_v2.comparacao
    assert inversa is not None and inversa.atual == 1 and inversa.aba_outra is aba_v1
    assert [d.tipo for d in inversa.resultado.diferencas] == [MUDOU, SO_NO_OUTRO, SO_AQUI]
    assert "“contrato v2.pdf” comparado com “contrato v1.pdf”" == painel.titulo.text()
    janela.grab().save(str(saida / "3_visto_do_outro.png"))
    janela._mudar_para(aba_v1)
    processar(app)
    assert painel.comparacao is comparacao and "v1.pdf” comparado" in painel.titulo.text()

    # 5) o documento muda: a comparação se refaz sozinha (em segundo plano)
    janela.excluir([1])
    processar(app)
    esperar(janela, app)
    novo = aba_v1.comparacao
    assert novo is not comparacao and novo.versao == aba_v1.documento.versao_paginas
    tipos = [d.tipo for d in novo.resultado.diferencas]
    print("depois de excluir a página 2:", tipos)
    assert tipos == [MUDOU, SO_AQUI, SO_NO_OUTRO] and "Cláusula 5" in novo.resultado.diferencas[2].texto_outro

    # 6) comparar as mudanças ainda não salvas com o arquivo salvo
    modulo_janela.QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(v1), ""))
    modulo_janela.QInputDialog.getItem = staticmethod(lambda *a, **k: (a[3][-1], True))  # "Outro arquivo..."
    janela.comparar_versoes()
    esperar(janela, app)
    salva = aba_v1.comparacao
    print("com a versão salva:", salva.nome_outro, [d.tipo for d in salva.resultado.diferencas])
    assert salva.nome_outro == "contrato v1.pdf (versão salva)"
    assert [d.tipo for d in salva.resultado.diferencas] == [SO_NO_OUTRO]

    # 7) comparar com o documento de outra aba (menu da aba)
    janela.comparar_versoes(aba_v2)
    esperar(janela, app)
    assert aba_v1.comparacao.aba_outra is aba_v2 and aba_v1.comparacao.nome_outro == "contrato v2.pdf"

    # 8) fechar a comparação: tira as marcas
    janela.fechar_comparacao()
    processar(app)
    assert aba_v1.comparacao is None and not janela.visualizador.realces(0) and painel.vazio.isVisible()
    janela.documento.desfazer()
    janela._apos_mudanca()
    for aba in list(janela.abas()):
        janela._fechar_aba(aba)
    processar(app)
    assert not janela.documento.aberto
    print("OK, sem erros.")


if __name__ == "__main__":
    try:
        principal()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
