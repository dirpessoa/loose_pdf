"""Fórmulas: limpar o LaTeX da IA, texto legível, Markdown, quais imagens parecem fórmulas e a exportação."""
import sys
from pathlib import Path

import numpy as np
import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from leitor import exportar  # noqa: E402
from leitor.ocr import formulas  # noqa: E402
from leitor.ocr.ia import ResultadoIA  # noqa: E402

# o que a IA escreveu de verdade nos testes com o PDF da IT 509.00.801
RHO_AR = (r"<formula><loc_0><loc_0><loc_500><loc_500>\rho _ { a r } = \frac { 0 , 3 4 8 4 4 \cdot P _ { c o r r } - "
          r"H _ { c o r r } \cdot ( 0 , 0 0 2 5 2 \cdot t _ { c o r r } - 0 , 0 2 0 5 8 2 ) } { ( 2 7 3 , 1 5 + t _ "
          r"{ c o r r } ) } \cdot 1 0 ^ { - 3 }</formula>")


# --------------------------------------------------------------------------- limpar
def test_junta_o_latex_espacado():
    f = formulas.ler_resultado(RHO_AR)
    assert f.latex == (r"\rho_{ar}=\frac{0,34844\cdot P_{corr}-H_{corr}\cdot(0,00252\cdot t_{corr}-0,020582)}"
                       r"{(273,15+t_{corr})}\cdot10^{-3}")
    assert f.completa


def test_corta_o_fim_que_se_repete():
    bruto = r">\displaystyle { \frac { 1 } { 2 } = 0 , 5 } " + r"\, \cdot " * 30
    f = formulas.ler_resultado(bruto)
    assert f.latex == r"\frac{1}{2}=0,5"  # sem as chaves em volta da fórmula inteira
    assert not f.completa  # avisa que a IA não terminou direito


def test_fecha_chaves_abertas():
    f = formulas.ler_resultado(r"<formula>x ^ { 2 + \frac { a } { b</formula>")
    assert f.latex == r"x^{2+\frac{a}{b}}"
    assert not f.completa


def test_simbolo_pequeno_sem_sobras_inventadas():
    casos = {
        r"\Delta m _ { c o r r } ^ { \, \ }": r"\Delta m_{corr}",
        r"\begin{array} { r | c c } H _ { c o r r } & \frac { 1 } { }": r"H_{corr}",
        r"[ H _ { c o r r } ]": r"H_{corr}",
        r"u _ { t d \Delta m }": r"u_{td\Delta m}",
        r"{ P _ { c o r r } }": r"P_{corr}",
        r"\mathcal { U } _ { P }": r"U_{P}",  # enfeite de fonte imaginado numa letra itálica
    }
    for bruto, esperado in casos.items():
        assert formulas.ler_resultado(bruto, simbolo=True).latex == esperado


def test_texto_comum_nao_e_formula():
    assert formulas.ler_resultado("<text>Pipeta volumétrica</text>") is None
    assert formulas.ler_resultado("") is None
    # na conversão da página, a própria IA marcou como fórmula: confia
    assert formulas.ler_resultado("<formula>a < b</formula>", confiar=True).latex == "a<b"


# ----------------------------------------------------------------------- texto legível
@pytest.mark.parametrize("latex, texto", [
    (r"\rho_{ar}=\frac{a-b}{c+d}\cdot10^{-3}", "ρ_ar=(a-b)/(c+d)·10⁻³"),
    (r"\frac{\partial V_{20}}{\partial\rho_{agua}}", "(∂V_20)/(∂ρ_agua)"),
    (r"\sqrt{x^{2}+y^{2}}", "√(x²+y²)"),
    (r"U(y)=k\cdot u_{c}(y)\simeq0,041\,\text{mL}", "U(y)=k·u_c(y)≃0,041 mL"),
    (r"V_{20}=(50,894\pm0,041)\,mL", "V_20=(50,894±0,041) mL"),
    (r"\left[1-\alpha\cdot(t_{Acorr}-20)\right]", "[1-α·(t_Acorr-20)]"),
    (r"20^{\circ}C", "20°C"),
    (r"x^{n+1}", "xⁿ⁺¹"),
    (r"e^{-\lambda t}", "e^(-λt)"),
    (r"\comandoinventado{x}+1", "x+1"),
])
def test_para_texto(latex, texto):
    assert formulas.para_texto(latex) == texto


def test_markdown_sem_html():
    assert formulas.markdown("a<b") == "$$\na\\lt b\n$$"
    assert formulas.markdown("x_1", no_meio_do_texto=True) == "$x_1$"


# ------------------------------------------------------------ imagens que parecem fórmulas
def _imagem_formula(largura=600, altura=80) -> np.ndarray:
    im = np.full((altura, largura, 3), 255, np.uint8)
    for k in range(12):  # "letras" pretas espalhadas
        x = 20 + k * 45
        im[30:50, x:x + 18] = 0
    im[39:41, 300:500] = 0  # traço de fração
    return im


def test_aparencia_de_formula():
    assert formulas.aparencia_de_formula(formulas.medir(_imagem_formula()))
    foto = np.random.default_rng(1).integers(0, 255, (120, 200, 3), dtype=np.uint8)
    assert not formulas.aparencia_de_formula(formulas.medir(foto))
    tabela = np.full((300, 600, 3), 255, np.uint8)
    for y in range(0, 300, 25):
        tabela[y:y + 2, :] = 0  # as linhas da grade
    tabela[:, ::150][:, :] = 0
    assert not formulas.aparencia_de_formula(formulas.medir(tabela))


def test_tamanho_de_formula():
    assert formulas.tamanho_de_formula(263, 35)  # fórmula de uma linha
    assert formulas.tamanho_de_formula(26, 17)  # símbolo de tabela
    assert not formulas.tamanho_de_formula(62, 165)  # desenho em pé (pipeta)
    assert not formulas.tamanho_de_formula(522, 300)  # tabela grande
    assert formulas.tamanho_de_formula(500, 140)  # várias linhas, bem larga


# ------------------------------------------------------------------- exportação
def _pixmap(im: np.ndarray) -> pymupdf.Pixmap:
    altura, largura, _ = im.shape
    return pymupdf.Pixmap(pymupdf.csRGB, largura, altura, im.tobytes(), False)


def _pdf_com_formulas(caminho: Path) -> Path:
    doc = pymupdf.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((40, 60), "O valor da massa específica do ar é determinado pela fórmula:", fontsize=10)
    p.insert_image(pymupdf.Rect(40, 80, 340, 120), pixmap=_pixmap(_imagem_formula()))
    p.insert_text((40, 160), "Onde:", fontsize=10)
    # uma linha de tabela: o símbolo (imagem pequena) e a descrição ao lado
    p.insert_image(pymupdf.Rect(40, 182, 66, 199), pixmap=_pixmap(_imagem_formula(150, 100)))
    p.insert_text((90, 194), "Estimativa da pressão atmosférica em hPa.", fontsize=10)
    # a mesma fórmula de novo (a IA não lê duas vezes) e uma foto colorida (não é fórmula)
    p.insert_image(pymupdf.Rect(40, 240, 340, 280), pixmap=_pixmap(_imagem_formula()))
    foto = np.random.default_rng(2).integers(0, 255, (150, 200, 3), dtype=np.uint8)
    p.insert_image(pymupdf.Rect(40, 320, 240, 470), pixmap=_pixmap(foto))
    doc.save(caminho)
    return caminho


class IaFalsa:
    """Faz o papel do modelo: devolve um LaTeX conforme o tamanho da imagem (símbolo ou fórmula)."""

    def __init__(self):
        self.chamadas = 0

    def ler_formula(self, folha, progresso=None, cancelado=None):
        self.chamadas += 1
        texto = "P _ { c o r r }" if folha.simbolo else r"\rho _ { a r } = \frac { a } { b }"
        return ResultadoIA(indice=0, doctags=f"<formula>{texto}</formula>", segundos=1.0)


@pytest.fixture
def memoria_isolada(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "appdata"))
    return tmp_path


def test_exportar_transcreve_formulas(memoria_isolada):
    pdf = _pdf_com_formulas(memoria_isolada / "formulas.pdf")
    doc = pymupdf.open(pdf)
    ia = IaFalsa()
    resumo = exportar.ResumoTexto()
    etapas = []
    md = exportar.markdown(doc, "teste", [0], opcoes=exportar.OpcoesTexto(transcrever_formulas=True), ia=ia,
                           resumo=resumo, etapa=etapas.append)
    assert "$$\n\\rho_{ar}=\\frac{a}{b}\n$$" in md
    # o símbolo da tabela vai junto do texto da linha dele
    assert "$P_{corr}$: Estimativa da pressão atmosférica em hPa." in md
    assert md.count("\\rho_{ar}") == 2  # a fórmula repetida entra duas vezes...
    assert ia.chamadas == 2  # ...mas a IA leu só a fórmula e o símbolo (a repetida veio da memória)
    assert resumo.formulas == 3 and resumo.formulas_sem_leitura == 0
    assert etapas[0] == "fórmula 1 de 3 da página 1"
    # a ordem do texto continua a da página
    assert md.index("determinado pela fórmula") < md.index("\\rho_{ar}") < md.index("Onde:") < md.index("P_{corr}")

    # na próxima exportação, tudo vem da memória (a IA não é chamada)
    outra = IaFalsa()
    md2 = exportar.markdown(doc, "teste", [0], opcoes=exportar.OpcoesTexto(transcrever_formulas=True), ia=outra)
    assert outra.chamadas == 0 and md2 == md


def test_sem_a_opcao_nada_muda(memoria_isolada):
    pdf = _pdf_com_formulas(memoria_isolada / "formulas.pdf")
    ia = IaFalsa()
    md = exportar.markdown(pymupdf.open(pdf), "teste", [0], opcoes=exportar.OpcoesTexto(), ia=ia)
    assert ia.chamadas == 0 and "$$" not in md


def test_ia_que_falha_nao_derruba_a_exportacao(memoria_isolada):
    pdf = _pdf_com_formulas(memoria_isolada / "formulas.pdf")

    class IaQuebrada:
        def ler_formula(self, folha, progresso=None, cancelado=None):
            raise RuntimeError("falhou")

    resumo = exportar.ResumoTexto()
    md = exportar.markdown(pymupdf.open(pdf), "teste", [0], opcoes=exportar.OpcoesTexto(transcrever_formulas=True),
                           ia=IaQuebrada(), resumo=resumo)
    assert "Estimativa da pressão atmosférica" in md and "$$" not in md
    assert resumo.formulas == 0 and resumo.formulas_sem_leitura >= 2


def test_folha_da_formula_nao_altera_o_documento(tmp_path):
    from leitor.ocr import docling

    doc = pymupdf.open(_pdf_com_formulas(tmp_path / "f.pdf"))
    pagina = doc[0]
    pagina.set_rotation(90)
    antes = (doc.xref_object(pagina.xref), pagina.rotation, pagina.read_contents())
    folha = docling.folha_da_formula(pagina, pymupdf.Rect(40, 80, 340, 120))
    assert (doc.xref_object(pagina.xref), pagina.rotation, pagina.read_contents()) == antes
    assert folha.pagina.rect.width >= folha.pagina.rect.height * 1.9  # deitada (como aparece na tela girada)
    igual = docling.folha_da_formula(pagina, pymupdf.Rect(40, 80, 340, 120))
    assert igual.impressao == folha.impressao
