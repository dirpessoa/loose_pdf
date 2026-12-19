"""Uma aba da janela: um documento aberto e as partes da tela que são só dele.

Cada aba tem o seu visualizador, as suas miniaturas, os seus marcadores e a
sua lista de anotações; trocar de aba é instantâneo e cada documento continua
na página, no zoom e na seleção em que estava. Os painéis da direita (OCR,
busca inteligente, diferenças) são um só e passam a mostrar a aba escolhida.
"""
from __future__ import annotations

from pathlib import Path

from leitor.documento import Documento
from leitor.miniaturas import Miniaturas
from leitor.painel_anotacoes import PainelAnotacoes
from leitor.painel_marcadores import PainelMarcadores
from leitor.visualizador import Visualizador
from leitor.idioma import tr  # noqa: E402


class Aba:
    def __init__(self) -> None:
        self.documento = Documento()
        self.visualizador = Visualizador(self.documento)
        self.miniaturas = Miniaturas(self.documento)
        self.miniaturas.setMaximumWidth(16777215)
        self.painel_marcadores = PainelMarcadores(self.documento)
        self.painel_anotacoes = PainelAnotacoes(self.documento)
        # texto lido pelo OCR nesta aba (número interno da página -> resultado)
        self.ocr_paginas: dict = {}
        self.ocr_areas: dict = {}
        self.ocr_ia: dict = {}  # páginas convertidas pela IA
        # análise de segurança feita ao abrir (em segundo plano)
        self.ficha_analise: object | None = None
        self.analise = None
        self.mostrar_aviso = False
        # comparação com outra versão (painel de diferenças)
        self.comparacao = None

    @property
    def widgets(self) -> tuple:
        return (self.visualizador, self.miniaturas, self.painel_marcadores, self.painel_anotacoes)

    def titulo(self) -> str:
        if not self.documento.aberto:
            return tr("Sem documento")
        return self.documento.nome + (" *" if self.documento.modificado else "")

    def dica(self) -> str:
        if self.documento.caminho is not None:
            return str(self.documento.caminho)
        return tr("{nome} (ainda não salvo)").format(nome=self.documento.nome) if self.documento.aberto else ""

    def mesmo_arquivo(self, caminho: Path) -> bool:
        if not self.documento.aberto or self.documento.caminho is None:
            return False
        try:
            return Path(self.documento.caminho).resolve() == Path(caminho).resolve()
        except OSError:
            return False

    def limpar_estado(self) -> None:
        """Esquece o que era do documento (ao fechar o documento desta aba)."""
        self.ocr_paginas.clear()
        self.ocr_areas.clear()
        self.ocr_ia.clear()
        self.ficha_analise = None
        self.analise = None
        self.mostrar_aviso = False
        self.comparacao = None

    def descartar(self) -> None:
        """Fecha o documento e apaga as partes da tela desta aba."""
        self.limpar_estado()
        self.documento.fechar()
        for w in self.widgets:
            w.hide()
            w.setParent(None)
            w.deleteLater()
