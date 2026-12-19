"""Separação do texto em pedaços (tokens) para o modelo de significado.

O modelo multilingual-e5 usa o vocabulário do XLM-RoBERTa (250 mil pedaços,
modelo "Unigram"). Esta é uma implementação em Python puro do mesmo
algoritmo usado pela biblioteca "tokenizers" da Hugging Face:

1. normalização: forma NFKC do Unicode e espaços repetidos viram um só;
2. cada palavra ganha o marcador "▁" no começo;
3. cada palavra é dividida nos pedaços do vocabulário que somam a maior
   nota (algoritmo de Viterbi); o que não existir no vocabulário vira <unk>.

Foi conferida contra a biblioteca oficial nos testes (as diferenças só
aparecem em caracteres raros, e não mudam o resultado da busca).
"""
from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

MARCADOR = "▁"
ESPACOS = re.compile(r" {2,}")
CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class TokenizadorUnigram:
    INICIO = 0  # <s>
    PREENCHER = 1  # <pad>
    FIM = 2  # </s>
    DESCONHECIDO = 3  # <unk>

    def __init__(self, dados: dict):
        modelo = dados["model"]
        if modelo.get("type") != "Unigram":
            raise ValueError("tokenizer.json não é do tipo Unigram")
        vocabulario = modelo["vocab"]
        self._ids = {}
        self._notas = []
        for indice, (pedaco, nota) in enumerate(vocabulario):
            self._ids.setdefault(pedaco, indice)
            self._notas.append(float(nota))
        self.DESCONHECIDO = int(modelo.get("unk_id", 3))
        especiais = {a["content"] for a in dados.get("added_tokens", [])}
        for especial in especiais:
            self._ids.pop(especial, None)  # especiais não aparecem no meio do texto
        self._maior = max(len(p) for p in self._ids)
        self._nota_desconhecido = min(self._notas) - 10.0
        self.tamanho_vocabulario = len(vocabulario)

    @classmethod
    def de_arquivo(cls, caminho: Path) -> "TokenizadorUnigram":
        return cls(json.loads(Path(caminho).read_text(encoding="utf-8")))

    @classmethod
    def de_texto(cls, texto: str) -> "TokenizadorUnigram":
        return cls(json.loads(texto))

    # --------------------------------------------------------------- partes
    @staticmethod
    def normalizar(texto: str) -> str:
        texto = unicodedata.normalize("NFKC", texto)
        texto = CONTROLE.sub("", texto)
        texto = texto.replace("\t", " ").replace("\n", " ").replace("\r", " ")
        return ESPACOS.sub(" ", texto)

    def _palavras(self, texto: str) -> list[str]:
        """Pré-separação "Metaspace": espaço vira ▁ e cada palavra começa com ▁."""
        texto = MARCADOR + texto.replace(" ", MARCADOR)
        palavras = []
        atual = ""
        for caractere in texto:
            if caractere == MARCADOR and atual:
                palavras.append(atual)
                atual = ""
            atual += caractere
        if atual:
            palavras.append(atual)
        return palavras

    @lru_cache(maxsize=200_000)
    def _dividir(self, palavra: str) -> tuple[int, ...]:
        """Melhor divisão da palavra em pedaços do vocabulário (Viterbi)."""
        n = len(palavra)
        menos_infinito = float("-inf")
        melhor = [menos_infinito] * (n + 1)
        melhor[0] = 0.0
        volta: list = [None] * (n + 1)
        ids = self._ids
        notas = self._notas
        for fim in range(1, n + 1):
            inicio_min = max(0, fim - self._maior)
            for inicio in range(inicio_min, fim):
                base = melhor[inicio]
                if base == menos_infinito:
                    continue
                indice = ids.get(palavra[inicio:fim])
                if indice is not None:
                    total = base + notas[indice]
                    if total > melhor[fim]:
                        melhor[fim] = total
                        volta[fim] = (inicio, indice)
            if volta[fim] is None and melhor[fim - 1] != menos_infinito:
                # caractere fora do vocabulário
                melhor[fim] = melhor[fim - 1] + self._nota_desconhecido
                volta[fim] = (fim - 1, self.DESCONHECIDO)
        pedacos = []
        posicao = n
        while posicao > 0:
            inicio, indice = volta[posicao]
            pedacos.append(indice)
            posicao = inicio
        pedacos.reverse()
        # desconhecidos seguidos viram um só (como na biblioteca oficial)
        juntos = []
        for indice in pedacos:
            if indice == self.DESCONHECIDO and juntos and juntos[-1] == self.DESCONHECIDO:
                continue
            juntos.append(indice)
        return tuple(juntos)

    # -------------------------------------------------------------- público
    def codificar(self, texto: str, limite: int = 512) -> list[int]:
        """Texto -> lista de ids, com <s> no começo e </s> no fim (até `limite` ids)."""
        texto = self.normalizar(texto).strip()
        ids = [self.INICIO]
        if texto:
            for palavra in self._palavras(texto):
                ids.extend(self._dividir(palavra))
                if len(ids) >= limite - 1:
                    break
        ids = ids[: limite - 1]
        ids.append(self.FIM)
        return ids
