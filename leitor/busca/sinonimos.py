"""Sinônimos em português, do dicionário do projeto VERO (LibreOffice).

O arquivo th_pt_BR.dat (formato MyThes) tem, para cada palavra, uma lista de
"sentidos". Cada sentido começa por uma palavra que é sinônimo direto
("prazo" -> "limite", "termo") e segue com os sinônimos *dessa* palavra. Só os
sinônimos diretos são usados: a lista completa mistura sentidos muito
diferentes ("contrato" também é "encolhido", de "contrair") e enche a busca de
resultados sem relação.

O arquivo é conferido pela impressão digital (SHA-256) antes de ser lido.
"""
from __future__ import annotations

import hashlib
import logging
import threading
from pathlib import Path
from typing import Optional

from leitor.busca.texto import sem_acentos, singular
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

PASTA_PADRAO = Path(__file__).resolve().parent.parent.parent / "modelos" / "busca"
ARQUIVO = ("th_pt_BR.dat", "0dae83c0b75e53837ef220431da049c716fa954f99fb77578eebf4e93d261af0")


class ErroSinonimos(Exception):
    pass


class Sinonimos:
    """Consulta de sinônimos diretos, sem diferenciar acentos."""

    def __init__(self, texto: str):
        self._rotulos: dict[str, list[str]] = {}  # palavra sem acento -> sinônimos (com acento)
        linhas = texto.split("\n")
        if not linhas or linhas[0].strip().upper() not in ("UTF-8", "UTF8"):
            raise ErroSinonimos(tr("Arquivo de sinônimos em formato inesperado."))
        i = 1
        total = len(linhas)
        while i < total:
            cabecalho = linhas[i]
            i += 1
            if not cabecalho or "|" not in cabecalho:
                continue
            palavra, _, quantidade = cabecalho.rpartition("|")
            try:
                n = int(quantidade)
            except ValueError:
                continue
            chave = sem_acentos(palavra.strip())
            lista = self._rotulos.setdefault(chave, [])
            for linha in linhas[i : i + n]:
                fim_classe = linha.find(")")
                inicio = fim_classe + 1 if linha.startswith("(") and fim_classe > 0 else 0
                rotulo = linha[inicio:].split("|", 1)[0].strip()
                if rotulo and sem_acentos(rotulo) != chave and rotulo not in lista:
                    lista.append(rotulo)
            i += n
        self._por_singular: dict[str, list[str]] = {}
        for chave in self._rotulos:
            self._por_singular.setdefault(singular(chave), []).append(chave)

    def __len__(self) -> int:
        return len(self._rotulos)

    def de(self, termo: str) -> list[str]:
        """Sinônimos diretos de um termo sem acento ("prazos" acha os de "prazo").

        Procura a palavra como está e depois no singular. Não procura pelo
        radical: "licitação" acabaria achando os sinônimos de "lícito".
        Devolve as palavras com acento.
        """
        termo = sem_acentos(termo)
        if termo in self._rotulos:
            entradas = [termo]
        else:
            entradas = list(self._por_singular.get(singular(termo), []))
        vistos = {termo, singular(termo)}
        saida: list[str] = []
        for entrada in entradas:
            for rotulo in self._rotulos.get(entrada, []):
                chave = sem_acentos(rotulo)
                if chave not in vistos:
                    vistos.add(chave)
                    saida.append(rotulo)
        return saida


_carregado: Optional[Sinonimos] = None
_trava_global = threading.Lock()


def disponivel(pasta: Optional[Path] = None) -> bool:
    return ((Path(pasta) if pasta else PASTA_PADRAO) / ARQUIVO[0]).is_file()


def carregar(pasta: Optional[Path] = None) -> Sinonimos:
    """Lê o dicionário (uma vez por sessão; cerca de 1 s). Confere a impressão digital."""
    global _carregado
    with _trava_global:
        if _carregado is not None and pasta is None:
            return _carregado
        caminho = (Path(pasta) if pasta else PASTA_PADRAO) / ARQUIVO[0]
        if not caminho.is_file():
            raise ErroSinonimos(tr("O dicionário de sinônimos não foi encontrado (modelos/busca/th_pt_BR.dat)."))
        dados = caminho.read_bytes()
        if hashlib.sha256(dados).hexdigest() != ARQUIVO[1]:
            raise ErroSinonimos(tr("O dicionário de sinônimos não confere com a versão esperada (corrompido ou trocado)."))
        sinonimos = Sinonimos(dados.decode("utf-8"))
        log.info("Sinônimos carregados: %d palavras", len(sinonimos))
        if pasta is None:
            _carregado = sinonimos
        return sinonimos
