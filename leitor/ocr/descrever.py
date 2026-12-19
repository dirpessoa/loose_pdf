"""Descrição das imagens de um PDF com o OCR inteligente (o OCR com interpretação), no próprio computador.

Para cada imagem (um print de tela, um diagrama, uma foto), o OCR lê o texto que
aparece nela e a interpretação diz:
- que tipo de imagem parece ser (print de tela ou formulário, tabela, imagem com
  texto, foto ou diagrama com pouco texto);
- o papel de cada texto: título, campo ("Rótulo: valor"), lista, tabela;
- o que está em destaque (moldura ou marca colorida, como o retângulo vermelho
  que aponta um botão num manual).

Sem IA pesada: é rápido e não depende de internet. A descrição sai em Markdown,
dentro de um bloco de citação ("> "), para não se misturar com o texto do documento.
"""
from __future__ import annotations

import re
from typing import Optional

from leitor.ocr.interpretacao import interpretar
from leitor.ocr.resultado import ResultadoPagina
from leitor.idioma import tr  # noqa: E402

_TIPOS_IMAGEM = {
    "tela de sistema ou formulário": tr("print de tela de sistema ou formulário"),
    "tabela": "tabela",
    "texto": tr("imagem com texto"),
    "trecho de texto": tr("imagem com pouco texto (diagrama, ícone, logotipo ou foto)"),
    "pouco texto (imagem, foto ou diagrama)": tr("imagem com pouco texto (diagrama, ícone, logotipo ou foto)"),
}
SEM_TEXTO = tr("foto, diagrama ou ilustração, sem texto legível")


def tipo_da_imagem(resultado: ResultadoPagina) -> str:
    if not any(linha.texto.strip() for linha in resultado.linhas):
        return SEM_TEXTO
    tipo = interpretar(resultado, marcar_duvidas=False).tipo_pagina
    return _TIPOS_IMAGEM.get(tipo, tipo)


def _citacao(blocos: list[str]) -> str:
    """Põe os blocos dentro de uma citação ("> "), separados por uma linha "> " vazia."""
    linhas: list[str] = []
    for k, bloco in enumerate(blocos):
        if k:
            linhas.append(">")
        linhas.extend(f"> {linha}" if linha.strip() else ">" for linha in bloco.split("\n"))
    return "\n".join(linhas)


def descrever_imagem(resultado: ResultadoPagina, numero: int) -> str:
    """A descrição de uma imagem, em Markdown (citação), a partir do OCR da área dela."""
    if not any(linha.texto.strip() for linha in resultado.linhas):
        return _citacao([tr("**[Imagem {numero}: {SEM_TEXTO}]**").format(numero=numero, SEM_TEXTO=SEM_TEXTO)])
    interpretacao = interpretar(resultado, marcar_duvidas=False)
    tipo = _TIPOS_IMAGEM.get(interpretacao.tipo_pagina, interpretacao.tipo_pagina)
    # os títulos de dentro da imagem saem em negrito: não entram na estrutura de títulos do documento;
    # num print de tela, cada linha costuma ser um campo, botão ou menu: uma linha por item
    tela = interpretacao.tipo_pagina == tr("tela de sistema ou formulário")
    blocos = interpretacao.blocos_markdown(titulos="negrito", linhas_soltas=tela)
    return _citacao([tr("**[Imagem {numero}: {tipo}]**").format(numero=numero, tipo=tipo)] + blocos)


def imagem_repetida(numero: int, anterior: int) -> str:
    return _citacao([tr("**[Imagem {numero}: a mesma imagem {anterior}]**").format(numero=numero, anterior=anterior)])


def imagem_sem_leitura(numero: int) -> str:
    return _citacao([tr("**[Imagem {numero}: não foi possível ler o texto desta imagem]**").format(numero=numero)])


def texto_da_pagina(resultado: ResultadoPagina, titulos: str = "abaixo") -> str:
    """O texto de uma página escaneada, lido pelo OCR (sem o tipo de conteúdo nem os avisos)."""
    if not any(linha.texto.strip() for linha in resultado.linhas):
        return ""
    return "\n\n".join(interpretar(resultado, marcar_duvidas=False).blocos_markdown(titulos))


_TITULO_MD = re.compile(r"^(#{1,6})\s+(.*)$")
_CERCA = re.compile(r"^(`{3,}|~{3,})")


def ajustar_titulos(markdown: str, titulos: str = "abaixo", minimo: int = 3) -> str:
    """Muda os títulos (#) de um Markdown pronto (o da conversão com IA, por exemplo):
    "negrito" tira da estrutura de títulos; "abaixo" faz o maior título virar `minimo` (###).
    Linhas dentro de blocos de código (```) não mudam."""
    saida: list[str] = []
    cerca: Optional[str] = None
    niveis = [len(m.group(1)) for linha in markdown.split("\n") if (m := _TITULO_MD.match(linha))]
    deslocamento = max(0, minimo - min(niveis)) if niveis else 0
    for linha in markdown.split("\n"):
        marca = _CERCA.match(linha)
        if marca:
            if cerca is None:
                cerca = marca.group(1)[0]
            elif linha.startswith(cerca * 3):
                cerca = None
            saida.append(linha)
            continue
        achado = None if cerca else _TITULO_MD.match(linha)
        if achado:
            texto = achado.group(2).strip()
            if titulos == "negrito":
                linha = f"**{texto}**"
            else:
                linha = "#" * min(6, len(achado.group(1)) + deslocamento) + " " + texto
        saida.append(linha)
    return "\n".join(saida)
