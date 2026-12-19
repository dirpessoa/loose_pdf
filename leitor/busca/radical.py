"""Radical das palavras em português, para a busca achar variações.

"contrato", "contratos", "contratação" e "contratado" têm o mesmo radical
("contrat"). Usa o algoritmo Snowball (biblioteca snowballstemmer, licença BSD).

O Snowball depende dos acentos ("contratação" -> "contrat", mas "contratacao"
-> "contrataca"). Como quem digita muitas vezes não põe acento, o radical é
calculado sempre a partir da palavra sem acento: primeiro vai para o singular,
depois os finais mais comuns ganham o acento de volta ("-acao" -> "-ação",
"-avel" -> "-ável") e só então entra o Snowball. Assim, com ou sem acento, o
radical é o mesmo.

Se a biblioteca não estiver instalada, o radical é só a forma no singular.
"""
from __future__ import annotations

from functools import lru_cache

from leitor.busca.texto import sem_acentos, singular

try:
    import snowballstemmer

    _snowball = snowballstemmer.stemmer("portuguese")
except Exception:  # noqa: BLE001 - biblioteca opcional (instalada a partir da versão 0.3)
    _snowball = None

# finais sem acento -> com acento (do mais longo para o mais curto)
_ACENTOS_FINAIS = (
    ("acoes", "ações"), ("ucoes", "uções"), ("acao", "ação"), ("ucao", "ução"),
    ("aveis", "áveis"), ("iveis", "íveis"), ("avel", "ável"), ("ivel", "ível"),
    ("ancias", "âncias"), ("encias", "ências"), ("ancia", "ância"), ("encia", "ência"),
    ("logica", "lógica"), ("logico", "lógico"), ("istico", "ístico"), ("istica", "ística"),
)


def disponivel() -> bool:
    """O Snowball está instalado? (Sem ele, as variações são só singular e plural.)"""
    return _snowball is not None


def _com_acento_no_final(termo: str) -> str:
    for final, acentuado in _ACENTOS_FINAIS:
        if termo.endswith(final) and len(termo) > len(final) + 1:
            return termo[: -len(final)] + acentuado
    return termo


@lru_cache(maxsize=200_000)
def radical(termo: str) -> str:
    """Radical de um termo (já sem acento). Números e termos curtos ficam como estão."""
    if len(termo) <= 3 or not termo.isalpha():
        return termo
    base = singular(termo)
    if _snowball is None:
        return base
    return sem_acentos(_snowball.stemWord(_com_acento_no_final(base)))
