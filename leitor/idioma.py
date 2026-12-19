"""O idioma do programa: português ou inglês.

O texto em português é escrito no próprio código; tr("texto") devolve a tradução do idioma escolhido
(o catálogo do inglês fica em leitor/recursos/traducoes/en.json, no formato {"português": "inglês"}).
Textos com partes que mudam são modelos com lacunas: tr("{n} página(s)").format(n=3).

O idioma é escolhido uma vez, ao abrir o programa (iniciar()), antes de as janelas serem criadas:
- o que a pessoa escolheu no menu Ajuda > Idioma ("pt" ou "en"); ou
- o do Windows (português -> português; qualquer outro -> inglês).
Trocar o idioma vale ao abrir o programa de novo.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Optional

log = logging.getLogger("leitor")

IDIOMAS = {"pt": "Português", "en": "English"}
PADRAO = "pt"  # o idioma em que os textos estão escritos no código
CHAVE_CONFIG = "geral/idioma"  # "auto", "pt" ou "en"
PASTA_TRADUCOES = Path(__file__).resolve().parent / "recursos" / "traducoes"

_atual = PADRAO
_catalogo: dict[str, str] = {}
faltando: set[str] = set()  # textos pedidos sem tradução (os testes olham)
_tradutores: list = []  # os QTranslator instalados (precisam continuar vivos)


def atual() -> str:
    """O idioma em uso: "pt" ou "en"."""
    return _atual


def tr(texto: str) -> str:
    """O texto no idioma em uso (o próprio texto, em português ou sem tradução)."""
    if _atual == PADRAO:
        return texto
    traducao = _catalogo.get(texto)
    if traducao is None:
        if texto not in faltando:
            faltando.add(texto)
            log.debug("Sem tradução (%s): %r", _atual, texto)
        return texto
    return traducao


def carregar_catalogo(idioma: str) -> dict[str, str]:
    if idioma == PADRAO:
        return {}
    arquivo = PASTA_TRADUCOES / f"{idioma}.json"
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.exception("Catálogo de tradução não encontrado ou estragado: %s", arquivo)
        return {}
    return {str(k): str(v) for k, v in dados.items() if isinstance(v, str) and v}


def definir(idioma: str) -> str:
    """Troca o idioma em uso (só antes de criar as janelas: o que já está na tela não muda)."""
    global _atual, _catalogo
    idioma = idioma if idioma in IDIOMAS else PADRAO
    _atual = idioma
    _catalogo = carregar_catalogo(idioma)
    faltando.clear()
    return idioma


def idioma_do_sistema() -> str:
    """O idioma do Windows: português -> "pt", qualquer outro -> "en"."""
    from PySide6.QtCore import QLocale

    return "pt" if QLocale.system().language() == QLocale.Language.Portuguese else "en"


def escolhido(config=None) -> str:
    """O que está nas configurações: "auto", "pt" ou "en"."""
    if config is None:
        from PySide6.QtCore import QSettings

        from leitor import IDENTIFICADOR

        config = QSettings(IDENTIFICADOR, IDENTIFICADOR)
    valor = str(config.value(CHAVE_CONFIG, "auto") or "auto")
    return valor if valor in IDIOMAS or valor == "auto" else "auto"


def iniciar(app=None, config=None) -> str:
    """Escolhe o idioma ao abrir o programa (antes de importar as janelas). A variável de ambiente
    LOOSE_IDIOMA ("pt"/"en") passa na frente (para os testes). Com o app, instala também a tradução
    dos botões e caixas padrão do Qt (Sim/Não, Cancelar...)."""
    pedido = os.environ.get("LOOSE_IDIOMA") or escolhido(config)
    idioma = definir(idioma_do_sistema() if pedido == "auto" else pedido)
    if app is not None:
        instalar_traducao_do_qt(app, idioma)
    log.info("Idioma: %s", idioma)
    return idioma


def instalar_traducao_do_qt(app, idioma: str) -> bool:
    """Os textos do próprio Qt (botões Sim/Não, Cancelar, OK...) em português; em inglês já vêm assim."""
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator

    for tradutor in _tradutores:
        app.removeTranslator(tradutor)
    _tradutores.clear()
    if idioma != "pt":
        return False
    tradutor = QTranslator(app)
    pasta = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if tradutor.load(QLocale(QLocale.Language.Portuguese, QLocale.Country.Brazil), "qtbase", "_", pasta):
        app.installTranslator(tradutor)
        _tradutores.append(tradutor)
        return True
    log.info("Tradução do Qt para português não encontrada em %s", pasta)
    return False


def gravar_escolha(valor: str, config=None) -> None:
    """Guarda a escolha do menu ("auto", "pt" ou "en"); vale ao abrir o programa de novo."""
    if config is None:
        from PySide6.QtCore import QSettings

        from leitor import IDENTIFICADOR

        config = QSettings(IDENTIFICADOR, IDENTIFICADOR)
    config.setValue(CHAVE_CONFIG, valor if valor in IDIOMAS else "auto")
    config.sync()


def nome_do_idioma(codigo: Optional[str] = None) -> str:
    return IDIOMAS.get(codigo or _atual, codigo or _atual)


def decimal(numero: str) -> str:
    """Número já formatado com ponto ("1.5") no jeito do idioma: vírgula em português, ponto em inglês."""
    return numero.replace(".", ",") if atual() == "pt" else numero


def milhar(numero: int) -> str:
    """Número inteiro com separador de milhar: 12.345 em português, 12,345 em inglês."""
    texto = f"{numero:,}"
    return texto.replace(",", ".") if atual() == "pt" else texto
