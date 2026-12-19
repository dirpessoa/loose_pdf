"""Acesso único ao motor de OCR (carregado uma vez e reaproveitado)."""
from __future__ import annotations

import threading

_motor = None
_motor_placa = None
_motor_ia = None
_trava = threading.Lock()


def motor(usar_placa: bool = False):
    """Devolve o motor de OCR, carregando os modelos na primeira vez (cerca de 1 s).

    Se a escolha de usar a placa de vídeo mudar, o motor é carregado de novo.
    """
    global _motor, _motor_placa
    with _trava:
        if _motor is None or _motor_placa != usar_placa:
            from leitor.ocr.motor import MotorOCR  # importa numpy/onnxruntime só quando precisa

            _motor = None
            _motor = MotorOCR(usar_placa=usar_placa)
            _motor_placa = usar_placa
        return _motor


def motor_ia():
    """Devolve o modelo de IA que converte páginas difíceis, carregando na primeira vez (alguns segundos).

    Fica carregado até o programa fechar (ocupa algumas centenas de MB de memória)."""
    global _motor_ia
    with _trava:
        if _motor_ia is None:
            from leitor.ocr.docling import MotorDocling  # importa numpy/onnxruntime só quando precisa

            _motor_ia = MotorDocling()
        return _motor_ia


def placa_instalada() -> bool:
    """O pacote com suporte à placa de vídeo (onnxruntime-directml) está instalado?

    Confere só se o arquivo DirectML.dll existe, sem carregar o onnxruntime,
    para a janela abrir rápido. Se a placa não funcionar na hora, o OCR usa o
    processador sozinho.
    """
    import importlib.util
    from pathlib import Path

    try:
        spec = importlib.util.find_spec("onnxruntime")
    except (ImportError, ValueError):
        return False
    if spec is None or not spec.origin:
        return False
    return (Path(spec.origin).parent / "capi" / "DirectML.dll").is_file()


def placa_disponivel() -> bool:
    """O programa consegue usar a placa de vídeo? (Precisa do onnxruntime-directml.)"""
    try:
        from leitor.ocr.motor import placa_disponivel as disponivel
    except ImportError:
        return False
    return disponivel()


def componentes_instalados() -> bool:
    """numpy e onnxruntime estão instalados? (Vêm com o instalar.bat da versão 0.2.)"""
    import importlib

    try:
        importlib.import_module("numpy")
        importlib.import_module("onnxruntime")
    except ImportError:
        return False
    return True
