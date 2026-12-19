"""Fórmulas matemáticas: o LaTeX que a IA escreve, um texto legível dele e quais imagens parecem fórmulas.

A IA (Granite-Docling, leitor/ocr/docling.py) lê a imagem de uma fórmula e escreve o LaTeX dela, a
linguagem padrão das fórmulas (a que o Word, o Obsidian, o NotebookLM e a maioria dos editores
entendem). Aqui fica o que não precisa do modelo:

- limpar o LaTeX: a IA escreve com um espaço entre cada letra ("P _ { c o r r }"), às vezes repete
  o fim sem parar e pode deixar chaves abertas;
- um texto legível da fórmula, para a busca e para ler na tela: "ρ_ar = (0,34844·P_corr - ...)/(...)";
- a fórmula em Markdown ($$ ... $$ ou $ ... $);
- quais imagens de uma página parecem fórmulas (preto e branco, fundo branco, baixas, sem linhas de
  tabela), para só elas irem para a IA.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

PEDIDO = "Convert formula to LaTeX."

# ------------------------------------------------------------------------------- limpar o LaTeX
_ETIQUETA = re.compile(r"</?[a-z_]+>|<loc_\d+>")
_COMANDO_NO_FIM = re.compile(r"\\[A-Za-z]+$")


def _juntar(espacado: str) -> str:
    """Tira os espaços que a IA põe entre cada letra, sem colar um comando na letra seguinte
    ("\\cdot P" continua com espaço; "0 , 3 4" vira "0,34")."""
    saida = ""
    for pedaco in espacado.split():
        if saida and pedaco[:1].isalpha() and _COMANDO_NO_FIM.search(saida):
            saida += " "
        saida += pedaco
    return saida


def _cortar_repeticao(latex: str) -> str:
    """Tira um fim que se repete sem parar ("\\,\\cdot\\,\\cdot\\,\\cdot..."): a IA às vezes não sabe parar."""
    for tamanho in range(1, 41):
        if len(latex) < tamanho * 4:
            break
        trecho = latex[-tamanho:]
        repeticoes = 0
        fim = len(latex)
        while fim >= tamanho and latex[fim - tamanho:fim] == trecho:
            repeticoes += 1
            fim -= tamanho
        if repeticoes >= 4 and (repeticoes * tamanho) >= 8:
            return latex[:fim].rstrip()
    return latex


def _fechar_chaves(latex: str) -> tuple[str, bool]:
    """Fecha as chaves que ficaram abertas (e tira as que fecham sem ter aberto). Devolve (latex, estava_certo)."""
    saida = []
    abertas = 0
    certo = True
    escape = False
    for letra in latex:
        if escape:
            saida.append(letra)
            escape = False
            continue
        if letra == "\\":
            escape = True
        elif letra == "{":
            abertas += 1
        elif letra == "}":
            if abertas == 0:
                certo = False
                continue
            abertas -= 1
        saida.append(letra)
    if abertas:
        certo = False
        saida.append("}" * abertas)
    return "".join(saida), certo


def _sobras_no_fim(latex: str) -> str:
    """Tira separadores soltos no fim (\\, \\cdot = +) que sobram quando a repetição é cortada."""
    anterior = None
    while anterior != latex:
        anterior = latex
        latex = re.sub(r"(\\[,;:!]|\\cdot|\\quad|[=+\-·,])\s*$", "", latex).rstrip()
    return latex


@dataclass
class Formula:
    latex: str  # o LaTeX limpo
    completa: bool = True  # False: a IA não terminou direito (chaves fechadas à força, repetição cortada)

    @property
    def texto(self) -> str:
        return para_texto(self.latex)

    def markdown(self, no_meio_do_texto: bool = False) -> str:
        return markdown(self.latex, no_meio_do_texto)


def _limpar_simbolo(latex: str) -> str:
    """Um símbolo pequeno (P_corr, u_Δm) às vezes vem com sobras inventadas em volta: uma tabela
    (\begin{array}...), colchetes, índices vazios. Fica só o símbolo."""
    if "\\begin{array}" in latex or "\\begin{" in latex:
        corpo = re.sub(r"\\begin\{\w+\}(\{[^}]*\})?", "", latex)
        corpo = re.sub(r"\\end\{\w+\}", "", corpo)
        celulas = [c.strip() for c in re.split(r"&|\\\\", corpo) if c.strip()]
        latex = celulas[0] if celulas else ""
    latex = re.sub(r"\\frac\{[^{}]*\}\{\}", "", latex)
    if latex.startswith("[") and latex.endswith("]") and latex.count("[") == 1:
        latex = latex[1:-1]
    # enfeites de fonte que a IA imagina numa letra itálica (\mathcal{U}, \mathbb{W}): fica a letra
    latex = re.sub(r"\\(?:mathcal|mathbb|mathscr|mathfrak|boldsymbol|mathbf|bm)\{([^{}]*)\}", r"\1", latex)
    return latex.strip()


def _sem_chaves_em_volta(latex: str) -> str:
    """{x_{1}} -> x_{1} (chaves em volta da fórmula inteira não mudam nada e atrapalham a leitura)."""
    while latex.startswith("{") and latex.endswith("}"):
        profundidade = 0
        for k, letra in enumerate(latex):
            if letra == "{" and (k == 0 or latex[k - 1] != "\\"):
                profundidade += 1
            elif letra == "}" and latex[k - 1] != "\\":
                profundidade -= 1
                if profundidade == 0 and k < len(latex) - 1:
                    return latex
        latex = latex[1:-1].strip()
    return latex


def ler_resultado(doctags: str, simbolo: bool = False, confiar: bool = False) -> Optional[Formula]:
    """O LaTeX que a IA escreveu (com o pedido de fórmula); None se ela não escreveu uma fórmula.

    simbolo: a imagem é um símbolo pequeno (limpa as sobras que a IA às vezes inventa em volta).
    confiar: a própria IA marcou o trecho como fórmula (na conversão da página): não confere a cara dele."""
    texto = doctags or ""
    dentro = re.search(r"<formula>(.*?)(?:</formula>|$)", texto, re.S)
    if dentro:
        texto = dentro.group(1)
    texto = _ETIQUETA.sub(" ", texto)
    texto = texto.replace("<", " < ").replace(">", " > ")
    texto = re.sub(r"^[\s>]+", "", texto)  # sobra de uma etiqueta cortada no começo
    latex = _juntar(texto)
    sem_repeticao = _cortar_repeticao(latex)
    cortou = sem_repeticao != latex
    latex = _sobras_no_fim(sem_repeticao)
    latex = re.sub(r"^\\displaystyle\s*", "", latex)
    # índice ou expoente vazio (às vezes "fechado" por uma chave escapada: ^{\,\})
    latex = re.sub(r"[_^]\{(?:\\[,;:! ]|\s)*(?:\\\}\}?|\})", "", latex)
    latex, chaves_certas = _fechar_chaves(latex)
    if simbolo:
        latex = _limpar_simbolo(latex)
    latex = _sem_chaves_em_volta(latex.strip())
    if not latex or not (confiar or parece_formula(latex)):
        return None
    if simbolo and len(latex) <= 24:
        # num símbolo, a IA costuma escrever o símbolo inteiro e depois se perder: o que sobrou está completo
        return Formula(latex, completa=True)
    return Formula(latex, completa=chaves_certas and not cortou)


def parece_formula(latex: str) -> bool:
    """O texto tem cara de fórmula (e não de uma frase comum)?"""
    if re.search(r"\\(frac|partial|sum|int|sqrt|cdot|times|pm|rho|alpha|beta|gamma|delta|Delta|sigma|mu|"
                 r"lambda|theta|pi|omega|nu|varepsilon|epsilon|approx|simeq|leq|geq|neq|infty|left|right|"
                 r"mathrm|overline|hat|bar|vec)\b", latex):
        return True
    if re.search(r"[_^=]", latex):
        return True
    sem_texto = re.sub(r"\\text\{[^}]*\}", "", latex)
    return bool(re.search(r"\d", sem_texto) and re.search(r"[+\-*/<>]", sem_texto))


# --------------------------------------------------------------------------- Markdown
def markdown(latex: str, no_meio_do_texto: bool = False) -> str:
    """A fórmula em Markdown: $$ ... $$ (sozinha) ou $ ... $ (no meio do texto).

    "<" e ">" viram \\lt e \\gt: no Markdown, um "<" pode ser lido como começo de HTML."""
    latex = latex.replace("<", r"\lt ").replace(">", r"\gt ").strip()
    if no_meio_do_texto:
        return f"${latex}$"
    return f"$$\n{latex}\n$$"


# --------------------------------------------------------------------------- texto legível
_SIMBOLOS = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ",
    "eta": "η", "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν",
    "xi": "ξ", "pi": "π", "varpi": "ϖ", "rho": "ρ", "varrho": "ϱ", "sigma": "σ", "varsigma": "ς", "tau": "τ",
    "upsilon": "υ", "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ",
    "Upsilon": "Υ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
    "cdot": "·", "times": "×", "div": "÷", "pm": "±", "mp": "∓", "partial": "∂", "nabla": "∇", "infty": "∞",
    "approx": "≈", "simeq": "≃", "cong": "≅", "equiv": "≡", "neq": "≠", "ne": "≠", "leq": "≤", "le": "≤",
    "geq": "≥", "ge": "≥", "ll": "≪", "gg": "≫", "propto": "∝", "sim": "∼", "to": "→", "rightarrow": "→",
    "leftarrow": "←", "Rightarrow": "⇒", "Leftarrow": "⇐", "leftrightarrow": "↔", "Leftrightarrow": "⇔",
    "sum": "∑", "prod": "∏", "int": "∫", "oint": "∮", "in": "∈", "notin": "∉", "subset": "⊂", "cup": "∪",
    "cap": "∩", "forall": "∀", "exists": "∃", "emptyset": "∅", "degree": "°", "circ": "°", "prime": "′",
    "ldots": "…", "cdots": "⋯", "dots": "…", "lt": "<", "gt": ">", "%": "%", "$": "$", "&": "&", "#": "#",
    "{": "{", "}": "}", "_": "_", "lbrace": "{", "rbrace": "}", "langle": "⟨", "rangle": "⟩", "vert": "|",
    "|": "‖", "Vert": "‖", "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉", "star": "⋆", "ast": "∗",
    "bullet": "•", "neg": "¬", "land": "∧", "lor": "∨", "hbar": "ħ", "ell": "ℓ", "Re": "ℜ", "Im": "ℑ",
}
_ESPACOS = {",": " ", ";": " ", ":": " ", "!": "", "quad": " ", "qquad": " ", " ": " ", "enspace": " ",
            "thinspace": " ", "displaystyle": "", "textstyle": "", "scriptstyle": "", "limits": "", "nolimits": "",
            "big": "", "Big": "", "bigg": "", "Bigg": "", "bigl": "", "bigr": "", "Bigl": "", "Bigr": "",
            "left": "", "right": "", "middle": ""}
_LETRA = {"text", "mathrm", "mathbf", "mathit", "mathsf", "mathtt", "textrm", "textbf", "textit", "operatorname",
          "mathcal", "mathbb", "boldsymbol", "bm", "rm", "mbox", "mathbfit"}
_ACENTOS = {"hat": "\u0302", "widehat": "\u0302", "bar": "\u0304", "overline": "\u0305", "tilde": "\u0303",
            "widetilde": "\u0303", "dot": "\u0307", "ddot": "\u0308", "vec": "\u20d7", "check": "\u030c"}
_SOBRESCRITO = str.maketrans("0123456789+-=()niox", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱᵒˣ")
_SOBRESCRITO_OK = set("0123456789+-=()niox")


class _Leitor:
    """Lê o LaTeX como uma sequência de pedaços: comando, grupo {...}, ^, _ ou uma letra."""

    def __init__(self, latex: str) -> None:
        self.s = latex
        self.i = 0

    def fim(self) -> bool:
        return self.i >= len(self.s)

    def proximo(self) -> tuple[str, str]:
        s, i = self.s, self.i
        letra = s[i]
        if letra == "\\":
            j = i + 1
            if j < len(s) and s[j].isalpha():
                while j < len(s) and s[j].isalpha():
                    j += 1
                self.i = j
                while self.i < len(s) and s[self.i] == " ":  # o espaço depois do comando não conta
                    self.i += 1
                return "comando", s[i + 1:j]
            self.i = j + 1
            return "comando", s[j:j + 1]
        if letra == "{":
            profundidade, j = 0, i
            while j < len(s):
                if s[j] == "\\":
                    j += 2
                    continue
                if s[j] == "{":
                    profundidade += 1
                elif s[j] == "}":
                    profundidade -= 1
                    if profundidade == 0:
                        break
                j += 1
            self.i = j + 1
            return "grupo", s[i + 1:j]
        self.i = i + 1
        return "letra", letra

    def argumento(self) -> str:
        """O próximo argumento (um grupo ou um pedaço só), já convertido em texto."""
        while not self.fim() and self.s[self.i] == " ":
            self.i += 1
        if self.fim():
            return ""
        tipo, valor = self.proximo()
        if tipo == "grupo":
            return para_texto(valor)
        if tipo == "comando":
            return _comando(valor, self)
        return valor

    def argumento_cru(self) -> str:
        while not self.fim() and self.s[self.i] == " ":
            self.i += 1
        if self.fim():
            return ""
        tipo, valor = self.proximo()
        return valor if tipo != "comando" else "\\" + valor


def _entre_parenteses(texto: str) -> str:
    """Põe parênteses quando o pedaço tem mais de um termo (para a divisão ficar clara)."""
    texto = texto.strip()
    if len(texto) <= 1 or re.fullmatch(r"[\w.,]+|\(.*\)", texto) and not re.search(r"[+\-·×/ ]", texto.strip("()")):
        return texto
    if texto.startswith("(") and texto.endswith(")") and texto.count("(") == 1:
        return texto
    return f"({texto})"


def _comando(nome: str, leitor: _Leitor) -> str:
    if nome in ("frac", "dfrac", "tfrac", "cfrac"):
        cima, baixo = leitor.argumento(), leitor.argumento()
        return f"{_entre_parenteses(cima)}/{_entre_parenteses(baixo)}"
    if nome == "sqrt":
        if not leitor.fim() and leitor.s[leitor.i] == "[":
            fim = leitor.s.find("]", leitor.i)
            indice = leitor.s[leitor.i + 1:fim] if fim > 0 else ""
            leitor.i = fim + 1 if fim > 0 else leitor.i + 1
            raiz = {"3": "∛", "4": "∜"}.get(indice.strip(), f"{indice}√")
        else:
            raiz = "√"
        return raiz + _entre_parenteses(leitor.argumento())
    if nome in _LETRA:
        return para_texto(leitor.argumento_cru())
    if nome in _ACENTOS:
        base = leitor.argumento()
        return base + _ACENTOS[nome] if len(base) == 1 else f"{base}{_ACENTOS[nome]}"
    if nome in _ESPACOS:
        return _ESPACOS[nome]
    if nome in _SIMBOLOS:
        return _SIMBOLOS[nome]
    if nome in ("sin", "cos", "tan", "log", "ln", "exp", "lim", "max", "min", "det", "sec", "csc", "cot",
                "sinh", "cosh", "tanh", "arcsin", "arccos", "arctan", "mod"):
        return nome + " "
    if nome in ("begin", "end"):
        leitor.argumento_cru()  # o nome do ambiente (array, matrix...) não aparece
        return " "
    if nome == "\\":
        return "; "
    return ""  # comando desconhecido: some (o LaTeX continua guardado à parte)


def para_texto(latex: str) -> str:
    """Um texto legível da fórmula, para a busca e para mostrar na tela.

    Ex.: \\rho_{ar}=\\frac{a-b}{c+d}\\cdot 10^{-3}  ->  ρ_ar=(a-b)/(c+d)·10⁻³"""
    leitor = _Leitor(latex)
    saida = []
    while not leitor.fim():
        tipo, valor = leitor.proximo()
        if tipo == "comando":
            saida.append(_comando(valor, leitor))
        elif tipo == "grupo":
            saida.append(para_texto(valor))
        elif valor == "^":
            expoente = leitor.argumento()
            if expoente in ("°", "∘", "′"):
                saida.append("°" if expoente != "′" else "′")
            elif expoente and set(expoente) <= _SOBRESCRITO_OK:
                saida.append(expoente.translate(_SOBRESCRITO))
            else:
                saida.append("^" + _entre_parenteses(expoente))
        elif valor == "_":
            indice = leitor.argumento()
            saida.append("_" + (indice if re.fullmatch(r"[\wΔδ]+", indice) else _entre_parenteses(indice)))
        elif valor == "&":
            saida.append(" ")
        elif valor == "~":
            saida.append(" ")
        else:
            saida.append(valor)
    texto = "".join(saida)
    texto = re.sub(r"\s+", " ", texto).strip()
    return texto


# --------------------------------------------------------------- imagens que parecem fórmulas
ALTURA_MAXIMA = 80.0  # pontos: uma fórmula de uma linha (com frações) tem uns 35
ALTURA_MAXIMA_LARGA = 160.0  # fórmula de várias linhas: só se for bem mais larga que alta
LADO_MINIMO = 6.0


@dataclass
class Medidas:
    tinta: float  # fração de pixels escuros
    claro: float  # fração de pixels quase brancos (o fundo)
    colorido: float  # fração de pixels com cor
    linhas_retas: int  # linhas horizontais ou verticais longas (as grades de uma tabela)


def medir(imagem) -> Medidas:
    """Medidas de uma imagem RGB (numpy, altura x largura x 3)."""
    import numpy as np

    pixels = imagem.astype(np.int16)
    cinza = pixels.mean(axis=2)
    cor = pixels.max(axis=2) - pixels.min(axis=2)
    tinta = cinza < 140
    linhas = int((tinta.mean(axis=1) > 0.7).sum() + (tinta.mean(axis=0) > 0.7).sum()) if tinta.size else 0
    return Medidas(float(tinta.mean()), float((cinza > 225).mean()), float((cor > 40).mean()), linhas)


def tamanho_de_formula(largura: float, altura: float) -> bool:
    """O tamanho (em pontos) combina com uma fórmula? (Desenhos e fotos costumam ser mais altos.)"""
    if largura < LADO_MINIMO or altura < LADO_MINIMO:
        return False
    if altura <= ALTURA_MAXIMA:
        return largura >= altura * 0.5
    return altura <= ALTURA_MAXIMA_LARGA and largura >= altura * 2.5


def aparencia_de_formula(m: Medidas) -> bool:
    """Preto e branco, fundo branco, pouca tinta e sem a grade de uma tabela."""
    return m.colorido < 0.02 and m.claro >= 0.7 and 0.01 <= m.tinta <= 0.2 and m.linhas_retas <= 8


def parece_imagem_de_formula(pagina, area) -> bool:
    """A imagem nessa área da página (sem giro) parece uma fórmula? Desenha só a área, em baixa resolução."""
    import numpy as np
    import pymupdf

    area = pymupdf.Rect(area)
    if not tamanho_de_formula(area.width, area.height):
        return False
    na_tela = area * pagina.rotation_matrix if pagina.rotation else area
    pix = pagina.get_pixmap(matrix=pymupdf.Matrix(2, 2), clip=na_tela, alpha=False, colorspace=pymupdf.csRGB,
                            annots=False)
    if pix.width < 4 or pix.height < 4:
        return False
    imagem = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * 3]
    return aparencia_de_formula(medir(imagem.reshape(pix.height, pix.width, 3)))


def no_meio_do_texto(area, blocos_de_texto) -> bool:
    """A imagem é um símbolo pequeno no meio de uma linha de texto (ou numa célula de tabela)?"""
    if area.height > 24:
        return False
    centro = (area.y0 + area.y1) / 2
    return any(b[1] - 2 <= centro <= b[3] + 2 for b in blocos_de_texto)
