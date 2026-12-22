"""Testes do OCR (motor, camada de texto, interpretação e memória).

Os testes que leem páginas usam os modelos de verdade (pasta "modelos") e
levam alguns segundos cada. Rodam sem janela.
"""

from __future__ import annotations

import shutil
import weakref

import numpy as np
import pymupdf

import pytest

from leitor.documento import Documento
from leitor.ocr import modelos
from leitor.ocr.cache import CacheOCR, chave_pagina
from leitor.ocr.camada_texto import codificar, texto_latin1
from leitor.ocr.deteccao import agrupar_corridas, corridas, retangulo_minimo
from leitor.ocr.imagem import redimensionar
from leitor.ocr.interpretacao import interpretar
from leitor.ocr.resultado import ResultadoPagina

LINHAS = [
    "Ata da reunião de condomínio",
    "Às 19h30 do dia 12 de março, reuniram-se os condôminos no salão de festas.",
    "Foi aprovada a contratação de serviços de pintura por R$ 8.900,00.",
    "A próxima assembleia será em junho, com eleição do síndico e do conselho.",
]


def pagina_escaneada(doc_saida: pymupdf.Document, linhas=LINHAS, giro_conteudo: int = 0, dpi: int = 200) -> None:
    """Acrescenta ao documento uma página que é só a imagem do texto."""
    origem = pymupdf.open()
    p = origem.new_page(width=595, height=842)
    y = 90
    for i, linha in enumerate(linhas):
        p.insert_text((60, y), linha, fontsize=16 if i == 0 else 11)
        y += 34 if i == 0 else 20
    # lista e tabela simples, para a interpretação
    p.insert_text((72, y + 10), "- Item um da pauta;", fontsize=11)
    p.insert_text((72, y + 30), "- Item dois da pauta.", fontsize=11)
    y += 60
    for k, (a, b) in enumerate([("Serviço", "Valor"), ("Pintura", "8.900,00"), ("Limpeza", "1.200,00")]):
        yy = y + k * 22
        for x0, x1, texto in ((60, 260, a), (260, 400, b)):
            p.draw_rect(pymupdf.Rect(x0, yy, x1, yy + 22), color=(0, 0, 0), width=0.8)
            p.insert_text((x0 + 5, yy + 15), texto, fontsize=11)
    pix = p.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    if giro_conteudo:
        img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)
        img = np.ascontiguousarray(np.rot90(img, k=giro_conteudo // 90))
        pix = pymupdf.Pixmap(pymupdf.csGRAY, img.shape[1], img.shape[0], img.tobytes(), False)
    largura, altura = pix.width * 72 / dpi, pix.height * 72 / dpi
    nova = doc_saida.new_page(width=largura, height=altura)
    nova.insert_image(nova.rect, pixmap=pix)


@pytest.fixture(scope="module")
def motor():
    if not modelos.disponiveis():
        pytest.skip("modelos do OCR ausentes")
    from leitor.ocr.motor import MotorOCR

    return MotorOCR(threads=2)


@pytest.fixture(scope="module")
def pdf_escaneado(tmp_path_factory):
    caminho = tmp_path_factory.mktemp("ocr") / "escaneado.pdf"
    doc = pymupdf.open()
    pagina_escaneada(doc)  # página 1: normal
    pagina_escaneada(doc, giro_conteudo=90)  # página 2: imagem deitada
    doc.save(caminho)
    return caminho


@pytest.fixture(scope="module")
def leitura(motor, pdf_escaneado):
    doc = pymupdf.open(pdf_escaneado)
    return motor.ler_pagina(doc[0])


# ------------------------------------------------------------ partes básicas


def test_corridas_e_regioes():
    img = np.zeros((6, 10), bool)
    img[1, 1:4] = True
    img[2, 3:5] = True  # encosta na diagonal: mesma região
    img[4, 7:9] = True  # separada
    linhas, inicio, fim = corridas(img)
    rotulos = agrupar_corridas(linhas, inicio, fim)
    assert len(set(rotulos.tolist())) == 2


def test_retangulo_minimo_inclinado():
    angulo = np.radians(10)
    u = np.array([np.cos(angulo), np.sin(angulo)])
    v = np.array([-u[1], u[0]])
    pontos = np.array([u * a + v * b for a in (0, 100) for b in (0, 20)]) + 50
    caixa = retangulo_minimo(pontos)
    assert abs(caixa.largura - 100) < 1 and abs(caixa.altura - 20) < 1
    assert abs(caixa.angulo - 10) < 0.5


def test_redimensionar_mantem_media():
    img = np.full((40, 100, 3), 200, np.uint8)
    img[10:30, 20:80] = 0
    menor = redimensionar(img, 20, 50)
    maior = redimensionar(img, 80, 200)
    assert menor.shape == (20, 50, 3) and maior.shape == (80, 200, 3)
    assert abs(menor.mean() - img.mean()) < 2 and abs(maior.mean() - img.mean()) < 3


def test_codificacao_da_fonte():
    assert texto_latin1("Ação “aspas” – € • ok") == "Ação “aspas” – € • ok"
    assert texto_latin1("→ ≤") == "-> <="
    assert codificar("ç") == b"\xe7"


def test_modelo_alterado_e_recusado(tmp_path):
    copia = tmp_path / "modelos"
    shutil.copytree(modelos.PASTA_PADRAO, copia)
    dicionario = copia / modelos.ARQUIVOS["dicionario"][0]
    dados = bytearray(dicionario.read_bytes())
    dados[10] ^= 0xFF
    dicionario.write_bytes(bytes(dados))
    with pytest.raises(modelos.ErroModelo):
        modelos.carregar(copia)


# ------------------------------------------------------------------ leitura


def test_le_texto_com_acentos(leitura):
    texto = leitura.texto
    for trecho in ("reunião de condomínio", "condôminos", "R$ 8.900,00", "assembleia", "síndico"):
        assert trecho in texto, trecho
    assert leitura.confianca > 0.9
    assert leitura.giro_texto == 0
    assert all(l.palavras for l in leitura.linhas)


def test_le_pagina_deitada_e_girada(motor, pdf_escaneado):
    doc = pymupdf.open(pdf_escaneado)
    pagina = doc[1]
    pagina.set_rotation(270)  # giro de exibição não pode atrapalhar
    r = motor.ler_pagina(pagina)
    assert r.giro_texto == 90
    assert "reunião de condomínio" in r.texto
    assert r.linhas[0].texto.startswith("Ata da reunião")  # ordem de leitura no sentido do texto


def test_le_so_uma_area(motor, pdf_escaneado):
    doc = pymupdf.open(pdf_escaneado)
    area = pymupdf.Rect(50, 135, 545, 160)  # só a linha do valor
    r = motor.ler_pagina(doc[0], area=area)
    assert r.area is not None
    assert "8.900,00" in r.texto and "Ata da reunião" not in r.texto


def test_interpretacao_acha_titulo_lista_e_tabela(leitura):
    md = interpretar(leitura).markdown()
    assert "## Ata da reunião de condomínio" in md or "### Ata da reunião de condomínio" in md
    assert "- Item um da pauta;" in md
    assert "| Serviço | Valor |" in md and "| Pintura | 8.900,00 |" in md


def test_resultado_vai_e_volta_em_json(leitura):
    copia = ResultadoPagina.de_dict(leitura.para_dict())
    assert copia.texto == leitura.texto
    assert len(copia.segmentos) == len(leitura.segmentos)


# ---------------------------------------------------------- camada de texto


def test_tornar_pesquisavel_desfazer_e_salvar(tmp_path, pdf_escaneado, leitura):
    d = Documento()
    d.abrir(pdf_escaneado)
    assert not d.tem_texto(0)
    palavras = d.tornar_pesquisavel({0: leitura})
    assert palavras >= 40
    assert d.tem_texto(0)
    assert d.buscar("condôminos") and d.buscar("R$ 8.900,00")
    # cada linha do OCR sai como uma linha só ao extrair o texto
    pagina = d.pagina(0)
    extraidas = [
        "".join(s["text"] for s in linha["spans"]).strip()
        for bloco in pagina.get_text("dict")["blocks"]
        for linha in bloco.get("lines", [])
    ]
    assert len(extraidas) == len(leitura.linhas)
    assert "Às 19h30 do dia 12 de março, reuniram-se os condôminos no salão de festas." in extraidas
    # a aparência não muda (texto invisível)
    antes = pymupdf.open(pdf_escaneado)[0].get_pixmap(dpi=40).samples
    assert pagina.get_pixmap(dpi=40).samples == antes
    d.desfazer()
    assert not d.tem_texto(0)
    d.refazer()
    destino = d.salvar(tmp_path / "pesquisavel.pdf")
    assert "condôminos" in pymupdf.open(destino)[0].get_text()


def test_copia_para_ocr_so_com_as_paginas_pedidas(pdf_escaneado):
    d = Documento()
    d.abrir(pdf_escaneado)
    dados, lista = d.copia_para_ocr([1])
    copia = pymupdf.open(stream=dados, filetype="pdf")
    assert copia.page_count == 1 and lista == [1]


# ------------------------------------------------------------------ memória


def test_memoria_grava_le_e_ignora_giro_e_anotacoes(tmp_path, pdf_escaneado, leitura):
    cache = CacheOCR(tmp_path / "memoria")
    doc = pymupdf.open(pdf_escaneado)
    pagina = doc[0]
    chave = chave_pagina(pagina)
    cache.gravar(chave, leitura)
    assert cache.ler(chave).texto == leitura.texto
    pagina.set_rotation(90)
    pagina.add_text_annot((100, 100), "nota")
    assert chave_pagina(doc[0]) == chave
    assert chave_pagina(doc[0], (10, 10, 100, 100)) != chave
    assert cache.limpar() == 1 and cache.ler(chave) is None


# ------------------------------------------------- cores, memória e falhas


def pagina_colorida(doc_saida: pymupdf.Document) -> None:
    """Imagem de um "print de tela": barra azul com texto branco e moldura vermelha num campo."""
    origem = pymupdf.open()
    p = origem.new_page(width=500, height=220)
    p.draw_rect(pymupdf.Rect(0, 0, 500, 30), color=None, fill=(0.2, 0.35, 0.6))
    p.insert_text((12, 20), "Cadastro de Clientes", fontsize=13, color=(1, 1, 1))
    for k, (rotulo, valor) in enumerate([("Nome:", "Maria da Conceição"), ("CPF:", "123.456.789-00"), ("Cidade:", "Curitiba")]):
        y = 60 + k * 40
        p.insert_text((20, y + 14), rotulo, fontsize=11)
        p.draw_rect(pymupdf.Rect(100, y, 380, y + 22), color=(0.5, 0.5, 0.5), width=0.8)
        p.insert_text((106, y + 15), valor, fontsize=11)
    p.draw_rect(pymupdf.Rect(12, 95, 390, 127), color=(0.9, 0.05, 0.05), width=2.5)  # destaca o CPF
    pix = p.get_pixmap(dpi=150)
    nova = doc_saida.new_page(width=pix.width * 72 / 150, height=pix.height * 72 / 150)
    nova.insert_image(nova.rect, pixmap=pix)


def test_pagina_colorida_vira_json_e_vai_para_a_memoria(motor, tmp_path):
    import json

    doc = pymupdf.open()
    pagina_colorida(doc)
    r = motor.ler_pagina(doc[0])
    assert any(m.moldura and m.cor == "vermelho" for m in r.marcas), r.marcas
    assert any(not m.moldura and not m.clara for m in r.marcas), r.marcas  # a barra azul
    texto_json = json.dumps(r.para_dict())  # quebrava com "Object of type bool is not JSON serializable"
    assert '"m": true' in texto_json
    cache = CacheOCR(tmp_path / "memoria")
    chave = chave_pagina(doc[0])
    cache.gravar(chave, r)
    lido = cache.ler(chave)
    assert lido is not None and lido.texto == r.texto and len(lido.marcas) == len(r.marcas)
    md = interpretar(lido).markdown()
    assert "**CPF:** 123.456.789-00 *(em destaque: vermelho)*" in md
    assert "#### Cadastro de Clientes" in md  # texto da barra azul vira título


def test_memoria_nunca_quebra_o_ocr(tmp_path):
    from leitor.ocr.cache import _para_json

    assert _para_json(np.bool_(True)) is True and _para_json(np.float32(1.5)) == 1.5
    arquivo_no_lugar_da_pasta = tmp_path / "ocupado"
    arquivo_no_lugar_da_pasta.write_text("x")
    cache = CacheOCR(arquivo_no_lugar_da_pasta)  # não dá para criar a pasta: não pode levantar erro
    cache.gravar("ab" + "0" * 62, ResultadoPagina(0, 100, 100))
    assert cache.ler("ab" + "0" * 62) is None


def test_uma_pagina_ruim_nao_para_as_outras(monkeypatch, tmp_path, pdf_escaneado):
    from PySide6.QtCore import QCoreApplication

    from leitor.ocr import servico
    from leitor.painel_ocr import TrabalhoOCR

    QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    class MotorFalso:
        def __init__(self):
            self.vezes = 0

        def ler_pagina(self, pagina, area=None, cancelado=None):
            self.vezes += 1
            if self.vezes == 1:
                raise RuntimeError("página estragada")
            return ResultadoPagina(pagina.number, pagina.rect.width, pagina.rect.height)

    monkeypatch.setattr(servico, "motor", lambda usar_placa=False: MotorFalso())
    d = Documento()
    d.abrir(pdf_escaneado)
    dados, lista = d.copia_para_ocr([0, 1])
    trabalho = TrabalhoOCR(dados, lista)
    prontas = []
    trabalho.paginaPronta.connect(lambda indice, r: prontas.append(indice))
    trabalho.run()  # roda aqui mesmo, sem outra linha de execução
    assert trabalho.erro is None
    assert [i for i, _ in trabalho.erros_paginas] == [0]
    assert prontas == [1]


# ---------------------------------------------------------- placa de vídeo
# Aqui não há placa de vídeo: os testes fingem uma, para conferir que o OCR
# sempre volta para o processador quando ela falha.


def test_placa_que_nao_ativa_volta_para_o_processador(monkeypatch, pdf_escaneado):
    if not modelos.disponiveis():
        pytest.skip("modelos do OCR ausentes")
    from leitor.ocr import motor as motor_mod

    # finge que o DirectML existe; o ONNX Runtime daqui não tem, então a sessão não o ativa
    monkeypatch.setattr(motor_mod, "placa_disponivel", lambda: True)
    m = motor_mod.MotorOCR(threads=2, usar_placa=True)
    assert not m.na_placa
    assert m.dispositivo == "processador"
    assert "placa de vídeo não funcionou" in m.aviso_dispositivo
    r = m.ler_pagina(pymupdf.open(pdf_escaneado)[0])
    assert "reunião de condomínio" in r.texto
    assert r.dispositivo == "processador"


def test_placa_que_falha_no_meio_da_leitura_passa_para_o_processador(monkeypatch, pdf_escaneado):
    if not modelos.disponiveis():
        pytest.skip("modelos do OCR ausentes")
    from leitor.ocr import motor as motor_mod

    SessaoReal = motor_mod.ort.InferenceSession
    criadas = []
    da_placa = []  # referências fracas: as sessões da placa têm de sair da memória antes das do processador

    class SessaoPlacaFalsa:
        """Funciona no aquecimento e quebra na primeira leitura de verdade."""

        def __init__(self, modelo, opcoes, providers):
            self._real = SessaoReal(modelo, opcoes, providers=["CPUExecutionProvider"])
            self._vezes = 0
            da_placa.append(weakref.ref(self))

        def get_providers(self):
            return [motor_mod.PROVEDOR_PLACA, "CPUExecutionProvider"]

        def run(self, saidas, entradas):
            self._vezes += 1
            if self._vezes > 1:
                raise RuntimeError("DXGI_ERROR_DEVICE_REMOVED (falso)")
            return self._real.run(saidas, entradas)

    def nova_sessao(modelo, opcoes, providers):
        usa_placa = any(isinstance(p, tuple) and p[0] == motor_mod.PROVEDOR_PLACA for p in providers)
        criadas.append("placa" if usa_placa else "processador")
        if usa_placa:
            assert opcoes.enable_mem_pattern is False  # exigência do DirectML
            return SessaoPlacaFalsa(modelo, opcoes, providers)
        assert all(r() is None for r in da_placa)  # a memória da placa já foi solta
        return SessaoReal(modelo, opcoes, providers=providers)

    monkeypatch.setattr(motor_mod, "placa_disponivel", lambda: True)
    monkeypatch.setattr(motor_mod.ort, "InferenceSession", nova_sessao)
    m = motor_mod.MotorOCR(threads=2, usar_placa=True)
    assert m.na_placa and m.dispositivo == "placa de vídeo" and m.aviso_dispositivo == ""
    r = m.ler_pagina(pymupdf.open(pdf_escaneado)[0])
    assert "reunião de condomínio" in r.texto  # a página saiu inteira mesmo assim
    assert not m.na_placa and r.dispositivo == "processador"
    assert "falhou durante a leitura" in m.aviso_dispositivo
    assert criadas == ["placa", "placa", "processador", "processador"]


def test_servico_troca_o_motor_quando_muda_a_escolha(monkeypatch):
    from leitor.ocr import motor as motor_mod
    from leitor.ocr import servico

    class MotorFalso:
        def __init__(self, usar_placa=False):
            self.usar_placa = usar_placa

    monkeypatch.setattr(motor_mod, "MotorOCR", MotorFalso)
    monkeypatch.setattr(servico, "_motor", None)
    monkeypatch.setattr(servico, "_motor_placa", None)
    a = servico.motor(False)
    assert servico.motor(False) is a  # reaproveitado
    b = servico.motor(True)
    assert b is not a and b.usar_placa
    assert servico.motor(True) is b


def test_dispositivo_vai_para_o_json_e_da_memoria_nao():
    r = ResultadoPagina(0, 595, 842)
    r.dispositivo = "placa de vídeo"
    r.da_memoria = True
    d = r.para_dict()
    assert d["dispositivo"] == "placa de vídeo" and "da_memoria" not in d
    copia = ResultadoPagina.de_dict(d)
    assert copia.dispositivo == "placa de vídeo" and copia.da_memoria is False


def test_texto_lido_nunca_vira_html_no_markdown():
    """Uma página com "<img ...>" escrito: no painel, o resto do texto não pode sumir."""
    from leitor.ocr.resultado import Linha, Palavra

    def linha(texto: str, y: float) -> Linha:
        quad = ((50.0, y), (400.0, y), (400.0, y + 12), (50.0, y + 12))
        return Linha(texto, quad, 0.99, [Palavra(p, quad, 0.99) for p in texto.split()])

    r = ResultadoPagina(0, 595, 842, [linha("Veja <img src='C:/x.png'> antes", 100), linha("e depois", 116)])
    md = interpretar(r, marcar_duvidas=False).markdown()
    assert "\\<img src='C:/x.png'>" in md
    assert "Veja <img" in interpretar(r).texto_simples()  # no texto simples fica como está


def test_destaque_so_numa_parte_da_faixa():
    """Num print de tela, o manual destaca o botão Salvar (moldura vermelha), ao lado do Cancelar."""
    from leitor.ocr.resultado import Linha, MarcaCor, Palavra

    def linha(texto: str, x: float, y: float) -> Linha:
        w = 7.0 * len(texto)
        quad = ((x, y), (x + w, y), (x + w, y + 12), (x, y + 12))
        return Linha(texto, quad, 0.99, [Palavra(texto, quad, 0.99)])

    r = ResultadoPagina(0, 595, 842, [linha("Nome:", 60, 100), linha("Maria", 160, 100), linha("CPF:", 60, 130),
                                      linha("123", 160, 130), linha("Salvar", 60, 200), linha("Cancelar", 200, 200)])
    moldura = ((52, 194), (112, 194), (112, 218), (52, 218))
    r.marcas = [MarcaCor("vermelho", moldura, True)]
    md = interpretar(r, marcar_duvidas=False).markdown()
    assert "Salvar *(em destaque: vermelho)* — Cancelar" in md
    assert "**Nome:** Maria" in md and "Maria *(em destaque" not in md


def test_verificar_nao_falha_quando_so_a_placa_quebra(monkeypatch, capsys):
    """No gerar_pacote, uma placa sem memória ("bad allocation") não pode reprovar o OCR que funciona."""
    if not modelos.disponiveis():
        pytest.skip("modelos do OCR ausentes")
    from leitor.ocr import motor as motor_mod
    from leitor.ocr import verificar

    MotorReal = motor_mod.MotorOCR

    def motor(*args, usar_placa=False, **kwargs):
        if usar_placa:
            raise MemoryError("bad allocation")
        return MotorReal(*args, usar_placa=False, **kwargs)

    monkeypatch.setattr(motor_mod, "placa_disponivel", lambda: True)
    monkeypatch.setattr(motor_mod, "MotorOCR", motor)
    assert verificar.main([]) == 0
    saida = capsys.readouterr().out
    assert "A placa de vídeo falhou no teste (MemoryError: bad allocation)" in saida and "OCR OK" in saida
