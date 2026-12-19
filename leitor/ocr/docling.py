"""Converter páginas difíceis com IA, no próprio computador: Granite-Docling 258M (IBM Research).

O modelo olha a imagem da página e escreve o conteúdo dela de forma organizada
(títulos, parágrafos, listas, tabelas, fórmulas), numa marcação chamada DocTags,
que depois vira Markdown (leitor/ocr/doctags.py). Serve para as páginas em que o
OCR comum se perde: tabelas complicadas, formulários, várias colunas.

Como funciona:
1. A página é desenhada em quadrados de 512 x 512 pixels (até 4 x 4, conforme o
   formato da página) e numa miniatura da página inteira, também de 512 x 512.
2. O "olho" do modelo (vision_encoder) transforma cada quadrado em 64 "palavras de
   imagem".
3. O "escritor" (decoder_model_merged) lê essas palavras junto com o pedido
   ("Convert this page to docling.") e escreve a página, uma palavra por vez.

Tudo roda no processador, sem internet. Os arquivos do modelo ficam em
modelos/docling (baixados pelo baixar_ia.bat) e são conferidos pela impressão
digital (SHA-256) antes de serem carregados. O modelo foi treinado principalmente
com documentos em inglês: em português ele costuma acertar o texto, mas pode
errar alguns acentos.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import pymupdf

from leitor.ocr.ia import ARQUIVOS, PASTA_PADRAO, ErroIA, ResultadoIA
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

PEDIDO = "Convert this page to docling."
PEDIDO_FORMULA = "Convert formula to LaTeX."
MAX_PALAVRAS = 6000  # limite de "palavras" (tokens) escritas por página
MAX_PALAVRAS_FORMULA = 700  # uma fórmula longa (com os números do exemplo) passa de 300
LADO_MAXIMO = 2048  # a página é ajustada para caber em 2048 pixels...
LADO_QUADRADO = 512  # ...e cortada em quadrados de 512
QUADROS_POR_VEZ = 2  # o "olho" vê 2 quadrados por vez (menos memória; dá para cancelar entre eles)
PEDACO_DO_PEDIDO = 256  # o pedido (cerca de 900 palavras) é lido em pedaços, pelo mesmo motivo
GRAFOS = {"visao": "vision_encoder", "palavras": "embed_tokens", "escritor": "decoder_model_merged"}

_TIPOS = {
    "tensor(float)": np.float32,
    "tensor(float16)": np.float16,
    "tensor(int64)": np.int64,
    "tensor(int32)": np.int32,
    "tensor(bool)": np.bool_,
}


class ConversaoCancelada(Exception):
    pass


def _sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def conferir(pasta: Path, arquivos: Optional[dict[str, str]] = None) -> None:
    """Confere a impressão digital de cada arquivo do modelo; recusa se faltar ou não bater."""
    arquivos = ARQUIVOS if arquivos is None else arquivos
    if not arquivos:
        raise ErroIA(tr("O modelo de IA ainda não foi configurado neste programa."))
    for nome, esperado in arquivos.items():
        caminho = pasta / nome
        if not caminho.is_file():
            raise ErroIA(tr("Falta o arquivo do modelo de IA: {nome}.\n\nRode o baixar_ia.bat (na pasta do programa).").format(nome=nome))
        if _sha256(caminho) != esperado:
            raise ErroIA(
                tr("O arquivo {nome} do modelo de IA não confere com a versão esperada (pode estar estragado ou ter sido trocado). Por segurança, ele não foi usado.\n\nApague a pasta modelos\\docling e rode o baixar_ia.bat de novo.").format(nome=nome)
            )


# ------------------------------------------------------------------ texto <-> números (tokenizador)
@lru_cache(maxsize=1)
def _bytes_para_letras() -> dict[int, str]:
    """A tabela do GPT-2: cada byte vira uma letra "imprimível" (é assim que o vocabulário guarda os bytes)."""
    bons = list(range(ord("!"), ord("~") + 1)) + list(range(ord("¡"), ord("¬") + 1)) + list(range(ord("®"), ord("ÿ") + 1))
    letras = bons[:]
    extra = 0
    for b in range(256):
        if b not in bons:
            bons.append(b)
            letras.append(256 + extra)
            extra += 1
    return {b: chr(c) for b, c in zip(bons, letras)}


# Como o GPT-2 separa o texto antes de juntar os pedaços. Sem o módulo "regex", letra = [^\W\d_].
# (Só o pedido passa por aqui, e ele é sempre o mesmo texto em inglês: o resultado é conferido nos testes.)
_PRE = re.compile(r"""'(?:[sdmt]|ll|ve|re)| ?[^\W\d_]+| ?\d+| ?(?:[^\s\w]|_)+|\s+(?!\S)|\s+""")


class Tokenizador:
    """Transforma texto em números (e de volta) com o vocabulário do modelo (BPE em bytes, como o do GPT-2)."""

    def __init__(self, dados: dict) -> None:
        modelo = dados["model"]
        if modelo.get("type") != "BPE":
            raise ErroIA(tr("Vocabulário do modelo de IA num formato inesperado."))
        self.vocab: dict[str, int] = modelo["vocab"]
        self.ignorar_juncoes = bool(modelo.get("ignore_merges"))
        self.ranks: dict[tuple[str, str], int] = {}
        for posicao, par in enumerate(modelo["merges"]):
            a, b = par.split(" ", 1) if isinstance(par, str) else par
            self.ranks[(a, b)] = posicao
        self.especiais: dict[str, int] = {t["content"]: t["id"] for t in dados.get("added_tokens", [])}
        self.id_para_texto: dict[int, str] = {i: t for t, i in self.vocab.items()}
        self.ids_especiais = set(self.especiais.values())
        for texto, i in self.especiais.items():
            self.id_para_texto[i] = texto
        self._letra = _bytes_para_letras()
        self._byte = {c: b for b, c in self._letra.items()}
        ordem = sorted(self.especiais, key=len, reverse=True)
        self._separar_especiais = re.compile("(" + "|".join(re.escape(t) for t in ordem) + ")") if ordem else None
        self._memoria: dict[str, list[int]] = {}

    def id(self, texto: str) -> int:
        if texto in self.especiais:
            return self.especiais[texto]
        if texto in self.vocab:
            return self.vocab[texto]
        raise ErroIA(tr("O vocabulário do modelo não tem a palavra {texto!r}.").format(texto=texto))

    def _bpe(self, pedaco: str) -> list[int]:
        if pedaco in self._memoria:
            return self._memoria[pedaco]
        letras = "".join(self._letra[b] for b in pedaco.encode("utf-8"))
        if self.ignorar_juncoes and letras in self.vocab:
            ids = [self.vocab[letras]]
        else:
            partes = list(letras)
            while len(partes) > 1:
                rank, k = min((self.ranks.get((partes[j], partes[j + 1]), math.inf), j) for j in range(len(partes) - 1))
                if rank == math.inf:
                    break
                partes = partes[:k] + [partes[k] + partes[k + 1]] + partes[k + 2:]
            ids = [self.vocab[p] for p in partes]
        self._memoria[pedaco] = ids
        return ids

    def codificar(self, texto: str) -> list[int]:
        ids: list[int] = []
        trechos = self._separar_especiais.split(texto) if self._separar_especiais else [texto]
        for trecho in trechos:
            if not trecho:
                continue
            if trecho in self.especiais:
                ids.append(self.especiais[trecho])
                continue
            for pedaco in _PRE.findall(trecho):
                ids.extend(self._bpe(pedaco))
        return ids

    def decodificar(self, ids) -> str:
        saida: list[str] = []
        pendentes = bytearray()
        for i in ids:
            i = int(i)
            texto = self.id_para_texto.get(i, "")
            if i in self.ids_especiais:
                if pendentes:
                    saida.append(pendentes.decode("utf-8", "replace"))
                    pendentes.clear()
                saida.append(texto)
            else:
                pendentes.extend(self._byte.get(c, 63) for c in texto)
        if pendentes:
            saida.append(pendentes.decode("utf-8", "replace"))
        return "".join(saida)


# --------------------------------------------------------------------------------- imagem da página
def tamanho_da_tela(altura: float, largura: float) -> tuple[int, int, int, int]:
    """Como o processador do modelo (Idefics3) ajusta a página: (altura, largura, linhas, colunas) em pixels.

    1. o lado maior vira 2048 (o menor acompanha, arredondado para par);
    2. cada lado sobe para o múltiplo de 512 seguinte (a página estica um pouco);
    3. a tela é cortada em quadrados de 512 (linhas x colunas).
    """
    proporcao = largura / altura
    if largura >= altura:
        largura_1 = LADO_MAXIMO
        altura_1 = int(largura_1 / proporcao)
        altura_1 += altura_1 % 2
    else:
        altura_1 = LADO_MAXIMO
        largura_1 = int(altura_1 * proporcao)
        largura_1 += largura_1 % 2
    altura_1, largura_1 = max(altura_1, 1), max(largura_1, 1)
    proporcao = largura_1 / altura_1
    if largura_1 >= altura_1:
        largura_2 = math.ceil(largura_1 / LADO_QUADRADO) * LADO_QUADRADO
        altura_2 = math.ceil(int(largura_2 / proporcao) / LADO_QUADRADO) * LADO_QUADRADO
    else:
        altura_2 = math.ceil(altura_1 / LADO_QUADRADO) * LADO_QUADRADO
        largura_2 = math.ceil(int(altura_2 * proporcao) / LADO_QUADRADO) * LADO_QUADRADO
    altura_2, largura_2 = max(altura_2, LADO_QUADRADO), max(largura_2, LADO_QUADRADO)
    return altura_2, largura_2, altura_2 // LADO_QUADRADO, largura_2 // LADO_QUADRADO


def _desenhar(pagina: pymupdf.Page, largura: int, altura: int) -> np.ndarray:
    """A página como aparece na tela (com o giro, sem as anotações) em exatamente largura x altura pixels, RGB."""
    rect = pagina.rect  # já considera o giro da página
    matriz = pymupdf.Matrix(largura / rect.width, altura / rect.height)
    pix = pagina.get_pixmap(matrix=matriz, alpha=False, colorspace=pymupdf.csRGB, annots=False)
    imagem = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * 3]
    imagem = imagem.reshape(pix.height, pix.width, 3)
    if (pix.width, pix.height) != (largura, altura):  # arredondamento do desenho: completa com branco / corta
        tela = np.full((altura, largura, 3), 255, dtype=np.uint8)
        h, w = min(altura, pix.height), min(largura, pix.width)
        tela[:h, :w] = imagem[:h, :w]
        imagem = tela
    return imagem


def preparar_imagens(pagina: pymupdf.Page, dividir: bool = True) -> tuple[np.ndarray, int, int]:
    """As imagens que o "olho" do modelo recebe: os quadrados da página e a miniatura dela, já normalizados.

    dividir=False: só a miniatura (uma imagem de 512 x 512), para recortes pequenos (um símbolo).
    Devolve (imagens [n, 3, 512, 512] em float32, de -1 a 1; linhas; colunas)."""
    quadros = []
    linhas = colunas = 0
    if dividir:
        altura, largura, linhas, colunas = tamanho_da_tela(pagina.rect.height, pagina.rect.width)
        tela = _desenhar(pagina, largura, altura)
        for r in range(linhas):
            for c in range(colunas):
                quadros.append(tela[r * LADO_QUADRADO:(r + 1) * LADO_QUADRADO,
                                    c * LADO_QUADRADO:(c + 1) * LADO_QUADRADO])
    quadros.append(_desenhar(pagina, LADO_QUADRADO, LADO_QUADRADO))  # a página inteira, achatada num quadrado
    imagens = np.stack(quadros).transpose(0, 3, 1, 2).astype(np.float32)
    imagens *= 2.0 / 255.0
    imagens -= 1.0  # (x / 255 - 0,5) / 0,5
    return imagens, linhas, colunas


def texto_das_imagens(linhas: int, colunas: int, por_imagem: int) -> str:
    """O trecho do pedido que representa as imagens (igual ao do processador do Idefics3)."""
    marca, imagem, miniatura = "<fake_token_around_image>", "<image>", "<global-img>"
    if linhas == 0 and colunas == 0:
        return f"{marca}{miniatura}{imagem * por_imagem}{marca}"
    texto = ""
    for r in range(linhas):
        for c in range(colunas):
            texto += f"{marca}<row_{r + 1}_col_{c + 1}>{imagem * por_imagem}"
        texto += "\n"
    return texto + f"\n{marca}{miniatura}{imagem * por_imagem}{marca}"


def conversa(pedido: str) -> str:
    """O formato de conversa do Granite-Docling (o mesmo do chat_template do modelo)."""
    return f"<|start_of_role|>user<|end_of_role|><image>{pedido}<|end_of_text|>\n<|start_of_role|>assistant<|end_of_role|>"


def recorte(pagina: pymupdf.Page, area: pymupdf.Rect, margem: float = 4.0,
            proporcao_minima: float = 0.0) -> pymupdf.Page:
    """Uma página nova só com a área (de uma fórmula, por exemplo), com uma margem branca.

    proporcao_minima: a largura fica pelo menos esse tanto de vezes a altura (o resto, em branco à
    direita). Uma fórmula curta não é esticada até virar 16 quadrados: vira uma faixa de 4 x 1.
    A área vem sem giro (como as imagens e o texto do PyMuPDF); o recorte sai como aparece na tela.
    Só lê a página original: desenha a área em alta resolução e põe a imagem na página nova."""
    sem_giro = pagina.rect * pagina.derotation_matrix if pagina.rotation else pagina.rect
    area = (pymupdf.Rect(area) + (-margem, -margem, margem, margem)) & sem_giro
    if area.is_empty or area.width < 1 or area.height < 1:
        raise ErroIA(tr("A área escolhida está fora da página."))
    na_tela = area * pagina.rotation_matrix if pagina.rotation else area
    escala = min(12.0, max(3.0, LADO_MAXIMO / max(na_tela.width, na_tela.height)))
    pix = pagina.get_pixmap(matrix=pymupdf.Matrix(escala, escala), clip=na_tela, alpha=False,
                            colorspace=pymupdf.csRGB, annots=False)
    largura = max(na_tela.width, na_tela.height * proporcao_minima)
    doc = pymupdf.open()
    nova = doc.new_page(width=largura, height=na_tela.height)
    nova.insert_image(pymupdf.Rect(0, 0, na_tela.width, na_tela.height), pixmap=pix)
    nova._doc_recorte = doc  # mantém o documento vivo enquanto a página for usada
    return nova


@dataclass
class FolhaFormula:
    """A fórmula recortada e pronta para a IA, e a impressão digital da imagem (para a memória)."""

    pagina: pymupdf.Page
    dividir: bool
    impressao: str
    simbolo: bool  # um símbolo pequeno (P_corr, u_Δm), em geral no meio do texto ou numa tabela


def folha_da_formula(pagina: pymupdf.Page, area: pymupdf.Rect) -> FolhaFormula:
    """Recorta a fórmula da área (sem giro) do jeito que a IA lê melhor: numa faixa de 4 x 1 quadrados
    (ou 2 x 1, se for alta), para ela enxergar os detalhes (índices, expoentes).

    Rápido (só desenha a área): pode ser feito na janela, e a leitura (lenta) fica para outra linha de execução."""
    area = pymupdf.Rect(area)
    simbolo = area.height <= 24 and area.width <= 80
    folha = recorte(pagina, area, margem=3 if simbolo else 4,
                    proporcao_minima=4.0 if area.height <= 60 else 2.0)
    h = hashlib.sha256()
    for imagem in folha.get_images(full=True):
        h.update(folha.parent.xref_stream_raw(imagem[0]) or b"")
    h.update(f"|{folha.rect.width:.1f}x{folha.rect.height:.1f}".encode())
    return FolhaFormula(folha, True, h.hexdigest(), simbolo)


def repetindo(ids: list[int], minimo: int = 600, max_periodo: int = 64) -> bool:
    """A IA entrou num laço? (o mesmo trecho repetido sem parar por pelo menos `minimo` palavras)

    Uma tabela com muitas linhas iguais não chega a tanto; um laço de verdade iria até o limite."""
    if len(ids) < minimo:
        return False
    for periodo in range(1, max_periodo + 1):
        n = max(minimo, 12 * periodo)
        if len(ids) < n:
            break
        trecho = ids[-n:]
        if trecho[periodo:] == trecho[:-periodo]:
            return True
    return False


# ------------------------------------------------------------------------------------------ motor
Progresso = Callable[[str, int], None]  # (o que está fazendo, palavras escritas)


class MotorDocling:
    """O modelo carregado (no processador). Criar demora alguns segundos: crie uma vez e reaproveite."""

    dispositivo = "processador"
    aviso_dispositivo = ""

    def __init__(self, pasta: Optional[Path] = None, threads: Optional[int] = None,
                 arquivos: Optional[dict[str, str]] = None) -> None:
        import onnxruntime as ort

        pasta = Path(pasta) if pasta else PASTA_PADRAO
        arquivos = ARQUIVOS if arquivos is None else arquivos
        conferir(pasta, arquivos)
        self.pasta = pasta
        config = json.loads((pasta / "config.json").read_text(encoding="utf-8"))
        self.tokenizador = Tokenizador(json.loads((pasta / "tokenizer.json").read_text(encoding="utf-8")))
        self._ler_config(config)
        opcoes = ort.SessionOptions()
        opcoes.intra_op_num_threads = threads or max(1, (os.cpu_count() or 2) // 2)
        opcoes.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        opcoes.log_severity_level = 3
        sessoes = {}
        for chave, base in GRAFOS.items():
            nome = next((n for n in sorted(arquivos) if n.startswith(base) and n.endswith(".onnx")), None)
            if nome is None:
                raise ErroIA(tr("Falta o arquivo do modelo de IA para: {base}").format(base=base))
            # pelo caminho (e não pelos bytes): os pesos ficam num segundo arquivo (.onnx_data), também conferido
            sessoes[chave] = ort.InferenceSession(str(pasta / nome), opcoes, providers=["CPUExecutionProvider"])
        self._usar_sessoes(sessoes["visao"], sessoes["palavras"], sessoes["escritor"])
        log.info("Modelo de IA (Granite-Docling) carregado: %d camadas, %d threads", self.camadas,
                 opcoes.intra_op_num_threads)

    def _ler_config(self, config: dict) -> None:
        texto = config.get("text_config", {})
        self.camadas = int(texto["num_hidden_layers"])
        self.cabecas_kv = int(texto.get("num_key_value_heads") or texto["num_attention_heads"])
        self.dim_cabeca = int(texto.get("head_dim") or texto["hidden_size"] // texto["num_attention_heads"])
        self.max_posicoes = int(texto.get("max_position_embeddings") or 8192)
        self.id_imagem = int(config.get("image_token_id") or self.tokenizador.id("<image>"))
        fim = texto.get("eos_token_id", config.get("eos_token_id"))
        self.fins = {int(f) for f in (fim if isinstance(fim, list) else [fim]) if f is not None}
        if "<|end_of_text|>" in self.tokenizador.especiais:
            self.fins.add(self.tokenizador.especiais["<|end_of_text|>"])
        visao = config.get("vision_config", {})
        fator = int(config.get("scale_factor") or 4)
        lado = int(visao.get("image_size") or LADO_QUADRADO) // int(visao.get("patch_size") or 16)
        self.por_imagem = (lado * lado) // (fator * fator)

    def _usar_sessoes(self, visao, palavras, escritor) -> None:
        self.visao, self.palavras, self.escritor = visao, palavras, escritor
        self._entradas_visao = {e.name: _TIPOS.get(e.type, np.float32) for e in visao.get_inputs()}
        self._entradas_escritor = {e.name: _TIPOS.get(e.type, np.float32) for e in escritor.get_inputs()}
        self._saidas_escritor = [s.name for s in escritor.get_outputs()]
        self._tipo_memoria = next((t for n, t in self._entradas_escritor.items() if n.startswith("past_key_values")),
                                  np.float32)

    def pedido(self, linhas: int, colunas: int, pedido: str = PEDIDO) -> list[int]:
        texto = conversa(pedido).replace("<image>", texto_das_imagens(linhas, colunas, self.por_imagem), 1)
        return self.tokenizador.codificar(texto)

    def _ver(self, imagens: np.ndarray, avisar: Callable[[str], None]) -> np.ndarray:
        """Passa os quadrados pelo "olho" do modelo, alguns por vez. Devolve [n * 64, tamanho]."""
        tipo = self._entradas_visao.get("pixel_values", np.float32)
        saidas = []
        for inicio in range(0, imagens.shape[0], QUADROS_POR_VEZ):
            avisar(tr("olhando a página (parte {v} de {v2})...").format(v=inicio + 1, v2=imagens.shape[0]))
            lote = imagens[None, inicio:inicio + QUADROS_POR_VEZ].astype(tipo, copy=False)
            entradas = {"pixel_values": lote}
            if "pixel_attention_mask" in self._entradas_visao:
                entradas["pixel_attention_mask"] = np.ones(lote.shape[:2] + lote.shape[3:], dtype=np.bool_)
            saida = self.visao.run(None, entradas)[0]
            saidas.append(saida.reshape(-1, saida.shape[-1]))
        return np.concatenate(saidas)

    def _escrever(self, embutidos: np.ndarray, atencao: np.ndarray, memoria: dict) -> np.ndarray:
        """Um passo do escritor: devolve as notas (logits) da última posição e atualiza a memória (KV)."""
        entradas = {"inputs_embeds": embutidos, "attention_mask": atencao, **memoria}
        if "position_ids" in self._entradas_escritor:
            inicio = atencao.shape[1] - embutidos.shape[1]
            entradas["position_ids"] = np.arange(inicio, atencao.shape[1], dtype=np.int64)[None]
        saidas = self.escritor.run(None, entradas)
        for nome, valor in zip(self._saidas_escritor[1:], saidas[1:]):
            memoria[nome.replace("present", "past_key_values")] = valor
        return saidas[0][0, -1]

    def converter(self, pagina: pymupdf.Page, progresso: Optional[Progresso] = None,
                  cancelado: Optional[Callable[[], bool]] = None, max_palavras: int = MAX_PALAVRAS,
                  pedido: str = PEDIDO, dividir: bool = True, repeticao_minima: int = 600) -> ResultadoIA:
        inicio = time.monotonic()

        def avisar(texto: str, palavras: int = 0) -> None:
            if cancelado and cancelado():
                raise ConversaoCancelada()
            if progresso:
                progresso(texto, palavras)

        avisar(tr("preparando a imagem..."))
        imagens, linhas, colunas = preparar_imagens(pagina, dividir)
        ids = np.array(self.pedido(linhas, colunas, pedido), dtype=np.int64)
        posicoes = np.nonzero(ids == self.id_imagem)[0]
        if len(posicoes) != imagens.shape[0] * self.por_imagem:
            raise ErroIA(tr("O pedido não bate com o número de imagens (configuração do modelo inesperada)."))
        caracteristicas = self._ver(imagens, avisar)
        del imagens
        embutidos = self.palavras.run(None, {"input_ids": ids[None]})[0]
        embutidos[0, posicoes] = caracteristicas.astype(embutidos.dtype, copy=False)

        memoria = {}
        for camada in range(self.camadas):
            for tipo in ("key", "value"):
                memoria[f"past_key_values.{camada}.{tipo}"] = np.zeros(
                    (1, self.cabecas_kv, 0, self.dim_cabeca), dtype=self._tipo_memoria)
        tipo_atencao = self._entradas_escritor.get("attention_mask", np.int64)
        total = ids.shape[0]
        notas = None
        for comeco in range(0, total, PEDACO_DO_PEDIDO):  # lê o pedido em pedaços (a memória KV acumula)
            avisar("analisando...")
            fim = min(total, comeco + PEDACO_DO_PEDIDO)
            notas = self._escrever(embutidos[:, comeco:fim], np.ones((1, fim), dtype=tipo_atencao), memoria)
        del embutidos

        limite = max(1, min(max_palavras, self.max_posicoes - total - 1))
        escritas: list[int] = []
        completo = repetiu = False
        while True:
            proxima = int(np.argmax(notas))
            if proxima in self.fins:
                completo = True
                break
            escritas.append(proxima)
            if len(escritas) >= limite:
                break
            if len(escritas) % 16 == 0:
                if len(escritas) % 32 == 0:
                    avisar(tr("escrevendo ({v} palavras)...").format(v=len(escritas)), len(escritas))
                if repetindo(escritas, minimo=repeticao_minima):
                    log.warning("A IA começou a repetir o mesmo trecho; parando nesta página")
                    repetiu = True
                    break
            embutido = self.palavras.run(None, {"input_ids": np.array([[proxima]], dtype=np.int64)})[0]
            notas = self._escrever(embutido, np.ones((1, total + len(escritas)), dtype=tipo_atencao), memoria)
        return ResultadoIA(
            indice=getattr(pagina, "number", 0) or 0,
            doctags=self.tokenizador.decodificar(escritas),
            segundos=time.monotonic() - inicio,
            palavras=len(escritas),
            completo=completo,
            repetiu=repetiu,
            quadros=linhas * colunas + 1,
            dispositivo=self.dispositivo,
        )

    def ler_formula(self, folha: "FolhaFormula", progresso: Optional[Progresso] = None,
                    cancelado: Optional[Callable[[], bool]] = None) -> ResultadoIA:
        """Lê a fórmula da folha (veja folha_da_formula) e devolve o LaTeX dentro de <formula>, em doctags."""
        return self.converter(folha.pagina, progresso, cancelado, max_palavras=MAX_PALAVRAS_FORMULA,
                              pedido=PEDIDO_FORMULA, dividir=folha.dividir, repeticao_minima=48)

    def formula(self, pagina: pymupdf.Page, area: pymupdf.Rect, progresso: Optional[Progresso] = None,
                cancelado: Optional[Callable[[], bool]] = None) -> ResultadoIA:
        """Lê a fórmula que está na área (sem giro) da página."""
        resultado = self.ler_formula(folha_da_formula(pagina, area), progresso, cancelado)
        resultado.indice = getattr(pagina, "number", 0) or 0
        return resultado
