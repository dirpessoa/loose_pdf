"""Modelo de significado (embeddings): transforma frases em vetores.

Frases com sentido parecido viram vetores próximos, mesmo sem palavras em
comum ("prazo de entrega" fica perto de "as propostas deverão ser entregues
até sexta"). Assim a busca acha trechos pelo assunto, não só pela palavra.

Modelo: multilingual-e5-small (Microsoft/intfloat, licença MIT), versão
quantizada em 8 bits convertida para ONNX (Xenova). 384 números por trecho.
Roda no processador com o ONNX Runtime; é rápido o bastante para isso.
"""
from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from leitor.busca.tokenizador import TokenizadorUnigram
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

PASTA_PADRAO = Path(__file__).resolve().parent.parent.parent / "modelos" / "busca"
ARQUIVOS = {
    "modelo": ("multilingual-e5-small-int8.onnx", "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193"),
    "tokenizador": ("e5-tokenizer.json", "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"),
}
DIMENSOES = 384
LIMITE_TOKENS = 256  # trechos maiores são cortados (os trechos do índice são menores que isso)


class ErroModeloBusca(Exception):
    pass


def _ler_conferido(caminho: Path, esperado: str) -> bytes:
    if not caminho.is_file():
        raise ErroModeloBusca(tr("Arquivo do modelo de busca não encontrado: {name}").format(name=caminho.name))
    dados = caminho.read_bytes()
    if hashlib.sha256(dados).hexdigest() != esperado:
        raise ErroModeloBusca(
            tr("O arquivo {name} não confere com a versão esperada (corrompido ou trocado). Reinstale o programa.").format(name=caminho.name)
        )
    return dados


def disponivel(pasta: Optional[Path] = None) -> bool:
    pasta = Path(pasta) if pasta else PASTA_PADRAO
    return all((pasta / nome).is_file() for nome, _ in ARQUIVOS.values())


class ModeloSignificado:
    dimensoes = DIMENSOES
    # muda quando o modelo muda: os vetores guardados na memória deixam de valer
    identidade = f"multilingual-e5-small-int8:{ARQUIVOS['modelo'][1][:16]}"

    def __init__(self, pasta: Optional[Path] = None, threads: int = 0):
        import onnxruntime as ort

        pasta = Path(pasta) if pasta else PASTA_PADRAO
        modelo = _ler_conferido(pasta / ARQUIVOS["modelo"][0], ARQUIVOS["modelo"][1])
        tokenizador = _ler_conferido(pasta / ARQUIVOS["tokenizador"][0], ARQUIVOS["tokenizador"][1])
        self.tokenizador = TokenizadorUnigram.de_texto(tokenizador.decode("utf-8"))
        opcoes = ort.SessionOptions()
        total = os.cpu_count() or 2
        opcoes.intra_op_num_threads = threads or max(1, min(8, total - 1))
        opcoes.inter_op_num_threads = 1
        opcoes.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        opcoes.log_severity_level = 3
        # o modelo é quantizado em 8 bits: o processador é o lugar certo para ele
        self._sessao = ort.InferenceSession(modelo, opcoes, providers=["CPUExecutionProvider"])
        self._entradas = {e.name for e in self._sessao.get_inputs()}
        log.info("Modelo de significado carregado (%d threads)", opcoes.intra_op_num_threads)

    def vetores(
        self,
        textos: list[str],
        tipo: str = "passage",
        lote: int = 16,
        cancelado: Optional[Callable[[], bool]] = None,
        progresso: Optional[Callable[[int, int], None]] = None,
    ) -> np.ndarray:
        """Vetores normalizados (N, 384). `tipo`: "query" para a pergunta, "passage" para os trechos."""
        if not textos:
            return np.zeros((0, DIMENSOES), np.float32)
        codigos = [self.tokenizador.codificar(f"{tipo}: {t}", LIMITE_TOKENS) for t in textos]
        ordem = sorted(range(len(codigos)), key=lambda i: len(codigos[i]))
        saida = np.zeros((len(codigos), DIMENSOES), np.float32)
        feitos = 0
        for k in range(0, len(ordem), lote):
            if cancelado and cancelado():
                raise InterruptedError("cancelado")
            indices = ordem[k : k + lote]
            maior = max(len(codigos[i]) for i in indices)
            ids = np.full((len(indices), maior), TokenizadorUnigram.PREENCHER, np.int64)
            mascara = np.zeros((len(indices), maior), np.int64)
            for linha, i in enumerate(indices):
                ids[linha, : len(codigos[i])] = codigos[i]
                mascara[linha, : len(codigos[i])] = 1
            entradas = {"input_ids": ids, "attention_mask": mascara}
            if "token_type_ids" in self._entradas:
                entradas["token_type_ids"] = np.zeros_like(ids)
            estados = self._sessao.run(None, entradas)[0]  # (lote, tokens, 384)
            peso = mascara[:, :, None].astype(np.float32)
            medias = (estados * peso).sum(axis=1) / np.maximum(peso.sum(axis=1), 1e-9)
            medias /= np.maximum(np.linalg.norm(medias, axis=1, keepdims=True), 1e-12)
            saida[indices] = medias
            feitos += len(indices)
            if progresso:
                progresso(feitos, len(codigos))
        return saida
