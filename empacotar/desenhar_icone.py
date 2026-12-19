"""Desenha o ícone do Loose PDF: a mão "hang loose" laranja num quadrado grafite de cantos redondos.

Desenho próprio, feito só com formas simples (bolas, dedos que afinam e retângulos arredondados), para
poder ir junto com o código aberto. Gera as imagens de leitor/recursos (16 a 256 pixels), o loose_pdf.ico
dos atalhos, o Loose.png (512 pixels) e os ícones do pacote da Microsoft Store (empacotar/msix/Assets).
Precisa de cairocffi e Pillow (só para quem for redesenhar):

    python empacotar/desenhar_icone.py
"""

from __future__ import annotations

import math
from pathlib import Path

import cairocffi as cairo
from PIL import Image

RAIZ = Path(__file__).resolve().parent.parent
TAMANHOS = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def cor(hexa: str) -> tuple[float, float, float]:
    hexa = hexa.lstrip("#")
    return tuple(int(hexa[i:i + 2], 16) / 255 for i in (0, 2, 4))


LARANJA_CLARO, LARANJA_ESCURO = cor("#FFA23A"), cor("#F2620F")
GRAFITE_CLARO, GRAFITE_ESCURO = cor("#3A3F4B"), cor("#1F232B")
RISCOS = cor("#2A2E37")


def retangulo_arredondado(c, x, y, w, h, r):
    c.new_sub_path()
    c.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    c.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    c.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    c.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    c.close_path()


def degrade(y0, y1, cor0, cor1):
    g = cairo.LinearGradient(0, y0, 0, y1)
    g.add_color_stop_rgb(0, *cor0)
    g.add_color_stop_rgb(1, *cor1)
    return g


def dedo(c, x1, y1, r1, x2, y2, r2):
    """Contorno de duas bolas ligadas pelas tangentes: um dedo que afina da base (x1, y1) até a ponta."""
    d = math.hypot(x2 - x1, y2 - y1)
    a = math.atan2(y2 - y1, x2 - x1)
    b = math.acos((r1 - r2) / d)
    c.new_sub_path()
    c.arc(x1, y1, r1, a + b, a - b + 2 * math.pi)
    c.arc(x2, y2, r2, a - b, a + b)
    c.close_path()


def contorno_da_mao(c):
    """A mão de frente: polegar para cima à esquerda, mindinho para a direita, três dedos dobrados."""
    c.new_path()
    dedo(c, 0.40, 0.47, 0.072, 0.268, 0.282, 0.051)  # polegar
    dedo(c, 0.60, 0.55, 0.075, 0.79, 0.43, 0.052)    # mindinho
    retangulo_arredondado(c, 0.33, 0.40, 0.33, 0.33, 0.12)  # palma
    retangulo_arredondado(c, 0.40, 0.66, 0.20, 0.20, 0.05)  # pulso
    for x in (0.40, 0.48, 0.56):  # nós dos dedos dobrados
        c.new_sub_path()
        c.arc(x + 0.04, 0.42, 0.048, 0, 2 * math.pi)


def desenhar(c, tamanho: int) -> None:
    """Desenha num quadrado de lado 1 (o contexto já vem na escala do tamanho final)."""
    retangulo_arredondado(c, 0.04, 0.04, 0.92, 0.92, 0.21)
    c.set_source(degrade(0.04, 0.96, GRAFITE_CLARO, GRAFITE_ESCURO))
    c.fill()

    c.save()
    c.translate(0.5, 0.52)
    c.rotate(math.radians(-12))
    c.scale(0.97, 0.97)
    c.translate(-0.515, -0.55)
    c.set_fill_rule(cairo.FILL_RULE_WINDING)
    if tamanho >= 32:  # sombra suave (nos tamanhos pequenos só borra)
        c.save()
        c.translate(0.010, 0.018)
        contorno_da_mao(c)
        c.set_source_rgba(0, 0, 0, 0.35)
        c.fill()
        c.restore()
    contorno_da_mao(c)
    c.set_source(degrade(0.15, 0.9, LARANJA_CLARO, LARANJA_ESCURO))
    c.fill()
    if tamanho >= 48:  # riscos entre os dedos dobrados e no pulso
        c.set_source_rgb(*RISCOS)
        c.set_line_width(0.014)
        c.set_line_cap(cairo.LINE_CAP_ROUND)
        for x in (0.48, 0.56):
            c.move_to(x, 0.40)
            c.curve_to(x - 0.004, 0.45, x - 0.004, 0.50, x + 0.002, 0.54)
            c.stroke()
        c.move_to(0.42, 0.68)
        c.curve_to(0.47, 0.70, 0.53, 0.70, 0.58, 0.68)
        c.stroke()
    c.restore()


def imagem(tamanho: int) -> Image.Image:
    superficie = cairo.ImageSurface(cairo.FORMAT_ARGB32, tamanho, tamanho)
    c = cairo.Context(superficie)
    c.scale(tamanho, tamanho)
    desenhar(c, tamanho)
    # cairo guarda as cores multiplicadas pela transparência (BGRA); o Pillow espera RGBA comum
    bruto = Image.frombuffer("RGBA", (tamanho, tamanho), bytes(superficie.get_data()), "raw", "BGRa", 0, 1)
    return bruto.convert("RGBA")


def main() -> None:
    imagens = {t: imagem(t) for t in TAMANHOS + (512,)}
    for t in TAMANHOS:
        imagens[t].save(RAIZ / "leitor" / "recursos" / f"icone_{t}.png")
    imagens[512].save(RAIZ / "Loose.png")
    imagens[256].save(RAIZ / "loose_pdf.ico", sizes=[(t, t) for t in TAMANHOS],
                      append_images=[imagens[t] for t in TAMANHOS if t != 256])

    # Pacote da loja: os nomes e tamanhos que o AppxManifest.xml usa. Os "targetsize" são os do menu
    # Iniciar, da barra de tarefas e do Explorador (o MakePri escolhe o tamanho certo para cada lugar).
    assets = RAIZ / "empacotar" / "msix" / "Assets"
    assets.mkdir(parents=True, exist_ok=True)
    imagem(44).save(assets / "Square44x44Logo.png")
    imagem(150).save(assets / "Square150x150Logo.png")
    imagem(50).save(assets / "StoreLogo.png")
    largo = Image.new("RGBA", (310, 150), (0, 0, 0, 0))
    largo.alpha_composite(imagem(150), (80, 0))
    largo.save(assets / "Wide310x150Logo.png")
    for t in (16, 24, 32, 48, 256):
        quadrado = imagem(t)
        quadrado.save(assets / f"Square44x44Logo.targetsize-{t}.png")
        quadrado.save(assets / f"Square44x44Logo.targetsize-{t}_altform-unplated.png")
    # Logotipos para a página da loja (Partner Center > Página da loja > Logotipos da loja); não vão no pacote.
    loja = RAIZ / "empacotar" / "msix" / "loja"
    loja.mkdir(parents=True, exist_ok=True)
    imagem(300).save(loja / "logotipo_300x300.png")
    imagem(1080).save(loja / "logotipo_1080x1080.png")
    print("Ícone gerado em leitor/recursos, loose_pdf.ico, Loose.png, empacotar/msix/Assets e empacotar/msix/loja")


if __name__ == "__main__":
    main()
