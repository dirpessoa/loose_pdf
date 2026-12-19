"""Testes dos marcadores, do índice automático e da página de sumário."""

from __future__ import annotations

import sys
from pathlib import Path

import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from docs_exemplo import ESTRUTURA, TITULOS_DO_SITE, criar_livro, criar_pagina_de_site, pagina_esperada  # noqa: E402,E501

from leitor import indice_automatico  # noqa: E402
from leitor import links as mod_links  # noqa: E402
from leitor import sumario as mod_sumario  # noqa: E402
from leitor import marcadores as mod  # noqa: E402
from leitor.documento import Documento, ErroDocumento  # noqa: E402
from leitor.indice_automatico import gerar  # noqa: E402
from leitor.marcadores import Marcador  # noqa: E402


@pytest.fixture
def livro(tmp_path):
    return criar_livro(tmp_path / "livro.pdf")


def simples(lista):
    return [(m.titulo, m.nivel, m.pagina) for m in lista]


def pdf_paginas(caminho, n=5, toc=None):
    doc = pymupdf.open()
    for i in range(n):
        doc.new_page().insert_text((72, 100), f"Página {i + 1}", fontsize=14)
    if toc:
        doc.set_toc(toc)
    doc.save(caminho)
    return caminho


# --------------------------------------------------------------- leitura e gravação


def test_gravar_e_ler_mantem_niveis_pontos_e_estilos():
    doc = pymupdf.open()
    for _ in range(3):
        doc.new_page()
    doc[1].set_rotation(90)  # o ponto vai e volta sem giro, mesmo em página girada
    lista = [
        Marcador("Capítulo 1", 1, 0, (0.0, 100.0), extras={"bold": True, "color": (1.0, 0.0, 0.0)}),
        Marcador("Seção 1.1", 2, 1, (72.0, 150.0)),
        Marcador("Subseção", 3, 1, (72.0, 400.0)),
        Marcador("Capítulo 2", 1, 2, (0.0, 50.0), recolhido=True),
        Marcador("Filho do 2", 2, 2, None),
        Marcador("Site", 1, -1, None, extras={"destino": {"kind": pymupdf.LINK_URI, "uri": "https://exemplo.org"}}),
    ]
    mod.gravar(doc, lista)
    lido = mod.ler(pymupdf.open(stream=doc.tobytes()))
    assert simples(lido) == simples(lista)
    assert lido[1].ponto == pytest.approx((72.0, 150.0), abs=0.05)
    assert lido[2].ponto == pytest.approx((72.0, 400.0), abs=0.05)
    assert lido[0].extras.get("bold") and lido[0].extras.get("color") == pytest.approx((1.0, 0.0, 0.0))
    assert lido[3].recolhido and not lido[0].recolhido
    assert lido[5].externo and lido[5].extras["destino"]["uri"] == "https://exemplo.org"


def test_niveis_invalidos_sao_corrigidos():
    lista = [Marcador("a", 2, 0), Marcador("b", 4, 0), Marcador("c", 1, 0), Marcador("d", 3, 0)]
    assert [m.nivel for m in mod.normalizar_niveis(lista)] == [1, 2, 1, 2]


def test_remover_sobe_os_filhos_ou_leva_o_galho():
    lista = [Marcador("A", 1, 0), Marcador("B", 2, 0), Marcador("C", 3, 0), Marcador("D", 2, 0), Marcador("E", 1, 0)]
    assert [(m.titulo, m.nivel) for m in mod.remover(lista, [1])] == [("A", 1), ("C", 2), ("D", 2), ("E", 1)]
    assert [(m.titulo, m.nivel) for m in mod.remover(lista, [0], levar_filhos=True)] == [("E", 1)]


def test_destinos_com_nome_viram_pagina_e_ponto(tmp_path):
    """PDFs do LaTeX (hyperref) usam destinos com nome; o programa resolve para página e posição."""
    origem = pymupdf.open()
    for _ in range(3):
        origem.new_page()
    origem.set_toc([[1, "Um", 1], [1, "Dois", 3]])
    # troca o destino do segundo marcador por um destino com nome
    xref_raiz = origem.pdf_catalog()
    origem.xref_set_key(xref_raiz, "Dests", f"<</cap2 [{origem[2].xref} 0 R /XYZ 0 700 0]>>")
    item = origem.get_toc(simple=False)[1][3]["xref"]
    origem.xref_set_key(item, "A", "null")
    origem.xref_set_key(item, "Dest", "/cap2")
    doc = pymupdf.open(stream=origem.tobytes())
    lido = mod.ler(doc)
    assert lido[1].pagina == 2 and lido[1].ponto is not None and lido[1].ponto[1] == pytest.approx(842 - 700, abs=1)


# ------------------------------------------------------------------- documento


def test_definir_marcadores_tem_desfazer_e_nao_mexe_nas_paginas(tmp_path):
    d = Documento()
    d.abrir(pdf_paginas(tmp_path / "a.pdf"))
    versao_paginas = d.versao_paginas
    d.definir_marcadores([Marcador("Início", 1, 0, (0.0, 0.0)), Marcador("Meio", 2, 2, (0.0, 300.0))], "Novo marcador")
    assert simples(d.marcadores()) == [("Início", 1, 0), ("Meio", 2, 2)]
    assert d.modificado and d.versao_paginas == versao_paginas  # a tela não precisa redesenhar
    assert d.desfazer() == "Novo marcador" and d.marcadores() == []
    assert d.refazer() == "Novo marcador" and len(d.marcadores()) == 2


def test_excluir_pagina_tira_os_marcadores_dela_e_sobe_os_filhos(tmp_path):
    toc = [[1, "Cap 1", 1], [1, "Cap 2", 2], [2, "Seção 2.1", 3], [2, "Seção 2.2", 4], [1, "Cap 3", 5]]
    d = Documento()
    d.abrir(pdf_paginas(tmp_path / "a.pdf", toc=toc))
    d.excluir([1])  # a página do "Cap 2"
    assert simples(d.marcadores()) == [("Cap 1", 1, 0), ("Seção 2.1", 1, 1), ("Seção 2.2", 1, 2), ("Cap 3", 1, 3)]


def test_marcadores_acompanham_as_paginas_movidas(tmp_path):
    d = Documento()
    d.abrir(pdf_paginas(tmp_path / "a.pdf", toc=[[1, "A", 1], [1, "E", 5]]))
    d.mover([4], 0)
    assert simples(d.marcadores()) == [("A", 1, 1), ("E", 1, 0)]


def test_inserir_e_unir_juntam_os_marcadores(tmp_path):
    principal = pdf_paginas(tmp_path / "principal.pdf", 4, toc=[[1, "Começo", 1], [1, "Fim", 4]])
    anexo = pdf_paginas(tmp_path / "anexo.pdf", 2, toc=[[1, "Anexo I", 1], [1, "Anexo II", 2]])
    d = Documento()
    d.abrir(principal)
    d.inserir_pdf(anexo, 2)
    assert simples(d.marcadores()) == [
        ("Começo", 1, 0), ("anexo", 1, 2), ("Anexo I", 2, 2), ("Anexo II", 2, 3), ("Fim", 1, 5)
    ]
    sem_marcadores = pdf_paginas(tmp_path / "simples.pdf", 1)
    d.novo_unindo([principal, sem_marcadores])
    assert simples(d.marcadores()) == [("principal", 1, 0), ("Começo", 2, 0), ("Fim", 2, 3), ("simples", 1, 4)]


# ------------------------------------------------------------- índice automático


def test_indice_pelo_sumario_impresso(livro):
    propostas, avisos = gerar(pymupdf.open(livro))
    assert not avisos
    sumario = propostas[0]
    assert sumario.metodo == "sumario"
    esperado = [(titulo, nivel, pagina_esperada(inicio)) for nivel, titulo, inicio in ESTRUTURA]
    assert simples(sumario.marcadores) == esperado
    # o marcador aponta para o título na página (não para o topo nem para o cabeçalho)
    introducao = pymupdf.open(livro)[sumario.marcadores[0].pagina].search_for("Introdução")[0]
    assert sumario.marcadores[0].ponto[1] == pytest.approx(introducao.y0 - 6, abs=3)


def test_indice_pelos_titulos_ignora_cabecalho_rodape_e_tabela(livro):
    propostas, _ = gerar(pymupdf.open(livro))
    titulos = next(p for p in propostas if p.metodo == "titulos")
    nomes = [m.titulo for m in titulos.marcadores]
    assert nomes[0] == "Manual de Teste"  # o título da capa
    assert [(t, n) for t, n, _p in simples(titulos.marcadores)[1:]] == [(t, n) for n, t, _i in ESTRUTURA]
    assert not any(n in ("Item", "Prazo", "Valor", "Item Prazo Valor") for n in nomes)
    assert not any("versão 1" in n for n in nomes)


def test_indice_de_pagina_escaneada_usa_o_ocr(tmp_path, monkeypatch):
    from leitor.ocr.cache import CacheOCR, chave_pagina
    from leitor.ocr.resultado import Linha, Palavra, ResultadoPagina

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    doc = pymupdf.open()
    for i in range(3):
        pagina = doc.new_page(width=595, height=842)
        pagina.draw_rect(pymupdf.Rect(40, 40 + i, 300, 80), fill=(0.6, 0.6, 0.6))  # "imagem" diferente

        def linha(texto, x0, y0, largura, altura):
            quad = ((x0, y0), (x0 + largura, y0), (x0 + largura, y0 + altura), (x0, y0 + altura))
            return Linha(texto, quad, 0.99, [Palavra(texto, quad, 0.99)])

        linhas = [linha(f"CAPÍTULO {i + 1}", 60, 80, 220, 30)]
        linhas += [linha("o texto comum da página continua aqui com letras menores " * 1, 60, 140 + 20 * k, 330, 14)
                   for k in range(8)]
        CacheOCR().gravar(chave_pagina(pagina, None), ResultadoPagina(i, 595, 842, linhas))
    propostas, avisos = gerar(doc)
    assert not avisos
    titulos = propostas[0]
    assert [(m.titulo, m.pagina) for m in titulos.marcadores] == [(f"CAPÍTULO {i + 1}", i) for i in range(3)]
    assert "OCR" in titulos.descricao


def test_indice_de_pagina_de_site_com_fontes_sem_nome(tmp_path):
    """PDF salvo do navegador (guias do Perplexity): fontes Type3 sem nome e sem marca de negrito."""
    doc = pymupdf.open(criar_pagina_de_site(tmp_path / "site.pdf"))
    fontes = doc.get_page_fonts(0)
    assert fontes and all(f[2] == "Type3" and f[3] == "" for f in fontes)
    marcas = {s["flags"] for b in doc[0].get_text("dict")["blocks"] for l in b.get("lines", []) for s in l["spans"]}
    assert marcas == {0}  # nada diz que é negrito: só o desenho das letras
    propostas, avisos = gerar(doc)
    assert not avisos and len(propostas) == 1
    titulos = [(m.nivel, m.titulo) for m in propostas[0].marcadores]
    # ficam de fora: itens de lista que começam em negrito, frase em negrito, parágrafo em letra
    # maior, citações [1] e a lista de endereços das referências
    assert titulos == TITULOS_DO_SITE


def test_grossura_do_traco_separa_negrito(tmp_path):
    doc = pymupdf.open(criar_pagina_de_site(tmp_path / "site.pdf"))
    pagina = doc[0]
    comum = pagina.search_for("Os pagamentos serão feitos")[0]
    negrito = pagina.search_for("Estudo Técnico Preliminar")[0]
    medida_comum = indice_automatico._espessura(pagina, comum, 10.5)
    medida_negrito = indice_automatico._espessura(pagina, negrito, 10.5)
    assert medida_negrito >= 1.5 * medida_comum
    outra_linha = pagina.search_for("comprovantes exigidos")[0]
    assert indice_automatico._espessura(pagina, outra_linha, 10.5) == pytest.approx(medida_comum, rel=0.15)


def test_titulos_um_pouco_maiores_valem_quando_se_repetem(tmp_path):
    """Títulos 12% maiores, sem negrito: valem porque se repetem; a frase de destaque (uma vez só), não.

    A lista de endereços, longa e em letra menor, não pode passar pelo texto comum.
    """
    doc = pymupdf.open()
    pagina = doc.new_page(width=595, height=842)
    frase = "A comissão analisará as propostas segundo os critérios definidos neste edital de compras"
    y = 60

    def linha(texto, tamanho=10.5, passo=16):
        nonlocal y
        pagina.insert_text((60, y), texto, fontname="tiro", fontsize=tamanho)
        y += passo

    linha("Leia com atenção as orientações abaixo", 11.4, 30)  # destaque: aparece uma vez
    for secao in ("Planejamento da Compra", "Execução do Contrato", "Encerramento do Processo"):
        y += 12
        linha(secao, 11.8, 24)
        for _ in range(4):
            linha(frase)
        y += 10
    for k in range(60):  # referências: muitos caracteres, poucas palavras
        if y > 800:
            pagina = doc.new_page(width=595, height=842)
            y = 60
        linha(f"{k + 1}. https://www.exemplo.gov.br/compras/guia-de-boas-praticas-numero-{k + 1}/", 9, 12)
    propostas, _ = gerar(doc)
    assert [m.titulo for m in propostas[0].marcadores] == [
        "Planejamento da Compra", "Execução do Contrato", "Encerramento do Processo"]


def test_paginas_sem_texto_viram_aviso(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    doc = pymupdf.open()
    doc.new_page().draw_rect(pymupdf.Rect(10, 10, 100, 100), fill=(0, 0, 0))
    propostas, avisos = gerar(doc)
    assert propostas == [] and "OCR" in avisos[0]


# ------------------------------------------------------------- página de sumário


def test_inserir_sumario_com_links(livro, tmp_path):
    d = Documento()
    d.abrir(livro)
    propostas, _ = gerar(d.doc)
    d.definir_marcadores(propostas[0].marcadores, "Índice automático")
    total = d.num_paginas
    quantas = d.inserir_sumario(0)
    assert quantas == 1 and d.num_paginas == total + 1
    texto = d.doc[0].get_text()
    assert "Sumário" in texto and "Rescisão do contrato" in texto
    marcadores = d.marcadores()
    assert (marcadores[0].titulo, marcadores[0].pagina) == ("Sumário", 0)
    assert marcadores[1].pagina == pagina_esperada(0) + 1  # o resto foi uma página para a frente
    destino = tmp_path / "salvo.pdf"
    d.salvar(destino)
    salvo = pymupdf.open(destino)
    links = salvo[0].get_links()
    assert len(links) == len(ESTRUTURA)
    assert [l["page"] for l in links] == [pagina_esperada(inicio) + 1 for _n, _t, inicio in ESTRUTURA]
    assert d.desfazer() == "Inserir sumário" and d.num_paginas == total


def _livro_com_indice(livro) -> Documento:
    d = Documento()
    d.abrir(livro)
    propostas, _ = gerar(d.doc)
    d.definir_marcadores(propostas[0].marcadores, "Índice automático")
    return d


def test_links_do_sumario_levam_ao_titulo(livro):
    d = _livro_com_indice(livro)
    d.inserir_sumario(0)
    links = d.links(0)
    assert len(links) == len(ESTRUTURA) and all(l.interno for l in links)
    # o link do "2 Condições gerais" leva à página certa, logo acima do título
    alvo = next(l for l, (_n, t, _i) in zip(links, ESTRUTURA) if t == "2 Condições gerais")
    assert alvo.pagina == pagina_esperada(2) + 1
    titulo = d.doc[alvo.pagina].search_for("Condições gerais")[0]
    assert alvo.ponto[1] == pytest.approx(titulo.y0 - 6, abs=3)
    # o ponto do clique acha o link (na página como aparece)
    centro = ((alvo.area.x0 + alvo.area.x1) / 2, (alvo.area.y0 + alvo.area.y1) / 2)
    assert mod_links.link_em(links, *centro) is alvo
    assert mod_links.link_em(links, 5, 5) is None


def test_links_em_pagina_girada_e_links_para_fora(tmp_path):
    doc = pymupdf.open()
    for _ in range(2):
        doc.new_page(width=300, height=200)
    doc[0].insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(10, 20, 110, 40), "page": 1,
                        "to": pymupdf.Point(50, 60)})
    doc[0].insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(10, 60, 110, 80),
                        "uri": "https://exemplo.gov.br/a?b=1"})
    doc[0].insert_link({"kind": pymupdf.LINK_LAUNCH, "from": pymupdf.Rect(10, 100, 110, 120), "file": "calc.exe"})
    doc[1].set_rotation(90)  # o destino fica numa página girada
    caminho = tmp_path / "links.pdf"
    doc.save(caminho)
    d = Documento()
    d.abrir(caminho)
    interno, site, programa = sorted(d.links(0), key=lambda l: l.area.y0)
    assert interno.interno and interno.pagina == 1
    assert interno.ponto == pytest.approx((50, 60), abs=0.5)  # sem giro, como o resto do programa
    assert (site.interno, site.tipo, site.endereco) == (False, mod_links.SITE, "https://exemplo.gov.br/a?b=1")
    assert (programa.interno, programa.tipo, programa.endereco) == (False, mod_links.ARQUIVO, "calc.exe")
    assert "não é aberto" in site.descricao()


def test_excluir_e_trocar_o_sumario(livro):
    d = _livro_com_indice(livro)
    total = d.num_paginas
    with pytest.raises(ErroDocumento):
        d.excluir_sumario()  # ainda não há sumário feito pelo programa (o do livro é impresso)
    assert d.paginas_de_sumario() == []
    d.inserir_sumario(1)
    assert d.paginas_de_sumario() == [1] and d.e_pagina_de_sumario(1) and not d.e_pagina_de_sumario(0)
    # trocar: o novo fica no lugar do antigo, num passo só do desfazer
    d.inserir_sumario(1, "Sumário", True)
    assert d.paginas_de_sumario() == [1] and d.num_paginas == total + 1
    assert d.descricao_desfazer == "Trocar sumário"
    assert [m.titulo for m in d.marcadores()].count("Sumário") == 1
    # excluir: as páginas e o marcador do sumário saem; o resto fica
    assert d.excluir_sumario() == 1
    assert d.num_paginas == total and d.paginas_de_sumario() == []
    assert "Sumário" not in [m.titulo for m in d.marcadores()]
    assert [(m.titulo, m.pagina) for m in d.marcadores()] == [(t, pagina_esperada(i)) for _n, t, i in ESTRUTURA]
    assert d.desfazer() == "Excluir sumário" and d.paginas_de_sumario() == [1]


def test_sumario_das_versoes_anteriores_e_reconhecido(livro, tmp_path):
    d = _livro_com_indice(livro)
    d.inserir_sumario(0)
    d.doc.xref_set_key(d.doc.page_xref(0), mod_sumario.MARCA, "null")  # como nas versões 0.4.0 e 0.4.1
    caminho = tmp_path / "antigo.pdf"
    d.salvar(caminho)
    antigo = pymupdf.open(caminho)
    assert antigo.xref_get_key(antigo.page_xref(0), mod_sumario.MARCA)[0] == "null"
    assert mod_sumario.paginas(antigo) == [0]  # o sumário impresso do livro (sem links) não conta


def test_sumario_sem_marcadores_avisa(tmp_path):
    from leitor.documento import ErroDocumento

    d = Documento()
    d.abrir(pdf_paginas(tmp_path / "a.pdf"))
    with pytest.raises(ErroDocumento):
        d.inserir_sumario(0)
