"""Permite abrir o programa com:  python -m leitor [arquivo.pdf]

Se algo impedir o programa de abrir (por exemplo, uma biblioteca que não carrega),
o erro fica em logs\\erro_ao_iniciar.txt e aparece numa caixa de mensagem.
Uma queda grave (sem mensagem de erro do Python) fica em logs\\falha_grave.txt.
(A pasta logs fica na pasta do programa; no pacote da Microsoft Store, em %LOCALAPPDATA%\\LoosePDF.)
"""

import faulthandler
import sys
import traceback
from leitor.idioma import tr  # noqa: E402
from leitor.locais import pasta_de_logs

PASTA_LOGS = pasta_de_logs()


def _avisar(texto: str) -> None:
    try:
        PASTA_LOGS.mkdir(parents=True, exist_ok=True)
        (PASTA_LOGS / "erro_ao_iniciar.txt").write_text(texto, encoding="utf-8")
    except OSError:
        pass
    # No teste do instalador (--diagnostico) não abre a caixa, para não travar a instalação.
    if sys.platform == "win32" and "--diagnostico" not in sys.argv:
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None,
                tr("O Loose PDF não conseguiu abrir.\n\n")
                + texto[-1200:]
                + tr("\n\nDetalhes em {arquivo}").format(arquivo=PASTA_LOGS / "erro_ao_iniciar.txt"),
                "Loose PDF",
                0x10,
            )
        except Exception:
            pass


_arquivo_falha = None
try:
    PASTA_LOGS.mkdir(parents=True, exist_ok=True)
    _arquivo_falha = open(PASTA_LOGS / "falha_grave.txt", "w", encoding="utf-8")
    faulthandler.enable(file=_arquivo_falha)
except OSError:
    pass

def _limpar_arquivo_de_queda() -> None:
    """Na saída sem queda, o arquivo fica vazio: apaga."""
    if _arquivo_falha is None:
        return
    faulthandler.disable()
    _arquivo_falha.close()
    try:
        caminho = PASTA_LOGS / "falha_grave.txt"
        if caminho.stat().st_size == 0:
            caminho.unlink()
    except OSError:
        pass


try:
    from leitor.app import main
except Exception:
    _avisar(traceback.format_exc())
    _limpar_arquivo_de_queda()
    raise SystemExit(1)

codigo = main()
_limpar_arquivo_de_queda()
raise SystemExit(codigo)
