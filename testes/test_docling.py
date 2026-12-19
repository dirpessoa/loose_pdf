"""Conversão de páginas com IA (Granite-Docling): tudo o que dá para testar sem o modelo de verdade.

O modelo é trocado por três "sessões" de mentira que se comportam como as do ONNX
(mesmos nomes de entradas e saídas): assim o caminho inteiro é testado (imagem da
página, pedido, memória KV, parada, cancelamento). O teste com o modelo de verdade
fica em fumaca_ia.py (precisa dos arquivos baixados).
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import numpy as np
import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from leitor.ocr import docling, ia  # noqa: E402

ESPECIAIS = (
    ["<|start_of_role|>", "<|end_of_role|>", "<|end_of_text|>", "<image>", "<fake_token_around_image>", "<global-img>",
     "<doctag>", "</doctag>", "<text>", "</text>", "<title>", "</title>", "<otsl>", "</otsl>", "<fcel>", "<nl>"]
    + [f"<row_{r}_col_{c}>" for r in range(1, 7) for c in range(1, 7)]
    + [f"<loc_{i}>" for i in range(501)]
)


def tokenizador_simples() -> dict:
    """Um tokenizer.json mínimo: uma letra por byte (sem junções) e as palavras especiais do modelo."""
    letras = docling._bytes_para_letras()
    vocab = {letras[b]: b for b in range(256)}
    adicionados = [{"id": 256 + k, "content": t, "special": True} for k, t in enumerate(ESPECIAIS)]
    return {"model": {"type": "BPE", "vocab": vocab, "merges": []}, "added_tokens": adicionados}


@pytest.fixture(scope="module")
def tokenizador():
    return docling.Tokenizador(tokenizador_simples())


def test_tokenizador_vai_e_volta(tokenizador):
    texto = "<doctag><text><loc_10><loc_20><loc_30><loc_40>Olá, açúcar e coração! €100</text></doctag>"
    ids = tokenizador.codificar(texto)
    assert ids[:4] == [tokenizador.id("<doctag>"), tokenizador.id("<text>"), tokenizador.id("<loc_10>"),
                       tokenizador.id("<loc_20>")]
    assert tokenizador.decodificar(ids) == texto


def test_tokenizador_igual_ao_da_biblioteca_tokenizers():
    """Compara com a biblioteca oficial do Hugging Face (só existe no ambiente de desenvolvimento)."""
    tokenizers = pytest.importorskip("tokenizers")
    from tokenizers import Tokenizer, decoders, models, pre_tokenizers, trainers

    referencia = Tokenizer(models.BPE())
    referencia.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
    referencia.decoder = decoders.ByteLevel()
    treino = trainers.BpeTrainer(vocab_size=600, initial_alphabet=pre_tokenizers.ByteLevel.alphabet(),
                                 special_tokens=ESPECIAIS[:16])
    frases = ["Convert this page to docling.", "Contrato de prestação de serviços, cláusula 3ª.",
              "The quick brown fox jumps over the lazy dog 12345 times!", "user assistant\n\n  ok"] * 50
    referencia.train_from_iterator(frases, treino)
    meu = docling.Tokenizador(__import__("json").loads(referencia.to_str()))
    pedido = docling.conversa(docling.PEDIDO).replace("<image>", docling.texto_das_imagens(2, 2, 3), 1)
    for texto in [pedido, "Contrato de prestação de serviços", "fox 12345 jumps\n\n  ok's", "çãõ ü ß 你好 🙂"]:
        assert meu.codificar(texto) == referencia.encode(texto).ids, texto
        assert meu.decodificar(referencia.encode(texto).ids) == texto
    assert tokenizers.__version__


def test_tamanho_da_tela_como_o_processador_do_modelo():
    assert docling.tamanho_da_tela(842, 595) == (2048, 1536, 4, 3)  # A4 em pé
    assert docling.tamanho_da_tela(595, 842) == (1536, 2048, 3, 4)  # A4 deitada
    assert docling.tamanho_da_tela(792, 612) == (2048, 2048, 4, 4)  # Carta
    assert docling.tamanho_da_tela(100, 2000) == (512, 2048, 1, 4)  # tira bem larga


def test_imagens_da_pagina(tmp_path):
    doc = pymupdf.open()
    pagina = doc.new_page(width=595, height=842)
    pagina.draw_rect(pymupdf.Rect(0, 0, 297, 210), color=None, fill=(0, 0, 0))  # canto escuro: 1º quadrado
    pagina.insert_text((100, 500), "Texto da página", fontsize=20)
    pagina.add_text_annot((300, 300), "nota")  # anotações não entram na imagem
    imagens, linhas, colunas = docling.preparar_imagens(pagina)
    assert (linhas, colunas) == (4, 3) and imagens.shape == (13, 3, 512, 512)
    assert imagens.dtype == np.float32 and imagens.min() >= -1.0 and imagens.max() <= 1.0
    assert imagens[0, :, :400, :400].mean() == pytest.approx(-1.0)  # preto vira -1
    assert imagens[2].mean() == pytest.approx(1.0)  # branco vira 1 (canto direito de cima)
    assert imagens[12].mean() < 0.95  # a miniatura da página inteira (com o canto escuro)


def test_pedido_tem_uma_imagem_por_quadrado(tokenizador):
    texto = docling.texto_das_imagens(4, 3, 64)
    assert texto.count("<image>") == 13 * 64 and texto.count("<fake_token_around_image>") == 14
    assert "<row_4_col_3>" in texto and texto.endswith("<fake_token_around_image>")
    assert texto.index("<global-img>") > texto.index("<row_4_col_3>")


# ------------------------------------------------------------------ modelo de mentira
class Entrada:
    def __init__(self, name: str, type: str):
        self.name, self.type = name, type


TAMANHO = 8  # tamanho dos vetores do modelo de mentira


class VisaoFalsa:
    """Cada imagem vira 64 vetores iguais à média da imagem (para conferir se foram para o lugar certo)."""

    def __init__(self):
        self.lotes = []

    def get_inputs(self):
        return [Entrada("pixel_values", "tensor(float)"), Entrada("pixel_attention_mask", "tensor(bool)")]

    def run(self, _, entradas):
        pv = entradas["pixel_values"]
        assert pv.ndim == 5 and pv.shape[2:] == (3, 512, 512)
        assert entradas["pixel_attention_mask"].shape == (1, pv.shape[1], 512, 512)
        self.lotes.append(pv.shape[1])
        medias = pv[0].mean(axis=(1, 2, 3))
        return [np.broadcast_to(medias[:, None, None], (pv.shape[1], 64, TAMANHO)).astype(np.float32)]


class PalavrasFalsas:
    def get_inputs(self):
        return [Entrada("input_ids", "tensor(int64)")]

    def run(self, _, entradas):
        ids = entradas["input_ids"]
        return [np.repeat(ids[..., None].astype(np.float32) + 1000.0, TAMANHO, axis=-1)]


class EscritorFalso:
    """Escreve um texto combinado, palavra por palavra, e confere o uso da memória KV a cada passo."""

    def __init__(self, saida: list[int], fim: int, camadas: int = 2):
        self.saida, self.fim, self.camadas = saida, fim, camadas
        self.chamadas = []
        self.vistos = None  # embutidos de todo o pedido (juntando os pedaços)
        self.tamanho_pedido = 0

    def get_inputs(self):
        entradas = [Entrada("inputs_embeds", "tensor(float)"), Entrada("attention_mask", "tensor(int64)"),
                    Entrada("position_ids", "tensor(int64)")]
        for c in range(self.camadas):
            entradas += [Entrada(f"past_key_values.{c}.key", "tensor(float)"),
                         Entrada(f"past_key_values.{c}.value", "tensor(float)")]
        return entradas

    def get_outputs(self):
        saidas = [Entrada("logits", "tensor(float)")]
        for c in range(self.camadas):
            saidas += [Entrada(f"present.{c}.key", "tensor(float)"), Entrada(f"present.{c}.value", "tensor(float)")]
        return saidas

    def run(self, _, entradas):
        embutidos = entradas["inputs_embeds"]
        passado = entradas["past_key_values.0.key"].shape[2]
        agora = embutidos.shape[1]
        assert entradas["attention_mask"].shape == (1, passado + agora)
        assert entradas["position_ids"].tolist() == [list(range(passado, passado + agora))]
        self.chamadas.append((passado, agora))
        if passado < self.tamanho_pedido:  # ainda lendo o pedido: junta os pedaços
            self.vistos = embutidos.copy() if passado == 0 else np.concatenate([self.vistos, embutidos], axis=1)
        escritas = passado + agora - self.tamanho_pedido  # palavras já escritas (contando a desta chamada)
        if escritas < 0:  # pedaço do meio do pedido: a nota não é usada
            proxima = 0
        else:
            proxima = self.saida[escritas] if escritas < len(self.saida) else self.fim
        logits = np.zeros((1, agora, 300 + 501 + 64), dtype=np.float32)
        logits[0, -1, proxima] = 1.0
        saidas = [logits]
        for c in range(self.camadas):
            for _tipo in ("key", "value"):
                anterior = entradas[f"past_key_values.{c}.{_tipo}"]
                novo = np.full((1, 1, agora, 4), float(passado), dtype=np.float32)
                saidas.append(np.concatenate([anterior, novo], axis=2))
        return saidas


def motor_falso(tokenizador, saida_texto: str, **extra):
    motor = docling.MotorDocling.__new__(docling.MotorDocling)
    motor.tokenizador = tokenizador
    motor.camadas, motor.cabecas_kv, motor.dim_cabeca, motor.max_posicoes = 2, 1, 4, 8192
    motor.id_imagem = tokenizador.id("<image>")
    motor.fins = {tokenizador.id("<|end_of_text|>")}
    motor.por_imagem = 64
    for nome, valor in extra.items():
        setattr(motor, nome, valor)
    escritor = EscritorFalso(tokenizador.codificar(saida_texto), tokenizador.id("<|end_of_text|>"))
    motor._usar_sessoes(VisaoFalsa(), PalavrasFalsas(), escritor)
    escritor.tamanho_pedido = len(motor.pedido(4, 3))  # as páginas dos testes são A4 (4 x 3 quadrados)
    return motor


@pytest.fixture()
def pagina():
    doc = pymupdf.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((72, 100), "Relatório", fontsize=24)
    yield p
    doc.close()


def test_conversao_completa_com_modelo_falso(tokenizador, pagina):
    texto = "<doctag><title><loc_10><loc_10><loc_200><loc_30>Relatório anual</title></doctag>"
    motor = motor_falso(tokenizador, texto)
    avisos = []
    resultado = motor.converter(pagina, progresso=lambda t, n: avisos.append((t, n)))
    assert resultado.doctags == texto and resultado.completo and not resultado.repetiu
    assert resultado.palavras == len(tokenizador.codificar(texto)) and resultado.quadros == 13
    assert resultado.markdown() == "# Relatório anual\n"
    # o "olho" viu os 13 quadrados, 2 por vez
    assert motor.visao.lotes == [2, 2, 2, 2, 2, 2, 1]
    # o pedido foi lido em pedaços e a memória KV cresceu certo
    escritor = motor.escritor
    pedido = motor.pedido(4, 3)
    pedacos = [(p, n) for p, n in escritor.chamadas if p < len(pedido)]
    assert sum(n for _, n in pedacos) == len(pedido) and pedacos[0][0] == 0 and len(pedacos) > 1
    passos = [c for c in escritor.chamadas if c[0] >= len(pedido)]
    assert passos == [(len(pedido) + k, 1) for k in range(len(passos))] and len(passos) == resultado.palavras
    # cada "palavra de imagem" do pedido foi trocada pelo que o olho viu (e as outras ficaram como estavam)
    vistos = escritor.vistos[0, :len(pedido), 0]
    ids = np.array(pedido)
    imagem = ids == motor.id_imagem
    assert np.all(vistos[~imagem] == ids[~imagem] + 1000.0)
    assert np.all(np.abs(vistos[imagem]) <= 1.0)
    assert any("olhando" in t for t, _ in avisos) and any("analisando" in t for t, _ in avisos)


def test_para_no_limite_de_tamanho(tokenizador, pagina):
    motor = motor_falso(tokenizador, "<doctag><text>" + "abc def " * 50)
    resultado = motor.converter(pagina, max_palavras=40)
    assert resultado.palavras == 40 and not resultado.completo
    assert "limite de tamanho" in resultado.avisos[0]


def test_laco_de_repeticao_e_interrompido(tokenizador, pagina):
    motor = motor_falso(tokenizador, "<doctag><text>" + "<fcel>sem fim" * 400)
    resultado = motor.converter(pagina)
    assert resultado.repetiu and not resultado.completo and resultado.palavras < 1000
    assert "repetir" in resultado.avisos[0]


def test_tabela_com_linhas_iguais_nao_e_laco():
    linha = [5, 6, 7, 8, 9, 10]  # "<fcel>0<fcel>0<nl>"
    assert not docling.repetindo([1, 2, 3] + linha * 30)
    assert docling.repetindo(linha * 120)
    assert not docling.repetindo(list(range(2000)))


def test_cancelar_no_meio(tokenizador, pagina):
    motor = motor_falso(tokenizador, "<doctag><text>" + "palavra " * 300)
    chamadas = []

    def cancelado():
        chamadas.append(1)
        return len(chamadas) > 8

    with pytest.raises(docling.ConversaoCancelada):
        motor.converter(pagina, cancelado=cancelado)


def test_arquivo_trocado_e_recusado(tmp_path):
    (tmp_path / "a.onnx").write_bytes(b"modelo")
    certo = hashlib.sha256(b"modelo").hexdigest()
    docling.conferir(tmp_path, {"a.onnx": certo})
    with pytest.raises(ia.ErroIA, match="não confere"):
        docling.conferir(tmp_path, {"a.onnx": "0" * 64})
    with pytest.raises(ia.ErroIA, match="Falta"):
        docling.conferir(tmp_path, {"b.onnx": certo})
    with pytest.raises(ia.ErroIA, match="não foi configurado"):
        docling.conferir(tmp_path, {})


def test_resultado_e_memoria(tmp_path, pagina):
    r = ia.ResultadoIA(3, "<doctag><text>Olá</text></doctag>", 12.5, 9, True, False, 13, "processador")
    volta = ia.ResultadoIA.de_dict(r.para_dict())
    assert volta == r and volta.texto() == "Olá\n"
    cache = ia.CacheIA(tmp_path)
    chave = ia.chave_ia(pagina)
    assert cache.ler(chave) is None
    cache.gravar(chave, r)
    lido = cache.ler(chave)
    assert lido == r and lido.da_memoria
    from leitor.ocr.cache import chave_pagina

    assert chave != chave_pagina(pagina)  # não mistura com a memória do OCR comum
    (cache._arquivo(chave)).write_bytes(b"estragado")
    assert cache.ler(chave) is None  # arquivo estragado: converte de novo
