"""Teste do OCR, usado pelo instalador e pelo diagnostico.bat.

Uso: python -m leitor.ocr.verificar [--gravar]

1. Confere os componentes (numpy, onnxruntime) e a integridade dos modelos.
2. Lê uma página de teste no processador.
3. Se houver placa de vídeo, lê a mesma página nela e compara: a placa só
   é indicada se ler igual e for mais rápida. Com --gravar (o instalador
   usa), a escolha vai para as configurações do programa; dá para mudar
   depois no menu OCR.

Termina com código 0 se o OCR funcionou.
"""
from __future__ import annotations

import difflib
import sys
import time

LINHAS = [
    "Relatório de conferência do OCR",
    "A comissão analisou as propostas recebidas até o dia 14 de março.",
    "O valor total estimado é de R$ 1.234,56, já incluídos os impostos.",
    "Ação, coração, informação e condição devem ser lidas com acento.",
    "As reuniões ocorrerão às terças-feiras, no auditório do 3º andar.",
    "Documentos pendentes: certidão negativa, contrato social e procuração.",
    "Prazo para recurso: cinco dias úteis após a publicação do resultado.",
    "Telefone para contato: (41) 3333-4444, das 8h às 17h.",
    "Último aviso: não serão aceitas propostas enviadas por e-mail.",
]


def _pagina_teste():
    import pymupdf

    doc = pymupdf.open()
    pagina = doc.new_page(width=595, height=420)
    y = 50
    for i, linha in enumerate(LINHAS):
        pagina.insert_text((40, y), linha, fontname="helv", fontsize=15 if i == 0 else 11)
        y += 30 if i == 0 else 22
    return doc, pagina


def _ler(motor, pagina, vezes: int = 2) -> tuple[str, float]:
    """Lê a página `vezes` vezes; o tempo é o da última (a primeira prepara o terreno)."""
    texto, segundos = "", 0.0
    for _ in range(vezes):
        inicio = time.perf_counter()
        resultado = motor.ler_pagina(pagina)
        segundos = time.perf_counter() - inicio
        texto = resultado.texto.strip()
    return texto, segundos


def _gravar_escolha(usar_placa: bool) -> None:
    try:
        from PySide6.QtCore import QSettings

        from leitor import IDENTIFICADOR

        config = QSettings(IDENTIFICADOR, IDENTIFICADOR)
        config.setValue("ocr/usar_placa", bool(usar_placa))
        config.sync()
    except Exception as erro:  # noqa: BLE001
        print(f"(não consegui gravar a escolha nas configurações: {erro})")


def main(argumentos: list[str] | None = None) -> int:
    gravar = "--gravar" in (sys.argv[1:] if argumentos is None else argumentos)
    try:
        sys.stdout.reconfigure(errors="replace")  # nunca quebrar por causa de um caractere
    except (AttributeError, ValueError):
        pass
    try:
        import numpy
        import onnxruntime
    except ImportError as erro:
        print(f"OCR: FALTA COMPONENTE ({erro}). Rode o instalar.bat de novo.")
        return 2
    print(f"numpy {numpy.__version__} | onnxruntime {onnxruntime.__version__} | provedores: {onnxruntime.get_available_providers()}")

    from leitor.ocr.modelos import ErroModelo
    from leitor.ocr.motor import MotorOCR, placa_disponivel

    inicio = time.perf_counter()
    try:
        processador = MotorOCR(usar_placa=False)
    except ErroModelo as erro:
        print(f"OCR: PROBLEMA NOS MODELOS: {erro}")
        return 3
    print(f"modelos carregados e conferidos em {time.perf_counter() - inicio:.1f}s")

    _doc, pagina = _pagina_teste()
    texto_cpu, tempo_cpu = _ler(processador, pagina)
    print(f"processador: página de teste lida em {tempo_cpu:.2f}s")
    if "coração" not in texto_cpu or "1.234,56" not in texto_cpu:
        print("OCR: A PÁGINA DE TESTE NÃO FOI LIDA DIREITO")
        print(texto_cpu)
        return 4

    usar_placa = False
    try:
        usar_placa = _testar_placa(MotorOCR, placa_disponivel, pagina, texto_cpu, tempo_cpu)
    except Exception as erro:  # noqa: BLE001 - a placa é opcional: o OCR já funcionou no processador
        print(f"A placa de vídeo falhou no teste ({type(erro).__name__}: {erro}): o OCR vai usar o processador.")
    if gravar:
        _gravar_escolha(usar_placa)
    else:
        print("(só teste: a opção do menu OCR não foi mudada)")
    print("OCR OK")
    return 0


def _testar_placa(MotorOCR, placa_disponivel, pagina, texto_cpu: str, tempo_cpu: float) -> bool:
    """Lê a página de teste na placa de vídeo; True se ela deve ser usada."""
    usar_placa = False
    if placa_disponivel():
        placa = MotorOCR(usar_placa=True)
        if placa.na_placa:
            texto_gpu, tempo_gpu = _ler(placa, pagina)
            parecido = difflib.SequenceMatcher(None, texto_cpu, texto_gpu).ratio()
            print(f"placa de vídeo: página de teste lida em {tempo_gpu:.2f}s (texto {parecido * 100:.1f}% igual)")
            if not placa.na_placa:
                print("A placa de vídeo falhou durante o teste: o OCR vai usar o processador.")
            elif parecido < 0.98:
                print("A placa de vídeo leu diferente do processador: o OCR vai usar o processador.")
            elif tempo_gpu > tempo_cpu * 0.9:
                print("A placa de vídeo não foi mais rápida: o OCR vai usar o processador.")
            else:
                usar_placa = True
                print(f"O OCR vai usar a placa de vídeo ({tempo_cpu / max(tempo_gpu, 1e-6):.1f}x mais rápido).")
        else:
            print(f"A placa de vídeo não ativou: o OCR vai usar o processador. {placa.aviso_dispositivo}")
    else:
        print("Sem suporte à placa de vídeo neste computador: o OCR vai usar o processador.")
    return usar_placa


if __name__ == "__main__":
    sys.exit(main())
