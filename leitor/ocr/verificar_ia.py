"""Teste da conversão com IA (Granite-Docling), usado pelo instalador, pelo baixar_ia.bat e pelo diagnostico.bat.

Uso: python -m leitor.ocr.verificar_ia

1. Confere se o modelo foi baixado (pasta modelos\\docling) e a impressão digital de cada arquivo.
2. Converte uma página de teste (título, parágrafo e tabela) no processador e mostra quanto tempo levou.

Termina com código 0 se funcionou ou se o modelo ainda não foi baixado (a IA é opcional:
o resto do programa funciona sem ela).
"""
from __future__ import annotations

import sys
import time

LINHAS_TABELA = [
    ("Item", "Quantidade", "Valor (R$)"),
    ("Papel A4", "10", "250,00"),
    ("Toner", "2", "480,00"),
    ("Grampos", "5", "37,50"),
]


def _pagina_teste():
    import pymupdf

    doc = pymupdf.open()
    pagina = doc.new_page(width=595, height=420)
    pagina.insert_text((50, 60), "Relatório de compras do setor", fontname="hebo", fontsize=18)
    pagina.insert_text((50, 95), "A comissão conferiu os itens recebidos em 14 de março.", fontname="helv", fontsize=11)
    x_colunas = (50, 250, 400)
    y = 140
    for i, linha in enumerate(LINHAS_TABELA):
        for x, texto in zip(x_colunas, linha):
            pagina.insert_text((x + 6, y + 17), texto, fontname="hebo" if i == 0 else "helv", fontsize=11)
        y += 26
    for k in range(len(LINHAS_TABELA) + 1):  # linhas da tabela
        pagina.draw_line((50, 140 + 26 * k), (545, 140 + 26 * k), width=0.8)
    for x in (*x_colunas, 545):
        pagina.draw_line((x, 140), (x, 140 + 26 * len(LINHAS_TABELA)), width=0.8)
    return doc, pagina


def main() -> int:
    try:
        sys.stdout.reconfigure(errors="replace")  # nunca quebrar por causa de um caractere
    except (AttributeError, ValueError):
        pass
    from leitor.ocr import ia

    if not ia.ARQUIVOS:
        print("IA: a conversão com IA ainda não está ativa nesta versão do programa.")
        return 0
    if not ia.baixado():
        print("IA: o modelo ainda não foi baixado (rode o baixar_ia.bat, se quiser usar a conversão com IA).")
        return 0
    try:
        import numpy
        import onnxruntime
    except ImportError as erro:
        print(f"IA: FALTA COMPONENTE ({erro}). Rode o instalar.bat de novo.")
        return 2
    print(f"numpy {numpy.__version__} | onnxruntime {onnxruntime.__version__}")
    from leitor.ocr.docling import MotorDocling

    inicio = time.perf_counter()
    try:
        motor = MotorDocling()
    except ia.ErroIA as erro:
        print(f"IA: PROBLEMA NOS ARQUIVOS DO MODELO: {erro}")
        return 3
    print(f"IA: modelo conferido e carregado em {time.perf_counter() - inicio:.1f} s")
    _doc, pagina = _pagina_teste()
    resultado = motor.converter(pagina)
    texto = resultado.markdown()
    print(f"IA: página de teste convertida em {resultado.segundos:.1f} s no {resultado.dispositivo} "
          f"({resultado.palavras} palavras escritas)")
    if "Toner" not in texto or "480" not in texto or "|" not in texto:
        print("IA: A PÁGINA DE TESTE NÃO FOI CONVERTIDA DIREITO")
        print(texto)
        return 4
    print(texto.strip())
    print("IA OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
