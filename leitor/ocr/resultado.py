"""Estruturas com o resultado do OCR de uma página.

As coordenadas ficam no sistema da página SEM o giro de exibição (o mesmo de
page.get_text("words") no PyMuPDF), em pontos (1/72 de polegada).
Cada caixa é um quadrilátero: sup. esq., sup. dir., inf. dir., inf. esq.,
no sentido da escrita (para texto inclinado ou girado, os cantos acompanham).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

Ponto = tuple[float, float]
Quad = tuple[Ponto, Ponto, Ponto, Ponto]


def _arredondar_quad(quad) -> Quad:
    return tuple((round(float(x), 2), round(float(y), 2)) for x, y in quad)  # type: ignore[return-value]


def _pontos(quad) -> list[list[float]]:
    """Cantos como listas de números comuns do Python (prontos para JSON)."""
    return [[float(x), float(y)] for x, y in quad]


def retangulo_do_quad(quad: Quad) -> tuple[float, float, float, float]:
    xs = [p[0] for p in quad]
    ys = [p[1] for p in quad]
    return min(xs), min(ys), max(xs), max(ys)


@dataclass
class Palavra:
    texto: str
    quad: Quad
    confianca: float

    def para_dict(self) -> dict:
        return {"t": self.texto, "q": _pontos(self.quad), "c": round(float(self.confianca), 4)}

    @classmethod
    def de_dict(cls, d: dict) -> "Palavra":
        return cls(d["t"], tuple(tuple(p) for p in d["q"]), float(d["c"]))  # type: ignore[arg-type]


@dataclass
class Linha:
    texto: str
    quad: Quad
    confianca: float
    palavras: list[Palavra] = field(default_factory=list)

    @property
    def altura(self) -> float:
        """Altura da caixa da linha, em pontos."""
        (x0, y0), _, _, (x3, y3) = self.quad
        return math.hypot(x3 - x0, y3 - y0)

    @property
    def largura(self) -> float:
        (x0, y0), (x1, y1), _, _ = self.quad
        return math.hypot(x1 - x0, y1 - y0)

    @property
    def angulo(self) -> float:
        """Direção da escrita na página, em graus (0 = horizontal, da esquerda para a direita)."""
        (x0, y0), (x1, y1), _, _ = self.quad
        return math.degrees(math.atan2(y1 - y0, x1 - x0))

    @property
    def retangulo(self) -> tuple[float, float, float, float]:
        return retangulo_do_quad(self.quad)

    def para_dict(self) -> dict:
        return {
            "t": self.texto,
            "q": _pontos(self.quad),
            "c": round(float(self.confianca), 4),
            "p": [p.para_dict() for p in self.palavras],
        }

    @classmethod
    def de_dict(cls, d: dict) -> "Linha":
        return cls(
            d["t"],
            tuple(tuple(p) for p in d["q"]),  # type: ignore[arg-type]
            float(d["c"]),
            [Palavra.de_dict(p) for p in d.get("p", [])],
        )


@dataclass
class MarcaCor:
    """Moldura ou preenchimento colorido encontrado na imagem."""

    cor: str
    quad: Quad
    moldura: bool
    clara: bool = True

    def para_dict(self) -> dict:
        return {"cor": str(self.cor), "q": _pontos(self.quad), "m": bool(self.moldura), "c": bool(self.clara)}

    @classmethod
    def de_dict(cls, d: dict) -> "MarcaCor":
        return cls(d["cor"], tuple(tuple(p) for p in d["q"]), bool(d["m"]), bool(d.get("c", True)))  # type: ignore[arg-type]


@dataclass
class ResultadoPagina:
    indice: int
    largura: float
    altura: float
    linhas: list[Linha] = field(default_factory=list)
    giro_texto: int = 0  # giro aplicado para deixar o texto em pé (0, 90, 180, 270, horário)
    inclinacao: float = 0.0  # inclinação média das linhas, em graus
    dpi: float = 0.0
    avisos: list[str] = field(default_factory=list)
    segundos: float = 0.0
    segmentos: list[tuple[float, float, float, float]] = field(default_factory=list)  # linhas retas (xa, ya, xb, yb)
    marcas: list[MarcaCor] = field(default_factory=list)
    area: Optional[tuple[float, float, float, float]] = None  # área lida (coordenadas sem giro), se não foi a página toda
    dispositivo: str = ""  # "placa de vídeo" ou "processador"
    da_memoria: bool = field(default=False, compare=False)  # veio da memória do OCR (não é gravado)

    @property
    def texto(self) -> str:
        return "\n".join(linha.texto for linha in self.linhas)

    def para_leitura(self, x: float, y: float) -> tuple[float, float]:
        """Leva um ponto da página para o "quadro de leitura": texto em pé e sem inclinação."""
        angulo = math.radians(self.giro_texto - self.inclinacao)
        c, s = math.cos(angulo), math.sin(angulo)
        return x * c - y * s, x * s + y * c

    def caixa_leitura(self, quad: Quad) -> tuple[float, float, float, float]:
        """Retângulo (x0, y0, x1, y1) do quadrilátero no quadro de leitura."""
        pontos = [self.para_leitura(px, py) for px, py in quad]
        xs = [p[0] for p in pontos]
        ys = [p[1] for p in pontos]
        return min(xs), min(ys), max(xs), max(ys)

    def ordenar_linhas(self) -> None:
        """Ordem simples: de cima para baixo e, na mesma altura, da esquerda para a direita."""
        caixas = {id(l): self.caixa_leitura(l.quad) for l in self.linhas}
        restantes = sorted(self.linhas, key=lambda l: caixas[id(l)][1])
        ordenadas: list[Linha] = []
        while restantes:
            primeira = restantes.pop(0)
            x0, y0, x1, y1 = caixas[id(primeira)]
            faixa = [primeira]
            sobra = []
            for outra in restantes:
                ox0, oy0, ox1, oy1 = caixas[id(outra)]
                comum = min(y1, oy1) - max(y0, oy0)
                if comum > 0.5 * min(y1 - y0, oy1 - oy0):
                    faixa.append(outra)
                else:
                    sobra.append(outra)
            restantes = sobra
            ordenadas.extend(sorted(faixa, key=lambda l: caixas[id(l)][0]))
        self.linhas = ordenadas

    @property
    def confianca(self) -> float:
        total = sum(len(l.texto) for l in self.linhas)
        if not total:
            return 0.0
        return sum(l.confianca * len(l.texto) for l in self.linhas) / total

    def para_dict(self) -> dict:
        return {
            "versao": 1,
            "indice": int(self.indice),
            "largura": float(self.largura),
            "altura": float(self.altura),
            "giro_texto": int(self.giro_texto),
            "inclinacao": round(float(self.inclinacao), 3),
            "dpi": round(float(self.dpi), 1),
            "avisos": [str(a) for a in self.avisos],
            "segundos": round(float(self.segundos), 3),
            "linhas": [l.para_dict() for l in self.linhas],
            "segmentos": [[round(float(v), 2) for v in s] for s in self.segmentos],
            "marcas": [m.para_dict() for m in self.marcas],
            "area": [float(v) for v in self.area] if self.area else None,
            "dispositivo": str(self.dispositivo),
        }

    @classmethod
    def de_dict(cls, d: dict) -> "ResultadoPagina":
        return cls(
            indice=int(d["indice"]),
            largura=float(d["largura"]),
            altura=float(d["altura"]),
            linhas=[Linha.de_dict(l) for l in d.get("linhas", [])],
            giro_texto=int(d.get("giro_texto", 0)),
            inclinacao=float(d.get("inclinacao", 0.0)),
            dpi=float(d.get("dpi", 0.0)),
            avisos=list(d.get("avisos", [])),
            segundos=float(d.get("segundos", 0.0)),
            segmentos=[tuple(s) for s in d.get("segmentos", [])],  # type: ignore[misc]
            marcas=[MarcaCor.de_dict(m) for m in d.get("marcas", [])],
            area=tuple(d["area"]) if d.get("area") else None,  # type: ignore[arg-type]
            dispositivo=str(d.get("dispositivo", "")),
        )


def novo_quad(pontos) -> Quad:
    return _arredondar_quad(pontos)
