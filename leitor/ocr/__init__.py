"""OCR do Loose PDF: reconhece o texto de páginas escaneadas e imagens.

Partes:
- motor: desenha a página, acha as linhas, reconhece o texto (PP-OCRv6 + ONNX Runtime);
- interpretacao: monta a estrutura (colunas, títulos, listas, tabelas, campos);
- camada_texto: põe o texto invisível no PDF ("tornar pesquisável");
- cache: guarda os resultados no computador para não ler de novo.

numpy e onnxruntime só são importados quando o OCR é usado de fato.
"""

import os as _os
import sys as _sys

_pastas_dll = []


def _preparar_dlls_windows() -> None:
    """O onnxruntime precisa do msvcp140.dll (runtime do Visual C++ da Microsoft).

    Quase todo Windows já tem; se não tiver, usamos a cópia oficial que vem
    dentro do PySide6 (que já faz parte do programa).
    """
    if _sys.platform != "win32":
        return
    try:
        import importlib.util
        from pathlib import Path

        spec = importlib.util.find_spec("PySide6")
        if spec and spec.origin:
            pasta = Path(spec.origin).resolve().parent
            if (pasta / "msvcp140.dll").exists():
                _pastas_dll.append(_os.add_dll_directory(str(pasta)))
    except Exception:  # noqa: BLE001 - se não der, o import do onnxruntime mostra o erro
        pass


_preparar_dlls_windows()
