"""Testes das operações do documento (rodam sem abrir janela)."""

from pathlib import Path

import pymupdf
import pytest

from leitor import selecao
from leitor.documento import Documento, ErroDocumento, SenhaNecessaria
from leitor.intervalos import IntervaloInvalido, descrever, grupos_a_cada, ler_intervalos


def criar_pdf(caminho: Path, paginas: int, prefixo: str = "Pagina") -> Path:
    doc = pymupdf.open()
    for i in range(paginas):
        pagina = doc.new_page(width=595, height=842)
        pagina.insert_text((72, 100), f"{prefixo} {i + 1}", fontsize=16)
        pagina.insert_text((72, 140), "Clausula de rescisao do contrato de servicos.", fontsize=12)
        pagina.insert_text((72, 160), "Segunda linha para testar a selecao de texto.", fontsize=12)
    doc.save(caminho)
    doc.close()
    return caminho


def textos(d: Documento) -> list[str]:
    return [d.pagina(i).get_text().split("\n")[0] for i in range(d.num_paginas)]


@pytest.fixture
def doc5(tmp_path):
    d = Documento()
    d.abrir(criar_pdf(tmp_path / "cinco.pdf", 5))
    return d


def test_abrir_e_estado_inicial(doc5):
    assert doc5.num_paginas == 5
    assert not doc5.modificado
    assert not doc5.pode_desfazer


def test_arquivo_invalido(tmp_path):
    ruim = tmp_path / "ruim.pdf"
    ruim.write_bytes(b"isto nao e um pdf")
    with pytest.raises(ErroDocumento):
        Documento().abrir(ruim)


def test_girar_desfazer_refazer(doc5):
    doc5.girar([1, 3], 90)
    assert doc5.pagina(1).rotation == 90 and doc5.pagina(3).rotation == 90
    assert doc5.modificado
    assert doc5.desfazer() == "Girar 2 páginas"
    assert doc5.pagina(1).rotation == 0
    assert not doc5.modificado  # voltou ao estado salvo
    doc5.refazer()
    assert doc5.pagina(3).rotation == 90
    doc5.girar([3], -90)
    assert doc5.pagina(3).rotation == 0


def test_excluir(doc5):
    doc5.excluir([0, 4])
    assert textos(doc5) == ["Pagina 2", "Pagina 3", "Pagina 4"]
    with pytest.raises(ErroDocumento):
        doc5.excluir([0, 1, 2])
    doc5.desfazer()
    assert doc5.num_paginas == 5


def test_mover_e_reordenar(doc5):
    novas = doc5.mover([0, 1], 4)  # páginas 1 e 2 para antes da 5
    assert textos(doc5) == ["Pagina 3", "Pagina 4", "Pagina 1", "Pagina 2", "Pagina 5"]
    assert novas == [2, 3]
    doc5.mover([4], 0)
    assert textos(doc5)[0] == "Pagina 5"
    doc5.reordenar([4, 3, 2, 1, 0])
    assert textos(doc5)[0] == "Pagina 2"
    with pytest.raises(ErroDocumento):
        doc5.reordenar([0, 0, 1, 2, 3])


def test_inserir_pdf(tmp_path, doc5):
    outro = criar_pdf(tmp_path / "outro.pdf", 2, prefixo="Anexo")
    inicio, qtd = doc5.inserir_pdf(outro, 1)
    assert (inicio, qtd) == (1, 2)
    assert textos(doc5)[:4] == ["Pagina 1", "Anexo 1", "Anexo 2", "Pagina 2"]
    doc5.inserir_pdf(outro)  # no fim
    assert textos(doc5)[-1] == "Anexo 2"
    assert doc5.num_paginas == 9


def test_extrair_e_separar(tmp_path, doc5):
    destino = doc5.extrair([1, 2, 4], tmp_path / "extraido.pdf")
    d = Documento()
    d.abrir(destino)
    assert textos(d) == ["Pagina 2", "Pagina 3", "Pagina 5"]
    assert doc5.num_paginas == 5 and not doc5.modificado

    arquivos = doc5.separar(grupos_a_cada(5, 2), tmp_path, "cinco")
    assert [a.name for a in arquivos] == ["cinco - parte 01.pdf", "cinco - parte 02.pdf", "cinco - parte 03.pdf"]
    ultimo = Documento()
    ultimo.abrir(arquivos[-1])
    assert textos(ultimo) == ["Pagina 5"]


def test_unir(tmp_path):
    a = criar_pdf(tmp_path / "a.pdf", 2, "A")
    b = criar_pdf(tmp_path / "b.pdf", 1, "B")
    d = Documento()
    d.novo_unindo([b, a])
    assert textos(d) == ["B 1", "A 1", "A 2"]
    assert d.modificado and d.caminho is None
    destino = d.salvar(tmp_path / "unido.pdf")
    assert destino.exists() and not d.modificado


def test_destacar_nota_editar_excluir(doc5):
    palavras = doc5.palavras(0)
    sel = [p for p in palavras if p[4] in ("rescisao", "do")]
    xref = doc5.destacar(0, selecao.retangulos_por_linha(sel))
    nota = doc5.adicionar_nota(0, pymupdf.Point(300, 300), "Conferir com o jurídico")
    anot = {a["xref"]: a for a in doc5.anotacoes(0)}
    assert anot[xref]["tipo"] == "Highlight"
    assert anot[nota]["texto"] == "Conferir com o jurídico"
    # o ícone da nota fica centrado no ponto
    assert anot[nota]["rect"].contains(pymupdf.Point(300, 300))
    doc5.editar_nota(0, nota, "Texto novo")
    assert {a["xref"]: a for a in doc5.anotacoes(0)}[nota]["texto"] == "Texto novo"
    doc5.excluir_anotacao(0, xref)
    assert [a["tipo"] for a in doc5.anotacoes(0)] == ["Text"]
    doc5.desfazer()
    assert len(doc5.anotacoes(0)) == 2


def test_destacar_em_pagina_girada(doc5):
    doc5.girar([2], 90)
    palavras = doc5.palavras(2)
    alvo = [p for p in palavras if p[4] == "rescisao"]
    doc5.destacar(2, selecao.retangulos_por_linha(alvo))
    anot = doc5.anotacoes(2)[0]
    # o destaque cobre a palavra (coordenadas sem rotação)
    assert anot["rect"].intersects(pymupdf.Rect(alvo[0][:4]))
    # a nota fica centrada no ponto também em páginas giradas
    for graus in (90, 90, 90):
        doc5.girar([2], graus)
        xref = doc5.adicionar_nota(2, pymupdf.Point(200, 400), "n")
        rect = {a["xref"]: a for a in doc5.anotacoes(2)}[xref]["rect"]
        assert rect.contains(pymupdf.Point(200, 400)), (doc5.pagina(2).rotation, rect)


def test_salvar_por_cima_e_reabrir(tmp_path):
    caminho = criar_pdf(tmp_path / "s.pdf", 3)
    d = Documento()
    d.abrir(caminho)
    d.girar([0], 180)
    d.adicionar_nota(1, pymupdf.Point(100, 100), "nota")
    d.salvar()
    assert not d.modificado
    assert not list(tmp_path.glob(".~salvando-*"))  # sem temporários sobrando
    r = Documento()
    r.abrir(caminho)
    assert r.pagina(0).rotation == 180
    assert r.anotacoes(1)[0]["texto"] == "nota"


def test_pdf_com_senha(tmp_path):
    caminho = tmp_path / "senha.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "segredo")
    doc.save(caminho, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="abc", owner_pw="abc")
    d = Documento()
    with pytest.raises(SenhaNecessaria):
        d.abrir(caminho)
    with pytest.raises(SenhaNecessaria):
        d.abrir(caminho, senha="errada")
    d.abrir(caminho, senha="abc")
    d.girar([0], 90)
    d.desfazer()
    d.refazer()
    d.salvar()
    # continua protegido pela mesma senha
    with pytest.raises(SenhaNecessaria):
        Documento().abrir(caminho)
    r = Documento()
    r.abrir(caminho, senha="abc")
    assert r.pagina(0).rotation == 90


def test_busca(doc5):
    achados = doc5.buscar("RESCISAO")
    assert len(achados) == 5 and achados[0][0] == 0
    assert doc5.buscar("   ") == []


def test_selecao_de_texto(doc5):
    palavras = doc5.palavras(0)
    inicio = pymupdf.Point(palavras[2][0] + 1, palavras[2][1] + 2)  # "Clausula"
    fim = pymupdf.Point(palavras[-1][2] - 1, palavras[-1][3] - 2)  # última palavra
    escolhidas = selecao.palavras_entre(palavras, fim, inicio)  # ordem invertida também funciona
    assert selecao.texto(escolhidas).startswith("Clausula de rescisao")
    assert "\n" in selecao.texto(escolhidas)
    assert len(selecao.retangulos_por_linha(escolhidas)) == 2


def test_intervalos():
    assert ler_intervalos("1-3, 5; 8-", 10) == [[0, 1, 2], [4], [7, 8, 9]]
    assert ler_intervalos("-2", 4) == [[0, 1]]
    with pytest.raises(IntervaloInvalido):
        ler_intervalos("3-1", 5)
    with pytest.raises(IntervaloInvalido):
        ler_intervalos("1-20", 5)
    with pytest.raises(IntervaloInvalido):
        ler_intervalos("abc", 5)
    assert grupos_a_cada(5, 2) == [[0, 1], [2, 3], [4]]
    assert descrever([0, 1, 2, 5, 7, 8]) == "1-3, 6, 8-9"
