"""Teste de fumaça da busca inteligente na janela (sem tela: QT_QPA_PLATFORM=offscreen).

Uso: python testes/fumaca_busca.py <pasta_de_saida>

Cria um PDF com texto (contrato, ata, edital...) e uma página escaneada,
lê a página escaneada com o OCR, faz buscas exatas, por variações,
sinônimos e significado, muda páginas de lugar e confere que os resultados
acompanham. Grava capturas da janela em PNG.
"""

from __future__ import annotations

import os
import sys
import time
import textwrap
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pymupdf  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

erros: list[str] = []

PAGINAS = [
    ("Contrato de locação de imóvel residencial",
     "O aluguel mensal é de R$ 2.300,00, a ser pago até o dia 5 de cada mês. O atraso no pagamento sujeita "
     "o locatário à multa de 10% sobre o valor devido, além de juros de 1% ao mês. O prazo da locação é de "
     "30 meses, contados da assinatura."),
    ("Cláusulas gerais",
     "A rescisão do contrato antes do término do prazo obriga a parte que der causa ao pagamento de "
     "indenização equivalente a três aluguéis. O contrato poderá ser rescindido de pleno direito em caso "
     "de infração legal ou contratual."),
    ("Edital de concorrência",
     "As propostas deverão ser entregues até as 17 horas da sexta-feira. O prazo de entrega dos materiais "
     "será de 15 dias corridos. A empresa vencedora que descumprir as obrigações ficará sujeita a sanção "
     "pecuniária de cinco por cento do valor do contrato."),
    ("Dicas de jardinagem",
     "As roseiras devem ser podadas no fim do inverno. Regue as plantas de manhã cedo ou no fim da tarde. "
     "Plantas suculentas precisam de pouca água e de muita luz direta."),
]
ESCANEADA = [
    "Ata da assembleia de condôminos",
    "A próxima reunião ficou marcada para junho,",
    "com eleição do síndico e do conselho fiscal.",
]


def gancho(tipo, valor, rastro):
    import traceback

    erros.append("".join(traceback.format_exception(tipo, valor, rastro)))


def criar_amostra(caminho: Path) -> None:
    doc = pymupdf.open()
    for titulo, texto in PAGINAS:
        p = doc.new_page(width=595, height=842)
        p.insert_text((60, 80), titulo, fontsize=16)
        y = 120
        for linha in textwrap.wrap(texto, 80):
            p.insert_text((60, y), linha, fontsize=11)
            y += 18
    origem = pymupdf.open()
    p = origem.new_page(width=595, height=842)
    y = 90
    for i, linha in enumerate(ESCANEADA):
        p.insert_text((60, y), linha, fontsize=16 if i == 0 else 12)
        y += 34 if i == 0 else 22
    pix = p.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
    nova = doc.new_page(width=595, height=842)
    nova.insert_image(nova.rect, pixmap=pix)
    doc.save(caminho)


def esperar(app, condicao, limite=240.0, texto="espera") -> None:
    inicio = time.time()
    while not condicao():
        app.processEvents()
        time.sleep(0.03)
        if time.time() - inicio > limite:
            raise TimeoutError(f"demorou demais: {texto}")
    for _ in range(5):
        app.processEvents()


def grupos(painel) -> dict[str, list]:
    saida: dict[str, list] = {}
    for r in painel._resultados:
        saida.setdefault(r.grupo, []).append(r)
    return saida


def main() -> int:
    saida = Path(sys.argv[1] if len(sys.argv) > 1 else "saida_fumaca_busca")
    saida.mkdir(parents=True, exist_ok=True)
    amostra = saida / "documento.pdf"
    criar_amostra(amostra)
    os.environ["LOCALAPPDATA"] = str(saida / "appdata")  # memórias isoladas no teste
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
    painel = janela.painel_busca
    v = janela.visualizador

    # 1) a página escaneada só entra na busca depois do OCR
    janela.ocr_ler_paginas([4])
    esperar(app, lambda: janela._trabalho is None, texto="OCR")

    # 2) busca exata + sinônimo ("aluguel" -> "locação"), com a janela pulando para o resultado
    janela.a_busca_inteligente.trigger()
    assert painel.isVisible(), "o painel não abriu"
    painel.campo.setText("aluguel")
    t = time.time()
    painel.buscar()
    esperar(app, lambda: painel._indice is not None and painel._resultados, texto="texto da busca")
    print(f"busca por palavras pronta em {time.time() - t:.1f}s")
    g = grupos(painel)
    print("aluguel:", {k: len(x) for k, x in g.items()}, "| também:", painel._tambem)
    assert len(g.get("exata", [])) == 1 and g["exata"][0].pagina == 0
    assert any("locação" in r.motivo for r in g.get("parecida", [])), "o sinônimo 'locação' não apareceu"
    assert any("aluguéis" in r.trecho for r in g.get("parecida", [])), "a variação 'aluguéis' não apareceu"
    assert v._busca, "a página não ganhou destaques"
    assert v.pagina_atual == 0

    # 3) busca por significado: espera os vetores e procura um assunto sem as palavras exatas
    t = time.time()
    esperar(app, lambda: painel._indice.vetores is not None and painel._trabalho is None, texto="vetores")
    print(f"busca por significado pronta em {time.time() - t:.1f}s ({len(painel._indice.trechos)} trechos)")
    painel.campo.setText("penalidade por atraso")
    painel.buscar()
    app.processEvents()
    g = grupos(painel)
    print("penalidade por atraso:", [(r.grupo, r.pagina + 1, r.motivo) for r in painel._resultados])
    assert g.get("significado"), "a busca por significado não trouxe nada"
    paginas_sig = {r.pagina for r in g["significado"]}
    assert paginas_sig & {0, 2}, "os trechos sobre multa/sanção deveriam aparecer"
    assert 3 not in paginas_sig, "jardinagem não tem nada a ver com penalidade"
    janela.grab().save(str(saida / "1_significado.png"))

    # 4) a página que era só imagem entrou pelo OCR
    painel.campo.setText("reunião")
    painel.buscar()
    app.processEvents()
    g = grupos(painel)
    print("reunião:", [(r.grupo, r.pagina + 1, r.motivo) for r in painel._resultados])
    assert any(r.pagina == 4 for r in g.get("exata", [])), "o texto lido pelo OCR não entrou na busca"
    assert any("assembleia" in r.motivo for r in g.get("parecida", [])), "o sinônimo 'assembleia' não apareceu"

    # 5) navegar pelos resultados
    painel.campo.setText("contrato")
    painel.buscar()
    app.processEvents()
    total = len(painel._resultados)
    painel.passo(+1)
    painel.passo(+1)
    print(f"contrato: {total} resultados; atual = {painel.posicao.text()}")
    assert painel._atual == 2 % total
    janela.grab().save(str(saida / "2_navegacao.png"))

    # 6) mover páginas: a busca se refaz sozinha e acompanha a nova ordem
    painel.campo.setText("aluguel")
    painel.buscar()
    app.processEvents()
    janela._mover([0], 5)  # a página do aluguel vai para o fim
    esperar(app, lambda: painel._indice is not None and painel._resultados and painel._trabalho is None,
            texto="busca refeita")
    g = grupos(painel)
    print("depois de mover:", [(r.grupo, r.pagina + 1) for r in painel._resultados])
    assert g["exata"][0].pagina == 4, "o resultado não acompanhou a página movida"

    # 7) fechar o documento limpa tudo (sem perguntar se quer salvar a mudança de ordem)
    janela._confirmar_descarte = lambda: True
    janela.fechar_documento()
    app.processEvents()
    assert not painel._resultados and painel._indice is None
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
