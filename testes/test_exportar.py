"""Exportar: cópia menor, páginas como imagem e o texto em Markdown."""
import sys
from pathlib import Path

import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from docs_exemplo import criar_livro  # noqa: E402
from leitor import exportar  # noqa: E402
from leitor.documento import Documento, ErroDocumento  # noqa: E402
from leitor.marcadores import Marcador  # noqa: E402


def criar_escaneado(caminho: Path, paginas: int = 2) -> Path:
    """Páginas que são só uma foto grande (como um documento escaneado a 300 dpi)."""
    import random

    aleatorio = random.Random(7)
    claros = bytes(200 + (i % 24) for i in range(256))  # papel claro com um pouco de "ruído"
    doc = pymupdf.open()
    largura, altura = 1240, 1754  # A4 a 150 dpi, guardado sem perda (grande)
    for k in range(paginas):
        amostras = aleatorio.randbytes(largura * altura * 3).translate(claros)
        imagem = pymupdf.Pixmap(pymupdf.csRGB, largura, altura, amostras, False)
        pagina = doc.new_page(width=595, height=842)
        pagina.insert_image(pagina.rect, pixmap=imagem)
        pagina.insert_text((60, 80), f"Página escaneada {k + 1}", fontsize=14)
    doc.save(caminho, deflate=True)
    return caminho


# ----------------------------------------------------------------- cópia menor


def test_copia_menor_diminui_sem_mudar_o_documento(tmp_path):
    doc = Documento()
    doc.abrir(criar_escaneado(tmp_path / "escaneado.pdf"))
    dados, antes, depois = doc.copia_menor("menor")
    assert antes == (tmp_path / "escaneado.pdf").stat().st_size
    assert depois == len(dados) and depois < antes * 0.7
    copia = pymupdf.open(stream=dados, filetype="pdf")
    assert copia.page_count == 2 and "Página escaneada 2" in copia[1].get_text()
    assert not doc.modificado and not doc.pode_desfazer  # o documento aberto não mudou


def test_copia_menor_mantem_a_senha(tmp_path):
    doc = Documento()
    doc.abrir(criar_escaneado(tmp_path / "escaneado.pdf", paginas=1))
    doc.salvar(tmp_path / "com_senha.pdf", senha="Segredo#2026")
    dados, _antes, _depois = doc.copia_menor("equilibrado")
    copia = pymupdf.open(stream=dados, filetype="pdf")
    assert copia.needs_pass and copia.authenticate("Segredo#2026")


def test_copia_menor_nivel_desconhecido(tmp_path):
    doc = Documento()
    doc.abrir(criar_escaneado(tmp_path / "escaneado.pdf", paginas=1))
    with pytest.raises(ErroDocumento):
        doc.copia_menor("enorme")


# ------------------------------------------------------- páginas como imagem


def test_imagens_png_e_jpg(tmp_path):
    doc = pymupdf.open(criar_livro(tmp_path / "livro.pdf"))
    pasta = tmp_path / "imagens"
    pasta.mkdir()
    feitos = exportar.imagens(doc, [0, 2], pasta, "livro", "png", 72)
    assert [p.name for p in feitos] == ["livro - página 001.png", "livro - página 003.png"]
    pix = pymupdf.Pixmap(str(feitos[0]))
    assert (pix.width, pix.height) == (595, 842)
    jpgs = exportar.imagens(doc, [1], pasta, "livro", "jpg", 144)
    assert jpgs[0].name == "livro - página 002.jpg" and jpgs[0].read_bytes()[:2] == b"\xff\xd8"
    assert pymupdf.Pixmap(str(jpgs[0])).width == 1190


def test_imagens_cancelar(tmp_path):
    doc = pymupdf.open(criar_livro(tmp_path / "livro.pdf"))
    feitas = []
    with pytest.raises(exportar.ExportacaoCancelada):
        exportar.imagens(doc, list(range(doc.page_count)), tmp_path, "livro", "png", 50,
                         progresso=lambda k, total: feitas.append(k), cancelado=lambda: len(feitas) >= 2)
    assert len(feitas) == 2


# ------------------------------------------------------------ texto (Markdown)


def test_markdown_sem_marcadores_por_pagina(tmp_path):
    doc = pymupdf.open()
    pagina = doc.new_page(width=595, height=842)
    pagina.insert_text((60, 100), "Primeiro parágrafo com uma pala-\nvra quebrada no fim da linha.", fontsize=11)
    pagina.insert_text((60, 300), "Segundo parágrafo.", fontsize=11)
    doc.new_page(width=595, height=842)  # sem texto (e sem OCR)
    texto = exportar.markdown(doc, "relatorio.pdf", [0, 1])
    assert texto.startswith("# relatorio\n")
    assert "## Página 1\n\nPrimeiro parágrafo com uma palavra quebrada no fim da linha.\n\nSegundo parágrafo." in texto
    assert "## Página 2\n\n*(Página sem texto." in texto


def test_markdown_com_marcadores_vira_titulos(tmp_path):
    doc = pymupdf.open(criar_livro(tmp_path / "livro.pdf"))
    marcadores = []
    for indice in range(doc.page_count):
        for nivel, titulo in ((1, "2 Condições gerais"), (2, "2.1 Prazos de entrega"), (2, "2.2 Pagamentos")):
            achado = doc[indice].search_for(titulo)
            if achado and indice > 1:  # a página 2 é o sumário impresso
                marcadores.append(Marcador(titulo, nivel, indice, (achado[0].x0, achado[0].y0)))
    assert len(marcadores) == 3
    paginas = [m.pagina for m in marcadores]
    texto = exportar.markdown(doc, "livro.pdf", sorted(set(paginas)), marcadores)
    assert "## 2 Condições gerais" in texto and "### 2.1 Prazos de entrega" in texto
    assert "### 2.2 Pagamentos" in texto and "## Página" not in texto
    assert texto.count("Prazos de entrega") == 1  # o título não se repete como parágrafo
    # o título vem antes do texto da seção
    assert texto.index("### 2.1 Prazos de entrega") < texto.index("O contratado deverá", texto.index("### 2.1"))


# ------------------------------------- Markdown com imagens descritas pelo OCR inteligente


def _png(largura: int, altura: int, cor=(235, 240, 250), texto: str = "") -> bytes:
    """Uma imagem simples (como um print de tela), em PNG."""
    from PIL import Image, ImageDraw

    imagem = Image.new("RGB", (largura, altura), cor)
    if texto:
        ImageDraw.Draw(imagem).text((10, 10), texto, fill=(0, 0, 0))
    import io

    saida = io.BytesIO()
    imagem.save(saida, format="PNG")
    return saida.getvalue()


def _linha_ocr(texto: str, x0: float, y0: float, altura: float = 10.0):
    from leitor.ocr.resultado import Linha, Palavra

    largura = 6.0 * len(texto) * altura / 10
    quad = ((x0, y0), (x0 + largura, y0), (x0 + largura, y0 + altura), (x0, y0 + altura))
    palavras, x = [], x0
    for palavra in texto.split():
        w = 6.0 * len(palavra) * altura / 10
        palavras.append(Palavra(palavra, ((x, y0), (x + w, y0), (x + w, y0 + altura), (x, y0 + altura)), 0.98))
        x += w + 6.0 * altura / 10
    return Linha(texto, quad, 0.98, palavras)


class OcrFalso:
    """Faz o papel do motor do OCR: devolve um "print de tela" para áreas e um texto para páginas inteiras."""

    def __init__(self):
        self.chamadas = []

    def ler_pagina(self, pagina, area=None, cancelado=None):
        from leitor.ocr.resultado import MarcaCor, ResultadoPagina

        self.chamadas.append((pagina.number, None if area is None else tuple(round(v) for v in area)))
        r = ResultadoPagina(pagina.number, pagina.rect.width, pagina.rect.height)
        if area is None:  # página escaneada
            r.linhas = [_linha_ocr("RELATÓRIO ANUAL", 60, 80, 20), _linha_ocr("Resultado do exercício de 2025.", 60, 130),
                        _linha_ocr("As receitas cresceram em relação ao ano anterior.", 60, 145)]
            return r
        x, y = area.x0 + 10, area.y0 + 10
        r.area = (area.x0, area.y0, area.x1, area.y1)
        r.linhas = [_linha_ocr("Cadastro de Clientes", x, y, 16), _linha_ocr("Nome: João da Silva", x, y + 30),
                    _linha_ocr("CPF: 000.000.000-00", x, y + 45), _linha_ocr("Telefone: (41) 3333-0000", x, y + 60),
                    _linha_ocr("Salvar", x + 150, y + 100)]
        quad = ((x + 140, y + 95), (x + 200, y + 95), (x + 200, y + 115), (x + 140, y + 115))
        r.marcas = [MarcaCor("vermelho", quad, True)]
        return r


def _manual_com_prints(caminho: Path) -> Path:
    doc = pymupdf.open()
    tela = _png(600, 360, texto="Cadastro")
    logotipo = _png(160, 60, cor=(30, 80, 160), texto="LOGO")
    icone = _png(24, 24, cor=(250, 200, 0))
    for k in range(3):
        p = doc.new_page(width=595, height=842)
        p.insert_image(pymupdf.Rect(420, 20, 540, 65), stream=logotipo)  # repete em toda página: decorativo
        if k == 0:
            p.insert_text((60, 110), "Capítulo 1 - Cadastro", fontname="hebo", fontsize=16)
            p.insert_text((60, 140), "Este manual explica o cadastro de clientes.", fontsize=11)
            p.insert_image(pymupdf.Rect(60, 170, 460, 410), stream=tela)
            p.insert_text((60, 440), "Depois de preencher, clique em Salvar.", fontsize=11)
            p.insert_image(pymupdf.Rect(60, 460, 72, 472), stream=icone)  # ícone pequeno: fica de fora
        elif k == 1:
            p.insert_text((60, 110), "Capítulo 2 - Alteração", fontname="hebo", fontsize=16)
            p.insert_text((60, 140), "Para alterar, abra a mesma tela.", fontsize=11)
            p.insert_image(pymupdf.Rect(60, 170, 460, 410), stream=tela)  # a mesma imagem de novo
        else:
            p.insert_image(p.rect, stream=_png(1240, 1754, cor=(248, 248, 246)))  # escaneada (só imagem)
    doc.save(caminho)
    return caminho


def _marcadores(doc):
    marcadores = []
    for indice, nivel, titulo in ((0, 1, "Capítulo 1 - Cadastro"), (1, 1, "Capítulo 2 - Alteração")):
        achado = doc[indice].search_for(titulo)
        marcadores.append(Marcador(titulo, nivel, indice, (achado[0].x0, achado[0].y0)))
    marcadores.append(Marcador("Tela de cadastro", 2, 0, (60, 165)))
    marcadores.append(Marcador("Relatório escaneado", 1, 2, (0, 0)))
    return marcadores


def test_markdown_com_imagens_descritas(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "dados"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "dados"))
    doc = pymupdf.open(_manual_com_prints(tmp_path / "manual.pdf"))
    ocr = OcrFalso()
    opcoes = exportar.OpcoesTexto(descrever_imagens=True, ler_escaneadas=True)
    resumo = exportar.ResumoTexto()
    texto = exportar.markdown(doc, "manual.pdf", [0, 1, 2], _marcadores(doc), opcoes=opcoes, ocr=ocr, resumo=resumo)
    # os marcadores viraram títulos, cada um no seu nível
    assert "## Capítulo 1 - Cadastro" in texto and "### Tela de cadastro" in texto and "## Capítulo 2 - Alteração" in texto
    # a imagem entrou no lugar dela, entre os dois parágrafos, depois do título que aponta para ela
    descricao = texto.index("> **[Imagem 1: print de tela de sistema ou formulário]**")
    assert texto.index("Este manual explica") < texto.index("### Tela de cadastro") < descricao
    assert descricao < texto.index("Depois de preencher")
    trecho = texto[descricao:texto.index("Depois de preencher")]
    assert "> **Cadastro de Clientes**" in trecho  # título de dentro da imagem: negrito, não "#"
    assert "> - Nome: João da Silva\n> - CPF: 000.000.000-00\n> - Telefone: (41) 3333-0000" in trecho  # um campo por linha
    assert "Em destaque: vermelho" in trecho and "Salvar" in trecho
    assert "#" not in trecho.replace("> **[Imagem", "")  # nada de títulos de verdade dentro da descrição
    # a mesma imagem na página 2 não é lida de novo; o logotipo e o ícone ficam de fora
    assert "> **[Imagem 2: a mesma imagem 1]**" in texto and "Imagem 3" not in texto
    assert ocr.chamadas.count((0, (60, 170, 460, 410))) == 1 and not any(a and a[0] == 420 for _, a in ocr.chamadas)
    # a página escaneada entrou com o texto do OCR, sem a linha de "tipo de conteúdo"
    assert "**RELATÓRIO ANUAL**" in texto and "Resultado do exercício de 2025." in texto
    assert "Tipo de conteúdo" not in texto
    assert (resumo.imagens_descritas, resumo.imagens_repetidas, resumo.paginas_ocr, resumo.titulos) == (1, 1, 1, 4)
    # de novo: tudo vem da memória do OCR (nada é lido outra vez)
    ocr2 = OcrFalso()
    assert exportar.markdown(doc, "manual.pdf", [0, 1, 2], _marcadores(doc), opcoes=opcoes, ocr=ocr2) == texto
    assert ocr2.chamadas == []


def test_markdown_sem_marcadores_reconhece_titulos(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "dados"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "dados"))
    doc = pymupdf.open(criar_livro(tmp_path / "livro.pdf"))
    resumo = exportar.ResumoTexto()
    opcoes = exportar.OpcoesTexto(titulos_automaticos=True)
    texto = exportar.markdown(doc, "livro.pdf", list(range(doc.page_count)), [], opcoes=opcoes, resumo=resumo)
    assert resumo.titulos_automaticos and resumo.titulos >= 3
    assert "## 2 Condições gerais" in texto and "### 2.1 Prazos de entrega" in texto
    assert "## Página" not in texto and "*Página 3*" in texto
    # sem pedir, continua como antes: uma seção por página
    simples = exportar.markdown(doc, "livro.pdf", [2, 3], [])
    assert "## Página 3" in simples and "### 2.1" not in simples


def test_markdown_sem_ocr_nao_le_nada_e_avisa(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "dados"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "dados"))
    doc = pymupdf.open(_manual_com_prints(tmp_path / "manual.pdf"))
    ocr = OcrFalso()
    texto = exportar.markdown(doc, "manual.pdf", [0, 2], opcoes=exportar.OpcoesTexto(), ocr=ocr)
    assert ocr.chamadas == [] and "Imagem" not in texto and "*(Página sem texto." in texto


def test_markdown_cancelar_no_meio_do_ocr(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "dados"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "dados"))
    doc = pymupdf.open(_manual_com_prints(tmp_path / "manual.pdf"))
    pedido = []

    class OcrQueCancela(OcrFalso):
        def ler_pagina(self, pagina, area=None, cancelado=None):
            pedido.append(True)
            raise RuntimeError("cancelado pelo usuário")

    with pytest.raises(exportar.ExportacaoCancelada):
        exportar.markdown(doc, "manual.pdf", [0], opcoes=exportar.OpcoesTexto(descrever_imagens=True),
                          ocr=OcrQueCancela(), cancelado=lambda: bool(pedido))


def test_markdown_texto_da_pagina_nunca_vira_html(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((60, 100), "Veja <img src='C:/x.png'> e o resto", fontsize=11)
    texto = exportar.markdown(doc, "a.pdf", [0], [Marcador("Título <b>", 1, 0, (60, 80))])
    assert "\\<img src='C:/x.png'>" in texto and "## Título \\<b>" in texto
