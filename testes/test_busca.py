"""Testes da busca inteligente (texto, sinônimos, índice, buscas e memória dos vetores).

Os testes de significado usam o modelo de verdade (pasta modelos/busca) e
levam alguns segundos.
"""

from __future__ import annotations

import shutil
import textwrap

import numpy as np
import pymupdf
import pytest

from leitor.busca import buscador, sinonimos
from leitor.busca import indice as mod_indice
from leitor.busca import significado
from leitor.busca.radical import disponivel as radical_disponivel
from leitor.busca.radical import radical
from leitor.busca.texto import sem_acentos, singular, termos
from leitor.documento import Documento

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
     "pecuniária de cinco por cento do valor do contrato. Foi aprovada a contratação de serviços de pintura."),
    ("Dicas de jardinagem",
     "As roseiras devem ser podadas no fim do inverno. Regue as plantas de manhã cedo ou no fim da tarde. "
     "Plantas suculentas precisam de pouca água e de muita luz direta."),
]


def criar_pdf(caminho, paginas=PAGINAS):
    doc = pymupdf.open()
    for titulo, texto in paginas:
        p = doc.new_page(width=595, height=842)
        p.insert_text((60, 80), titulo, fontsize=16)
        y = 120
        for linha in textwrap.wrap(texto, 80):
            p.insert_text((60, y), linha, fontsize=11)
            y += 18
    doc.save(caminho)
    return caminho


@pytest.fixture(scope="module")
def pdf(tmp_path_factory):
    return criar_pdf(tmp_path_factory.mktemp("busca") / "documento.pdf")


@pytest.fixture(scope="module")
def indice(pdf):
    return mod_indice.construir(pymupdf.open(pdf), usar_ocr=False)


@pytest.fixture(scope="module")
def dicionario():
    if not sinonimos.disponivel():
        pytest.skip("dicionário de sinônimos ausente")
    return sinonimos.carregar()


@pytest.fixture(scope="module")
def modelo():
    if not significado.disponivel():
        pytest.skip("modelo de significado ausente")
    return significado.ModeloSignificado(threads=2)


def buscar(indice, consulta, dicionario=None):
    ts = buscador.termos_da_busca(consulta)
    exatas = buscador.buscar_exatas(indice, ts)
    cs = buscador.conceitos(indice, ts, dicionario, buscador.palavras_digitadas(consulta))
    parecidas = buscador.buscar_parecidas(indice, cs, exatas)
    return exatas, parecidas


# ------------------------------------------------------------------ texto


def test_sem_acentos_e_termos():
    assert sem_acentos("Ação CONDOMÍNIO ﬁm") == "acao condominio fim"
    assert termos("Prazo de entrega: R$ 8.900,00 (terças-feiras)") == [
        "prazo", "de", "entrega", "r", "8.900,00", "tercas", "feiras"
    ]
    assert termos("contra­tação") == ["contratacao"]  # hífen invisível no meio da palavra


@pytest.mark.parametrize(
    "plural,esperado",
    [("contratos", "contrato"), ("reunioes", "reuniao"), ("alugueis", "aluguel"), ("imoveis", "imovel"),
     ("uteis", "util"), ("homens", "homem"), ("mulheres", "mulher"), ("vezes", "vez"), ("meses", "mes"),
     ("lapis", "lapis"), ("padres", "padre"), ("jornais", "jornal")],
)
def test_singular(plural, esperado):
    assert singular(plural) == esperado


@pytest.mark.skipif(not radical_disponivel(), reason="snowballstemmer ausente")
def test_radical_igual_com_e_sem_acento():
    familias = [
        ["contrato", "contratos", "contratação", "contratacoes", "contratado", "contratar"],
        ["informação", "informacoes", "informar"],
        ["responsável", "responsavel", "responsabilidade"],
        ["reunião", "reunioes"],
    ]
    for familia in familias:
        assert len({radical(sem_acentos(p)) for p in familia}) == 1, familia


# -------------------------------------------------------------- sinônimos


def test_sinonimos_diretos(dicionario):
    assert {"limite", "termo"} <= set(dicionario.de("prazos"))
    assert "locação" in dicionario.de("aluguel")
    assert "assembleia" in dicionario.de("reuniao")
    assert "contrato" not in dicionario.de("contrato")  # a própria palavra não volta


def test_dicionario_alterado_e_recusado(tmp_path):
    if not sinonimos.disponivel():
        pytest.skip("dicionário de sinônimos ausente")
    copia = tmp_path / sinonimos.ARQUIVO[0]
    shutil.copy(sinonimos.PASTA_PADRAO / sinonimos.ARQUIVO[0], copia)
    with open(copia, "ab") as f:
        f.write(b"\nmalicioso|1\n(Sin)x|y\n")
    with pytest.raises(sinonimos.ErroSinonimos):
        sinonimos.carregar(tmp_path)


# ------------------------------------------------------------------ índice


def test_indice_junta_palavra_partida_no_fim_da_linha(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((60, 100), "Foi aprovada a contra-", fontsize=11)
    p.insert_text((60, 116), "tação dos serviços de pintura.", fontsize=11)
    pag = mod_indice.indexar_pagina(p, 0, usar_ocr=False)
    assert "contratacao" in pag.termos
    k = pag.termos.index("contratacao")
    assert len(pag.rets_termos(k, k + 1)) == 2  # destaque nas duas linhas


def test_trechos_por_frase(indice):
    pag = indice.pagina(0)
    assert pag.trechos and pag.trechos[0][0] == 0 and pag.trechos[-1][1] == len(pag.palavras)
    for a, b in pag.trechos:
        assert 0 < b - a <= mod_indice.MAX_PALAVRAS


def test_pagina_escaneada_entra_pelo_ocr(tmp_path, monkeypatch):
    from leitor.ocr.cache import CacheOCR, chave_pagina
    from leitor.ocr.resultado import Linha, Palavra, ResultadoPagina

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    doc = pymupdf.open()
    pagina = doc.new_page(width=595, height=842)
    pagina.draw_rect(pymupdf.Rect(50, 50, 300, 80), color=(0, 0, 0), fill=(0.5, 0.5, 0.5))  # "imagem"
    quad = ((60.0, 60.0), (200.0, 60.0), (200.0, 75.0), (60.0, 75.0))
    resultado = ResultadoPagina(0, 595, 842, [Linha("Reunião marcada", quad, 0.99, [
        Palavra("Reunião", ((60.0, 60.0), (120.0, 60.0), (120.0, 75.0), (60.0, 75.0)), 0.99),
        Palavra("marcada", ((125.0, 60.0), (200.0, 60.0), (200.0, 75.0), (125.0, 75.0)), 0.99),
    ])])
    CacheOCR().gravar(chave_pagina(pagina, None), resultado)
    ind = mod_indice.construir(doc)
    assert ind.paginas[0].origem == "ocr" and ind.sem_texto == []
    exatas, _ = buscar(ind, "reuniao")
    assert len(exatas) == 1 and exatas[0].rets[0] == (60.0, 60.0, 120.0, 75.0)


# ------------------------------------------------------------------ buscas


def test_exata_sem_acento_e_frase(indice):
    exatas, _ = buscar(indice, "Prazo de ENTREGA")
    assert [r.pagina for r in exatas] == [2]
    assert "<b>prazo</b> <b>de</b> <b>entrega</b>" in exatas[0].trecho
    exatas, _ = buscar(indice, "rescisao")
    assert [r.pagina for r in exatas] == [1]


def test_variacoes_e_sinonimos(indice, dicionario):
    exatas, parecidas = buscar(indice, "aluguel", dicionario)
    assert [r.pagina for r in exatas] == [0]
    motivos = " | ".join(r.motivo for r in parecidas)
    assert "variação" in motivos and "locação" in motivos
    assert any("aluguéis" in r.trecho for r in parecidas)
    # nada repetido entre os grupos
    assert not {(r.pagina, r.palavras) for r in exatas} & {(r.pagina, r.palavras) for r in parecidas}


def test_palavras_perto_fora_de_ordem(indice):
    _, parecidas = buscar(indice, "multa atraso")
    assert parecidas and parecidas[0].pagina == 0
    assert "<b>atraso</b>" in parecidas[0].trecho and "<b>multa</b>" in parecidas[0].trecho


def test_palavra_incompleta(indice):
    exatas, parecidas = buscar(indice, "contrat")
    assert not exatas
    paginas = {r.pagina for r in parecidas}
    assert {0, 1, 2} <= paginas  # contrato, contratual, contratação


def test_significado_acha_o_assunto(indice, modelo, tmp_path):
    cache = mod_indice.CacheVetores(tmp_path / "vetores")
    indice.vetores, indice.trechos = mod_indice.calcular_vetores(indice, modelo, cache)
    assert indice.vetores.shape == (indice.total_trechos, significado.DIMENSOES)
    exatas, parecidas = buscar(indice, "penalidade por atraso")
    vetor = modelo.vetores(["penalidade por atraso"], tipo="query")[0]
    resultados = buscador.buscar_significado(indice, vetor, exatas + parecidas)
    paginas = [r.pagina for r in resultados]
    assert paginas and paginas[0] == 0  # multa por atraso no pagamento
    assert 3 not in paginas  # jardinagem não tem nada a ver

    # segunda vez: tudo vem da memória e dá o mesmo resultado
    class SemModelo:
        dimensoes = modelo.dimensoes
        identidade = modelo.identidade

        def vetores(self, *a, **k):
            raise AssertionError("deveria ter vindo da memória")

    vetores, _ = mod_indice.calcular_vetores(indice, SemModelo(), cache)
    assert np.array_equal(vetores, indice.vetores)


def test_memoria_estragada_e_ignorada(tmp_path):
    cache = mod_indice.CacheVetores(tmp_path)
    chave = "ab" + "0" * 62
    arquivo = tmp_path / "ab" / f"{chave}.npy"
    arquivo.parent.mkdir(parents=True)
    arquivo.write_bytes(b"isto nao e um npy")
    assert cache.ler(chave, 3) is None
    cache.gravar(chave, np.ones((3, 384), np.float16))
    assert cache.ler(chave, 3).shape == (3, 384)
    assert cache.ler(chave, 4) is None  # tamanho diferente do esperado: recalcula


def test_copia_para_busca_de_pdf_com_senha(tmp_path, pdf):
    protegido = tmp_path / "protegido.pdf"
    pymupdf.open(pdf).save(protegido, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="segredo", owner_pw="dono")
    d = Documento()
    d.abrir(protegido, "segredo")
    copia = pymupdf.open(stream=d.copia_para_busca(), filetype="pdf")
    assert not copia.needs_pass and copia.page_count == len(PAGINAS)
    assert "aluguel" in copia[0].get_text()
