"""Teste de fumaça: exportar o texto em Markdown pela janela, com o OCR de verdade (sem tela).

Uso: python testes/fumaca_exportar.py <pasta_de_saida>

Monta um "manual" com um print de tela (janela de sistema com campos e um botão
destacado em vermelho), marcadores em dois níveis e uma página escaneada; exporta
pela janela com as imagens descritas e confere o arquivo .md.
"""
from __future__ import annotations

import io
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pymupdf  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

erros: list[str] = []
FONTE = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONTE_NEGRITO = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def gancho(tipo, valor, rastro):
    import traceback

    erros.append("".join(traceback.format_exception(tipo, valor, rastro)))


def print_de_tela() -> bytes:
    """Uma janela de sistema desenhada: barra de título, três campos e o botão Salvar em destaque."""
    from PIL import Image, ImageDraw, ImageFont

    fonte = ImageFont.truetype(FONTE, 30)
    negrito = ImageFont.truetype(FONTE_NEGRITO, 34)
    img = Image.new("RGB", (1400, 820), (245, 246, 248))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 1400, 80), fill=(40, 70, 140))
    d.text((30, 20), "Cadastro de Clientes", font=negrito, fill=(255, 255, 255))
    for k, (rotulo, valor) in enumerate((("Nome:", "Maria Oliveira"), ("CPF:", "123.456.789-00"),
                                          ("Cidade:", "Curitiba"))):
        y = 150 + 110 * k
        d.text((60, y + 12), rotulo, font=fonte, fill=(20, 20, 20))
        d.rectangle((260, y, 900, y + 60), fill=(255, 255, 255), outline=(150, 150, 150), width=2)
        d.text((280, y + 12), valor, font=fonte, fill=(20, 20, 20))
    d.rectangle((60, 560, 300, 630), fill=(225, 228, 235), outline=(120, 120, 120), width=2)
    d.text((110, 575), "Salvar", font=fonte, fill=(0, 0, 0))
    d.rectangle((48, 548, 312, 642), outline=(220, 20, 20), width=8)  # destaque vermelho do manual
    d.rectangle((360, 560, 600, 630), fill=(225, 228, 235), outline=(120, 120, 120), width=2)
    d.text((405, 575), "Cancelar", font=fonte, fill=(0, 0, 0))
    saida = io.BytesIO()
    img.save(saida, format="PNG")
    return saida.getvalue()


def pagina_escaneada() -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1240, 1754), (250, 250, 247))
    d = ImageDraw.Draw(img)
    d.text((120, 150), "RELATÓRIO DE VISITA", font=ImageFont.truetype(FONTE_NEGRITO, 54), fill=(10, 10, 10))
    fonte = ImageFont.truetype(FONTE, 34)
    for k, linha in enumerate(("A equipe visitou a obra na segunda-feira.",
                               "Foram encontradas infiltrações na cobertura.",
                               "O reparo deve ser feito antes das chuvas.")):
        d.text((120, 300 + 60 * k), linha, font=fonte, fill=(20, 20, 20))
    saida = io.BytesIO()
    img.save(saida, format="PNG")
    return saida.getvalue()


def criar_manual(caminho: Path) -> None:
    doc = pymupdf.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((60, 90), "1 Cadastro de clientes", fontname="hebo", fontsize=18)
    p.insert_text((60, 125), "Para cadastrar um cliente, preencha os campos da tela abaixo.", fontsize=11)
    p.insert_text((60, 160), "1.1 A tela de cadastro", fontname="hebo", fontsize=13)
    p.insert_image(pymupdf.Rect(60, 180, 535, 458), stream=print_de_tela())
    p.insert_text((60, 490), "Depois de conferir os dados, clique em Salvar.", fontsize=11)
    e = doc.new_page(width=595, height=842)
    e.insert_image(e.rect, stream=pagina_escaneada())
    doc.set_toc([[1, "1 Cadastro de clientes", 1, {"kind": pymupdf.LINK_GOTO, "page": 0, "to": pymupdf.Point(60, 72)}],
                 [2, "1.1 A tela de cadastro", 1, {"kind": pymupdf.LINK_GOTO, "page": 0, "to": pymupdf.Point(60, 147)}],
                 [1, "2 Relatório de visita", 2, {"kind": pymupdf.LINK_GOTO, "page": 1, "to": pymupdf.Point(0, 0)}]])
    doc.save(caminho)


def main() -> int:
    saida = Path(sys.argv[1] if len(sys.argv) > 1 else "saida_fumaca_exportar")
    saida.mkdir(parents=True, exist_ok=True)
    os.environ["LOCALAPPDATA"] = str(saida / "appdata")
    os.environ["XDG_CACHE_HOME"] = str(saida / "appdata")
    manual = saida / "manual.pdf"
    criar_manual(manual)

    from leitor import exportar, registro
    from leitor.dialogo_exportar_texto import DialogoExportarTexto
    from leitor.janela import Janela

    registro.configurar()
    app = QApplication([])
    sys.excepthook = gancho
    avisos: list[str] = []
    QMessageBox.information = staticmethod(lambda *a, **k: avisos.append(a[2]) or QMessageBox.StandardButton.Ok)
    janela = Janela()
    janela.show()
    janela.abrir(manual)
    for _ in range(5):
        app.processEvents()
    destino = saida / "manual - texto.md"
    janela._caminho_novo = lambda *a, **k: destino
    opcoes = exportar.OpcoesTexto(descrever_imagens=True, ler_escaneadas=True)
    DialogoExportarTexto.escolha = lambda dialogo: (list(range(janela.documento.num_paginas)), opcoes)

    inicio = time.time()
    janela.exportar_texto()
    print(f"exportado em {time.time() - inicio:.1f} s; status: {janela.statusBar().currentMessage()}")
    texto = destino.read_text(encoding="utf-8")
    print("=" * 70)
    print(texto)
    print("=" * 70)
    assert "## 1 Cadastro de clientes" in texto and "### 1.1 A tela de cadastro" in texto
    assert "## 2 Relatório de visita" in texto
    assert texto.index("### 1.1 A tela de cadastro") < texto.index("> **[Imagem 1:") < texto.index("Depois de conferir")
    descricao = texto[texto.index("> **[Imagem 1:"):texto.index("Depois de conferir")]
    for palavra in ("Cadastro de Clientes", "Nome", "Maria Oliveira", "CPF", "Curitiba", "Salvar", "Cancelar"):
        assert palavra in descricao, palavra
    assert "print de tela" in descricao and "vermelho" in descricao
    assert "infiltrações na cobertura" in texto
    assert "1 imagem descrita" in janela.statusBar().currentMessage()

    # de novo: vem tudo da memória do OCR (bem mais rápido)
    inicio = time.time()
    janela.exportar_texto()
    segunda = time.time() - inicio
    print(f"segunda vez: {segunda:.2f} s")
    assert destino.read_text(encoding="utf-8").split("\n", 3)[3] == texto.split("\n", 3)[3]

    janela.close()
    if erros or avisos:
        print("ERROS:", *erros, *avisos, sep="\n")
        return 1
    print("OK, sem erros.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
