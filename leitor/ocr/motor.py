"""Motor de OCR: lê o texto de uma página (ou de uma área) do PDF.

Passos:
1. desenha a página como imagem, numa resolução adequada (em geral 200 dpi);
2. acha as linhas de texto (detecção);
3. descobre se a página está deitada ou de cabeça para baixo e, se preciso,
   desenha de novo já girada;
4. recorta cada linha (endireitando linhas inclinadas) e reconhece o texto;
5. devolve linhas e palavras com a posição na página.

Tudo roda no computador, sem internet. Os modelos rodam no processador ou,
se o usuário quiser, na placa de vídeo (DirectML); se a placa falhar, o
motor volta sozinho para o processador.
"""
from __future__ import annotations

import gc
import logging
import math
import os
import time
import traceback
from typing import Callable, Optional

import numpy as np
import onnxruntime as ort
import pymupdf

from leitor.ocr import graficos, modelos
from leitor.ocr.deteccao import Caixa, ParametrosDeteccao, caixas_do_mapa, preparar_imagem
from leitor.ocr.imagem import recortar_quadrilatero
from leitor.ocr.reconhecimento import (
    TextoLinha,
    ajustar_altura,
    decodificar,
    dicionario_de_texto,
    palavras_da_linha,
    preparar_lote,
)
from leitor.ocr.resultado import Linha, MarcaCor, Palavra, ResultadoPagina, novo_quad
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

DPI_PADRAO = 200.0
DPI_MIN = 150.0
DPI_MAX = 300.0
LADO_MAX_PIXELS = 5000
PIXELS_MAX = 22_000_000
LOTE_MAX = 8
LARGURA_LOTE_MAX = 12_000  # soma das larguras (em px) de um lote de reconhecimento


PROVEDOR_PLACA = "DmlExecutionProvider"  # DirectML: placas NVIDIA, AMD e Intel no Windows
OPCOES_PLACA = (
    # "high_performance" escolhe a placa dedicada (NVIDIA) em notebooks que também têm a integrada
    {"performance_preference": "high_performance", "device_filter": "gpu"},
    {},  # versões que não conhecem essas opções: placa padrão
)


class Cancelado(Exception):
    """O usuário cancelou a leitura."""


def threads_sugeridas() -> int:
    total = os.cpu_count() or 2
    return max(1, min(8, total - 1))


def _girar_quad(quad: np.ndarray, k: int) -> np.ndarray:
    """Cantos no sentido da escrita depois de girar o recorte k x 90° (anti-horário)."""
    sup_esq, sup_dir, inf_dir, inf_esq = quad
    k %= 4
    if k == 0:
        return quad
    if k == 1:
        return np.array([sup_dir, inf_dir, inf_esq, sup_esq])
    if k == 2:
        return np.array([inf_dir, inf_esq, sup_esq, sup_dir])
    return np.array([inf_esq, sup_esq, sup_dir, inf_dir])


class _Desenho:
    """Imagem da página e a conta para voltar dos pixels para a página."""

    def __init__(self, pagina: pymupdf.Page, zoom: float, giro: int, area: Optional[pymupdf.Rect]):
        base = pymupdf.Matrix(zoom, zoom).prerotate(giro)
        matriz = pagina.derotation_matrix * base
        # sem anotações: notas e realces do usuário não devem atrapalhar a leitura
        pix = pagina.get_pixmap(matrix=matriz, clip=area, alpha=False, colorspace=pymupdf.csRGB, annots=False)
        self.rgb = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)
        self.origem = (pix.x, pix.y)
        inversa = ~base
        self._m = (inversa.a, inversa.b, inversa.c, inversa.d, inversa.e, inversa.f)
        self.zoom = zoom
        self.giro = giro

    def para_pagina(self, pontos: np.ndarray) -> np.ndarray:
        """Pontos em pixels (N, 2) -> pontos na página sem giro de exibição."""
        a, b, c, d, e, f = self._m
        x = pontos[:, 0] + self.origem[0]
        y = pontos[:, 1] + self.origem[1]
        return np.stack([a * x + c * y + e, b * x + d * y + f], axis=1)


def placa_disponivel() -> bool:
    """O ONNX Runtime instalado sabe usar a placa de vídeo (DirectML, no Windows)?"""
    try:
        return PROVEDOR_PLACA in ort.get_available_providers()
    except Exception:  # noqa: BLE001
        return False


class MotorOCR:
    def __init__(self, pasta_modelos=None, threads: Optional[int] = None, usar_placa: bool = False):
        arquivos = modelos.carregar(pasta_modelos)
        self._modelo_det = arquivos.deteccao
        self._modelo_rec = arquivos.reconhecimento
        self._threads = threads or threads_sugeridas()
        self._caracteres = dicionario_de_texto(arquivos.dicionario)
        self.parametros = ParametrosDeteccao()
        self.na_placa = False
        self.aviso_dispositivo = ""
        if usar_placa and placa_disponivel():
            for opcoes_placa in OPCOES_PLACA:
                try:
                    self._criar_sessoes(opcoes_placa)
                    self._aquecer()
                    self.na_placa = True
                    break
                except Exception as erro:  # noqa: BLE001 - tenta o próximo jeito, ou o processador
                    log.warning("Placa de vídeo não ativou com %s: %s", opcoes_placa, erro)
                    self.aviso_dispositivo = tr("A placa de vídeo não funcionou; o OCR está usando o processador.")
        if not self.na_placa:
            self._criar_sessoes(None)
        else:
            self.aviso_dispositivo = ""
        log.info("Motor de OCR carregado: %s (%d threads)", self.dispositivo, self._threads)

    @property
    def dispositivo(self) -> str:
        return tr("placa de vídeo") if self.na_placa else "processador"

    def _criar_sessoes(self, opcoes_placa: Optional[dict]) -> None:
        """Cria as sessões do ONNX Runtime; `opcoes_placa=None` usa só o processador."""
        opcoes = ort.SessionOptions()
        opcoes.intra_op_num_threads = self._threads
        opcoes.inter_op_num_threads = 1
        opcoes.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        opcoes.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        opcoes.log_severity_level = 3
        if opcoes_placa is None:
            provedores = ["CPUExecutionProvider"]
        else:
            opcoes.enable_mem_pattern = False  # exigência do DirectML
            provedores = [(PROVEDOR_PLACA, opcoes_placa), "CPUExecutionProvider"]
        det = ort.InferenceSession(self._modelo_det, opcoes, providers=provedores)
        rec = ort.InferenceSession(self._modelo_rec, opcoes, providers=provedores)
        if opcoes_placa is not None and PROVEDOR_PLACA not in det.get_providers():
            raise RuntimeError(tr("o DirectML não foi ativado"))
        self._det, self._rec = det, rec

    def _aquecer(self) -> None:
        """Primeira execução, com imagens pequenas: prepara a placa e revela erros logo."""
        self._det.run(None, {"x": np.zeros((1, 3, 64, 64), np.float32)})
        self._rec.run(None, {"x": np.zeros((1, 3, 48, 320), np.float32)})

    def _rodar(self, qual: str, tensor: np.ndarray) -> np.ndarray:
        """Roda um dos modelos; se a placa falhar no meio, passa para o processador e repete."""
        try:
            sessao = self._det if qual == "det" else self._rec
            return sessao.run(None, {"x": tensor})[0]
        except Exception:
            if not self.na_placa:
                raise
            # o texto do erro, e não o erro: um registro que guardasse o erro seguraria as sessões da placa
            log.error("Falha na placa de vídeo; o OCR continua no processador\n%s", traceback.format_exc())
        # Fora do except: o erro (e o que ele segura) já foi solto. As sessões da placa saem da memória antes de
        # abrir as do processador; com a memória cheia (o "bad allocation" da placa), abrir as duas juntas falha.
        self.na_placa = False
        self.aviso_dispositivo = tr("A placa de vídeo falhou durante a leitura; o OCR passou para o processador.")
        sessao = None
        self._det = self._rec = None
        gc.collect()
        self._criar_sessoes(None)
        sessao = self._det if qual == "det" else self._rec
        return sessao.run(None, {"x": tensor})[0]

    # ------------------------------------------------------------ básicos

    def detectar(self, rgb: np.ndarray) -> list[Caixa]:
        altura, largura = rgb.shape[:2]
        tensor = preparar_imagem(rgb)
        mapa = self._rodar("det", tensor)[0, 0][:altura, :largura]
        return caixas_do_mapa(mapa, self.parametros)

    def reconhecer(self, recortes: list[np.ndarray], cancelado: Optional[Callable[[], bool]] = None) -> list[TextoLinha]:
        """Reconhece o texto de recortes já endireitados (texto na horizontal)."""
        if not recortes:
            return []
        ajustados = [ajustar_altura(r) for r in recortes]
        ordem = sorted(range(len(ajustados)), key=lambda i: ajustados[i].shape[1])
        saida: list[Optional[TextoLinha]] = [None] * len(ajustados)
        lote: list[int] = []

        def processar(indices: list[int]):
            if cancelado and cancelado():
                raise Cancelado()
            tensor, larguras = preparar_lote([ajustados[i] for i in indices])
            probabilidades = self._rodar("rec", tensor)
            textos = decodificar(
                probabilidades, larguras, [recortes[i].shape[1] for i in indices], self._caracteres, tensor.shape[3]
            )
            for i, texto in zip(indices, textos):
                saida[i] = texto

        for i in ordem:
            largura = max(320, ajustados[i].shape[1])
            if lote and (len(lote) >= LOTE_MAX or largura * (len(lote) + 1) > LARGURA_LOTE_MAX):
                processar(lote)
                lote = []
            lote.append(i)
        if lote:
            processar(lote)
        return [s for s in saida if s is not None]

    @staticmethod
    def recortar(rgb: np.ndarray, quad: np.ndarray, largura: float, altura: float) -> np.ndarray:
        return recortar_quadrilatero(rgb, quad, max(1, int(round(largura))), max(1, int(round(altura))))

    # ------------------------------------------------------- resolução

    @staticmethod
    def dpi_sugerido(pagina: pymupdf.Page, area: Optional[pymupdf.Rect] = None) -> tuple[float, Optional[float]]:
        """Resolução para o OCR e a resolução da imagem escaneada (se houver).

        Páginas escaneadas usam a resolução original da imagem (entre 150 e
        300 dpi). Páginas digitais usam 200 dpi.
        """
        alvo = pymupdf.Rect(area) if area else pagina.rect
        area_alvo = max(1.0, alvo.width * alvo.height)
        nativa = None
        melhor = 0.0
        try:
            imagens = pagina.get_image_info()
        except Exception:  # noqa: BLE001 - página estranha: segue sem a informação
            imagens = []
        for info in imagens:
            caixa = pymupdf.Rect(info.get("bbox", (0, 0, 0, 0)))
            if caixa.is_empty or info.get("width", 0) <= 0:
                continue
            # a caixa da imagem vem no sistema sem giro; o alvo, no de exibição
            caixa_exibida = caixa * pagina.rotation_matrix
            comum = caixa_exibida & alvo
            if comum.is_empty:
                continue
            cobertura = (comum.width * comum.height) / area_alvo
            if cobertura > melhor:
                melhor = cobertura
                area_pt = max(1e-6, caixa.width * caixa.height)
                nativa = math.sqrt(info["width"] * info["height"] / area_pt) * 72
        if nativa and melhor >= 0.4:
            if area is not None and nativa < DPI_MIN:
                # imagem de baixa resolução (ex.: print de tela): ampliar ajuda a achar o texto
                dpi = float(np.clip(nativa * 2, 200.0, 400.0))
            else:
                dpi = float(np.clip(nativa, DPI_MIN, DPI_MAX))
        else:
            dpi = DPI_PADRAO if area is None else 300.0
            nativa = None if melhor < 0.4 else nativa
        largura_px = alvo.width * dpi / 72
        altura_px = alvo.height * dpi / 72
        fator = min(1.0, LADO_MAX_PIXELS / max(largura_px, altura_px), math.sqrt(PIXELS_MAX / max(1.0, largura_px * altura_px)))
        return dpi * fator, nativa

    # -------------------------------------------------------- orientação

    def _escolher_giro(self, rgb: np.ndarray, caixas: list[Caixa]) -> int:
        """Giro horário (0, 90, 180 ou 270) que deixa a maior parte do texto em pé."""
        longas = [c for c in caixas if max(c.largura, c.altura) >= 3 * min(c.largura, c.altura)]
        if not longas:
            return 0
        peso_horizontal = sum(c.largura * c.altura for c in longas if c.largura >= c.altura)
        peso_vertical = sum(c.largura * c.altura for c in longas if c.altura > c.largura)
        vertical = peso_vertical > peso_horizontal
        amostra = [c for c in longas if (c.altura > c.largura) == vertical]
        amostra.sort(key=lambda c: -max(c.largura, c.altura))
        amostra = amostra[:6]
        recortes = [self.recortar(rgb, c.quad(), c.largura, c.altura) for c in amostra]
        if vertical:
            opcoes = ((1, 270), (3, 90))
        else:
            opcoes = ((0, 0), (2, 180))
        notas = []
        for k, giro in opcoes:
            textos = self.reconhecer([np.ascontiguousarray(np.rot90(r, k)) for r in recortes])
            nota = sum(t.confianca * len(t.texto.strip()) for t in textos)
            notas.append((nota, giro))
        notas.sort(reverse=True)
        return notas[0][1]

    # ------------------------------------------------------------ página

    def ler_pagina(
        self,
        pagina: pymupdf.Page,
        area: Optional[pymupdf.Rect] = None,
        dpi: Optional[float] = None,
        cancelado: Optional[Callable[[], bool]] = None,
    ) -> ResultadoPagina:
        """Lê o texto da página inteira ou só da `area`.

        A área usa o mesmo sistema do resto do programa: coordenadas da página
        sem o giro de exibição.
        """
        inicio = time.perf_counter()
        area_exibida = None
        if area is not None:
            area = pymupdf.Rect(area)
            area_exibida = (area * pagina.rotation_matrix) & pagina.rect
            if area_exibida.is_empty:
                raise ValueError(tr("A área escolhida está fora da página."))
        dpi_auto, nativa = self.dpi_sugerido(pagina, area_exibida)
        dpi = dpi or dpi_auto
        zoom = dpi / 72
        largura, altura = pagina.cropbox.width, pagina.cropbox.height
        resultado = ResultadoPagina(pagina.number, round(largura, 2), round(altura, 2), dpi=dpi)
        if area is not None:
            resultado.area = (round(area.x0, 2), round(area.y0, 2), round(area.x1, 2), round(area.y1, 2))
        area = area_exibida

        def conferir():
            if cancelado and cancelado():
                raise Cancelado()

        desenho = _Desenho(pagina, zoom, 0, area)
        conferir()
        caixas = self.detectar(desenho.rgb)
        conferir()
        if not caixas:
            resultado.avisos.append(tr("Nenhum texto encontrado."))
            resultado.segundos = time.perf_counter() - inicio
            return resultado
        giro = self._escolher_giro(desenho.rgb, caixas)
        if giro:
            conferir()
            desenho = _Desenho(pagina, zoom, giro, area)
            caixas = self.detectar(desenho.rgb)
        resultado.giro_texto = giro

        # inclinação média das linhas compridas (só informativa: cada linha é endireitada)
        compridas = [c for c in caixas if c.largura > 4 * c.altura]
        if compridas:
            angulos = np.array([c.angulo for c in compridas])
            pesos = np.array([c.largura for c in compridas])
            resultado.inclinacao = float(np.average(angulos, weights=pesos))

        # recortes; caixas em pé (texto vertical numa página normal) testam os dois sentidos
        recortes, quads, verticais = [], [], []
        for caixa in caixas:
            quad = caixa.quad()
            recorte = self.recortar(desenho.rgb, quad, caixa.largura, caixa.altura)
            if caixa.altura > 2.5 * caixa.largura and caixa.altura > 40:
                verticais.append(len(recortes))
            recortes.append(recorte)
            quads.append(quad)
        conferir()
        textos = self.reconhecer(recortes, cancelado)
        if verticais:
            for k in (1, 3):
                girados = [np.ascontiguousarray(np.rot90(recortes[i], k)) for i in verticais]
                novos = self.reconhecer(girados, cancelado)
                for i, novo in zip(verticais, novos):
                    atual = textos[i]
                    if novo.confianca * len(novo.texto) > atual.confianca * len(atual.texto) * 1.05:
                        textos[i] = novo
                        quads[i] = _girar_quad(caixas[i].quad(), k)

        # monta o resultado em coordenadas da página
        for texto, quad in zip(textos, quads):
            if not texto.texto.strip():
                continue
            linha_quad = desenho.para_pagina(quad)
            palavras = []
            sup_esq, sup_dir, inf_dir, inf_esq = quad
            comprimento = max(1e-6, texto.largura_recorte)
            for palavra, conf, x0, x1 in palavras_da_linha(texto):
                u0, u1 = x0 / comprimento, x1 / comprimento
                pq = np.array(
                    [
                        sup_esq + u0 * (sup_dir - sup_esq),
                        sup_esq + u1 * (sup_dir - sup_esq),
                        inf_esq + u1 * (inf_dir - inf_esq),
                        inf_esq + u0 * (inf_dir - inf_esq),
                    ]
                )
                palavras.append(Palavra(palavra, novo_quad(desenho.para_pagina(pq)), conf))
            resultado.linhas.append(Linha(texto.texto.strip(), novo_quad(linha_quad), texto.confianca, palavras))

        resultado.ordenar_linhas()
        self._graficos(resultado, desenho)
        self._avisos(resultado, nativa)
        resultado.dispositivo = self.dispositivo
        resultado.segundos = time.perf_counter() - inicio
        return resultado

    @staticmethod
    def _graficos(resultado: ResultadoPagina, desenho: "_Desenho"):
        """Linhas retas e marcas coloridas da imagem, já em coordenadas da página."""
        try:
            segmentos = graficos.segmentos_retos(desenho.rgb)
            marcas = graficos.marcas_coloridas(desenho.rgb)
        except Exception:  # noqa: BLE001 - análise opcional: não pode derrubar o OCR
            log.exception("Falha ao analisar elementos gráficos")
            return
        for s in segmentos[:2000]:
            if s.horizontal:
                meio = (s.y0 + s.y1) / 2
                pontos = np.array([[s.x0, meio], [s.x1, meio]])
            else:
                meio = (s.x0 + s.x1) / 2
                pontos = np.array([[meio, s.y0], [meio, s.y1]])
            (xa, ya), (xb, yb) = desenho.para_pagina(pontos)
            resultado.segmentos.append((round(float(xa), 2), round(float(ya), 2), round(float(xb), 2), round(float(yb), 2)))
        for m in marcas[:300]:
            pontos = np.array([[m.x0, m.y0], [m.x1, m.y0], [m.x1, m.y1], [m.x0, m.y1]])
            resultado.marcas.append(MarcaCor(m.cor, novo_quad(desenho.para_pagina(pontos)), m.moldura, m.clara))

    @staticmethod
    def _avisos(resultado: ResultadoPagina, nativa: Optional[float]):
        if not resultado.linhas:
            resultado.avisos.append(tr("Nenhum texto encontrado."))
            return
        if nativa:
            alturas = sorted(l.altura for l in resultado.linhas)
            mediana_px = alturas[len(alturas) // 2] * nativa / 72
            if mediana_px < 16:
                resultado.avisos.append(
                    tr("Resolução baixa (cerca de {nativa:.0f} dpi): o texto pode ter erros.").format(nativa=nativa)
                )
        if resultado.confianca < 0.85:
            resultado.avisos.append(tr("Muitas palavras duvidosas: confira o texto."))
