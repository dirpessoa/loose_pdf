"""Ler em voz alta: o texto em frases, com o lugar de cada uma na página."""
import sys
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from leitor import leitura  # noqa: E402


def _pagina(doc: pymupdf.Document, linhas: list[str], y: float = 90, espaco: float = 18) -> pymupdf.Page:
    pagina = doc.new_page(width=595, height=842)
    for linha in linhas:
        pagina.insert_text((60, y), linha, fontsize=11)
        y += espaco
    return pagina


def test_divide_em_frases_sem_cortar_abreviacoes():
    doc = pymupdf.open()
    pagina = _pagina(doc, ["O Sr. Silva assinou o contrato em 3 de abril. O art. 5 trata dos prazos.",
                           "Quanto custa? Custa R$ 10,50 por mês! Veja a pág. 3 do anexo."])
    frases = [f.texto for f in leitura.frases_da_pagina(pagina, 0)]
    assert frases == ["O Sr. Silva assinou o contrato em 3 de abril.", "O art. 5 trata dos prazos.",
                      "Quanto custa?", "Custa R$ 10,50 por mês!", "Veja a pág. 3 do anexo."]


def test_junta_palavra_quebrada_e_marca_cada_linha():
    doc = pymupdf.open()
    pagina = _pagina(doc, ["A fiscalização acompanhará a execu-", "ção dos serviços com atenção."])
    frases = leitura.frases_da_pagina(pagina, 0)
    assert [f.texto for f in frases] == ["A fiscalização acompanhará a execução dos serviços com atenção."]
    marcas = frases[0].marcas
    assert len(marcas) == 2 and all(p == 0 for p, _ in marcas)  # um retângulo em cada linha
    assert marcas[0][1].y1 < marcas[1][1].y0 + 5


def test_comeca_do_ponto_e_le_so_a_selecao():
    doc = pymupdf.open()
    pagina = _pagina(doc, ["Primeira frase da página.", "Segunda frase da página.", "Terceira frase da página."],
                     espaco=40)
    y_segunda = pagina.search_for("Segunda")[0].y0 - 2
    assert [f.texto for f in leitura.frases_da_pagina(pagina, 0, y_segunda)] == [
        "Segunda frase da página.", "Terceira frase da página."]
    escolhido = pagina.search_for("frase da página.")[2]  # só o fim da terceira linha
    assert [f.texto for f in leitura.frases_da_pagina(pagina, 0, areas=[escolhido])] == ["frase da página."]


def test_paragrafo_comprido_e_dividido():
    doc = pymupdf.open()
    palavras = [f"p{n}," if n % 10 == 9 else f"p{n}" for n in range(130)]
    linhas = [" ".join(palavras[i:i + 10]) for i in range(0, 130, 10)]
    pagina = _pagina(doc, linhas, espaco=14)
    frases = leitura.frases_da_pagina(pagina, 0)
    assert len(frases) >= 2 and all(len(f.texto.split()) <= leitura.LIMITE_DURO for f in frases)
    assert " ".join(f.texto for f in frases).split() == palavras


def test_leitura_avanca_pelas_paginas_e_pula_as_sem_texto():
    doc = pymupdf.open()
    _pagina(doc, ["Página um, primeira frase. Página um, segunda frase."])
    doc.new_page(width=595, height=842)  # sem texto (escaneada?)
    _pagina(doc, ["Página três."])
    lendo = leitura.Leitura(doc, 0)
    assert lendo.frase(0).texto == "Página um, primeira frase." and len(lendo.frases) == 2  # só a 1ª página lida
    assert lendo.frase(2).texto == "Página três." and lendo.frase(2).pagina == 2
    assert lendo.frase(3) is None and lendo.sem_texto == [1]


def test_leitura_so_da_selecao_nao_passa_da_pagina():
    doc = pymupdf.open()
    _pagina(doc, ["Texto escolhido aqui."])
    _pagina(doc, ["Outra página."])
    area = doc[0].search_for("escolhido aqui.")[0]
    lendo = leitura.Leitura(doc, 0, areas=[area])
    assert lendo.frase(0).texto == "escolhido aqui." and lendo.frase(1) is None
