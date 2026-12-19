"""Acesso único ao modelo de significado e aos sinônimos (carregados uma vez e reaproveitados)."""
from __future__ import annotations

import importlib.util
import logging
import threading
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

_modelo = None
_trava = threading.Lock()


def motivo_sem_significado() -> str:
    """Vazio se a busca por significado pode funcionar; senão, o motivo em poucas palavras."""
    for nome in ("numpy", "onnxruntime"):
        if importlib.util.find_spec(nome) is None:
            return tr("faltam componentes; rode o instalar.bat de novo")
    from leitor.busca.significado import disponivel

    if not disponivel():
        return tr("o modelo de significado não está na pasta modelos\\busca")
    return ""


def modelo():
    """O modelo de significado (cerca de 1 s para carregar na primeira vez)."""
    global _modelo
    with _trava:
        if _modelo is None:
            from leitor.busca.significado import ModeloSignificado

            _modelo = ModeloSignificado()
        return _modelo


def modelo_carregado():
    """O modelo, se já foi carregado (não carrega)."""
    return _modelo


_sinonimos_falharam = False


def sinonimos():
    """O dicionário de sinônimos, ou None se não estiver disponível (só tenta carregar uma vez)."""
    global _sinonimos_falharam
    if _sinonimos_falharam:
        return None
    from leitor.busca import sinonimos as mod

    try:
        return mod.carregar()
    except Exception:  # noqa: BLE001 - sem sinônimos, a busca segue com as outras partes
        log.exception("Sinônimos indisponíveis")
        _sinonimos_falharam = True
        return None


def radicais_disponiveis() -> bool:
    from leitor.busca.radical import disponivel

    return disponivel()


def limpar_memoria() -> int:
    from leitor.busca.indice import CacheVetores

    return CacheVetores().limpar()


def tamanho_memoria() -> int:
    from leitor.busca.indice import CacheVetores

    return CacheVetores().tamanho()

