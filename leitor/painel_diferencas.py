"""Painel "Diferenças": o resultado da comparação do documento com outra versão.

Lista as diferenças agrupadas por página; clicar numa delas mostra o trecho na
página (com destaque). Cores: laranja = mudou, verde = só neste documento,
vermelho = só no outro arquivo (um tracinho marca onde o texto falta aqui).
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional, Union

import pymupdf
from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from leitor import comparar
from leitor.comparar import MAX_DIFERENCAS, MUDOU, SO_AQUI, SO_NO_OUTRO, Comparacao, resumo
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)
PAPEL = Qt.ItemDataRole.UserRole


class TrabalhoComparar(QThread):
    """Lê as palavras dos dois documentos e compara, sem travar a janela."""

    progresso = Signal(int, int, str)
    pronto = Signal(object)  # (resultado, palavras daqui, palavras do outro)
    falhou = Signal(str)

    def __init__(self, dados_aqui: bytes, outro: Union[bytes, Path, tuple], senha: Optional[str] = None,
                 parent=None) -> None:
        """`outro`: os bytes do outro PDF, o caminho dele ou as palavras já lidas (palavras, páginas sem texto)."""
        super().__init__(parent)
        self._dados = dados_aqui
        self._outro = outro
        self._senha = senha
        self._cancelado = False

    def cancelar(self) -> None:
        self._cancelado = True

    def _parar(self) -> bool:
        return self._cancelado

    def _ler(self, doc: pymupdf.Document, quem: str):
        return comparar.palavras(
            doc, lambda feitas, total: self.progresso.emit(feitas, total, tr("Lendo {quem} ({feitas} de {total})").format(quem=quem, feitas=feitas, total=total)),
            self._parar,
        )

    def run(self) -> None:
        try:
            doc = pymupdf.open(stream=self._dados, filetype="pdf")
            self._dados = b""
            palavras_aqui, sem_texto_aqui = self._ler(doc, tr("este documento"))
            doc.close()
            if isinstance(self._outro, tuple):
                palavras_outro, sem_texto_outro = self._outro
            else:
                if isinstance(self._outro, (bytes, bytearray)):
                    outro = pymupdf.open(stream=self._outro, filetype="pdf")
                else:
                    outro = pymupdf.open(self._outro)
                if outro.needs_pass and not outro.authenticate(self._senha or ""):
                    self.falhou.emit(tr("A senha do outro arquivo não confere."))
                    return
                palavras_outro, sem_texto_outro = self._ler(outro, tr("o outro arquivo"))
                outro.close()
            self.progresso.emit(0, 0, tr("Comparando o texto..."))
            resultado = comparar.comparar(palavras_aqui, palavras_outro, sem_texto_aqui, sem_texto_outro, self._parar)
        except comparar.ComparacaoCancelada:
            return
        except Exception as erro:  # noqa: BLE001 - o problema aparece numa mensagem
            log.exception("Falha ao comparar")
            self.falhou.emit(tr("Não consegui comparar os documentos:\n{erro}").format(erro=erro))
            return
        self.pronto.emit((resultado, palavras_aqui, palavras_outro))
CORES = {MUDOU: QColor(255, 150, 0), SO_AQUI: QColor(30, 160, 60), SO_NO_OUTRO: QColor(215, 35, 35)}


def cor_do_realce(tipo: str, atual: bool) -> QColor:
    cor = QColor(CORES[tipo])
    if tipo == SO_NO_OUTRO:
        cor.setAlpha(230)  # tracinho: bem visível
    else:
        cor.setAlpha(120 if atual else 60)
    return cor


def _amostra(tipo: str) -> QIcon:
    imagem = QPixmap(12, 12)
    imagem.fill(CORES[tipo])
    return QIcon(imagem)


class PainelDiferencas(QDockWidget):
    irPara = Signal(int)  # número da diferença
    pedirComparar = Signal()
    pedirVerNoOutro = Signal(int)
    pedirExportar = Signal()
    pedirFechar = Signal()
    pedirCancelar = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(tr("Diferenças"), parent)
        self.setObjectName("painelDiferencas")
        self.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)
        self._comparacao: Optional[Comparacao] = None
        self._itens: list[QTreeWidgetItem] = []

        conteudo = QWidget()
        coluna = QVBoxLayout(conteudo)
        coluna.setContentsMargins(6, 6, 6, 6)

        self.titulo = QLabel()
        self.titulo.setWordWrap(True)
        self.titulo.setTextFormat(Qt.TextFormat.PlainText)
        self.titulo.setStyleSheet("font-weight: 600;")
        self.resumo = QLabel()
        self.resumo.setWordWrap(True)
        self.resumo.setTextFormat(Qt.TextFormat.PlainText)
        self.avisos = QLabel()
        self.avisos.setWordWrap(True)
        self.avisos.setTextFormat(Qt.TextFormat.PlainText)
        self.avisos.setStyleSheet("color: #8a4b00;")

        self.legenda = QWidget()
        linha_legenda = QHBoxLayout(self.legenda)
        linha_legenda.setContentsMargins(0, 0, 0, 0)
        for tipo, texto in ((MUDOU, tr("Mudou")), (SO_AQUI, tr("Só neste")), (SO_NO_OUTRO, tr("Só no outro"))):
            amostra = QLabel()
            amostra.setPixmap(_amostra(tipo).pixmap(12, 12))
            linha_legenda.addWidget(amostra)
            linha_legenda.addWidget(QLabel(texto))
            linha_legenda.addSpacing(8)
        linha_legenda.addStretch()

        self.area_progresso = QWidget()
        coluna_progresso = QVBoxLayout(self.area_progresso)
        coluna_progresso.setContentsMargins(0, 0, 0, 0)
        linha_estado = QHBoxLayout()
        self.estado = QLabel()
        self.estado.setWordWrap(True)
        self.botao_cancelar = QPushButton(tr("Cancelar"))
        linha_estado.addWidget(self.estado, 1)
        linha_estado.addWidget(self.botao_cancelar)
        self.barra = QProgressBar()
        self.barra.setTextVisible(False)
        self.barra.setMaximumHeight(10)
        coluna_progresso.addLayout(linha_estado)
        coluna_progresso.addWidget(self.barra)
        self.area_progresso.hide()

        self.arvore = QTreeWidget()
        self.arvore.setHeaderHidden(True)
        self.arvore.setUniformRowHeights(False)
        self.arvore.setWordWrap(True)
        self.arvore.setTextElideMode(Qt.TextElideMode.ElideRight)

        navegacao = QHBoxLayout()
        self.botao_anterior = QPushButton(tr("◀ Anterior"))
        self.botao_proxima = QPushButton(tr("Próxima ▶"))
        self.posicao = QLabel()
        navegacao.addWidget(self.botao_anterior)
        navegacao.addWidget(self.botao_proxima)
        navegacao.addStretch()
        navegacao.addWidget(self.posicao)

        acoes = QHBoxLayout()
        self.botao_ver_outro = QPushButton(tr("Ver no outro arquivo"))
        self.botao_ver_outro.setToolTip(tr("Abre o outro arquivo numa aba, no mesmo trecho (com as diferenças marcadas)"))
        self.botao_exportar = QPushButton(tr("Exportar..."))
        self.botao_exportar.setToolTip(tr("Salvar a lista de diferenças num arquivo de texto (Markdown)"))
        self.botao_fechar = QPushButton(tr("Fechar"))
        self.botao_fechar.setToolTip(tr("Tirar as marcas da comparação"))
        acoes.addWidget(self.botao_ver_outro)
        acoes.addWidget(self.botao_exportar)
        acoes.addStretch()
        acoes.addWidget(self.botao_fechar)

        self.vazio = QWidget()
        coluna_vazio = QVBoxLayout(self.vazio)
        coluna_vazio.setContentsMargins(0, 0, 0, 0)
        explicacao = QLabel(
            tr("Compare o documento aberto com outra versão dele (por exemplo, o contrato de antes e o de agora) para ver o que mudou no texto.\n\nAs diferenças aparecem aqui e ficam marcadas nas páginas:\n• laranja: o trecho mudou\n• verde: só existe neste documento\n• vermelho: só existe no outro (o tracinho mostra onde falta aqui)\n\nImagens e desenhos não são comparados; páginas escaneadas precisam do OCR (OCR > Tornar pesquisável) antes.")
        )
        explicacao.setWordWrap(True)
        explicacao.setStyleSheet("color: #555; padding: 4px;")
        self.botao_comparar = QPushButton(tr("Comparar com outra versão..."))
        coluna_vazio.addWidget(explicacao)
        coluna_vazio.addWidget(self.botao_comparar)
        coluna_vazio.addStretch()

        self.conteudo_resultado = QWidget()
        coluna_resultado = QVBoxLayout(self.conteudo_resultado)
        coluna_resultado.setContentsMargins(0, 0, 0, 0)
        for w in (self.titulo, self.resumo, self.avisos, self.legenda):
            coluna_resultado.addWidget(w)
        coluna_resultado.addWidget(self.arvore, 1)
        coluna_resultado.addLayout(navegacao)
        coluna_resultado.addLayout(acoes)

        coluna.addWidget(self.area_progresso)
        coluna.addWidget(self.conteudo_resultado, 1)
        coluna.addWidget(self.vazio, 1)
        self.setWidget(conteudo)
        self.setMinimumWidth(300)

        self.arvore.itemClicked.connect(self._clicou)
        self.arvore.itemActivated.connect(self._clicou)
        self.botao_anterior.clicked.connect(lambda: self.passo(-1))
        self.botao_proxima.clicked.connect(lambda: self.passo(+1))
        self.botao_ver_outro.clicked.connect(self._ver_no_outro)
        self.botao_exportar.clicked.connect(self.pedirExportar.emit)
        self.botao_fechar.clicked.connect(self.pedirFechar.emit)
        self.botao_comparar.clicked.connect(self.pedirComparar.emit)
        self.botao_cancelar.clicked.connect(self.pedirCancelar.emit)
        self.mostrar(None, "")

    # ---------------------------------------------------------------- dados
    @property
    def comparacao(self) -> Optional[Comparacao]:
        return self._comparacao

    def mostrar(self, comparacao: Optional[Comparacao], nome_aqui: str) -> None:
        """Mostra a comparação da aba da tela (None: a explicação de como comparar)."""
        self._comparacao = comparacao
        self.arvore.clear()
        self._itens = []
        self.vazio.setVisible(comparacao is None)
        self.conteudo_resultado.setVisible(comparacao is not None)
        if comparacao is None:
            return
        resultado = comparacao.resultado
        self.titulo.setText(tr("“{nome_aqui}” comparado com “{nome_outro}”").format(nome_aqui=nome_aqui, nome_outro=comparacao.nome_outro))
        contagem = resultado.contagem()
        total = len(resultado.diferencas)
        if total == 0:
            texto = tr("Nenhuma diferença no texto.")
        else:
            texto = (tr("{total} diferença(s): {v} mudaram, {v2} só neste, {v3} só no outro.").format(total=total, v=contagem[MUDOU], v2=contagem[SO_AQUI], v3=contagem[SO_NO_OUTRO]))
        self.resumo.setText(tr("{texto} O texto é {v}% igual.").format(texto=texto, v=round(100 * resultado.parecenca)))
        avisos = []
        if resultado.cortado:
            avisos.append(tr("Os documentos são muito diferentes: a lista mostra só as primeiras {MAX_DIFERENCAS}.").format(MAX_DIFERENCAS=MAX_DIFERENCAS))
        if resultado.sem_texto_aqui:
            avisos.append(tr("Este documento tem {v} página(s) sem texto (escaneadas?): elas não entraram na comparação. Use OCR > Tornar pesquisável antes.").format(v=len(resultado.sem_texto_aqui)))
        if resultado.sem_texto_outro:
            avisos.append(tr("O outro arquivo tem {v} página(s) sem texto (escaneadas?): elas não entraram na comparação.").format(v=len(resultado.sem_texto_outro)))
        self.avisos.setText("\n".join(avisos))
        self.avisos.setVisible(bool(avisos))
        self.legenda.setVisible(total > 0)
        grupos: dict[int, QTreeWidgetItem] = {}
        for n, d in enumerate(resultado.diferencas):
            grupo = grupos.get(d.pagina)
            if grupo is None:
                grupo = QTreeWidgetItem([tr("Página {v}").format(v=d.pagina + 1) if d.pagina >= 0 else tr("Sem lugar neste documento")])
                grupo.setFlags(Qt.ItemFlag.ItemIsEnabled)
                fonte = grupo.font(0)
                fonte.setBold(True)
                grupo.setFont(0, fonte)
                self.arvore.addTopLevelItem(grupo)
                grupos[d.pagina] = grupo
            if d.tipo == MUDOU:
                texto = tr("Neste: {v}\nNo outro: {v2}").format(v=resumo(d.texto_aqui, 70), v2=resumo(d.texto_outro, 70))
                dica = tr("Mudou.\n\nNeste documento:\n{v}\n\nNo outro arquivo").format(v=resumo(d.texto_aqui, 600))
                dica += tr(" (página {v}):\n{v2}").format(v=d.pagina_outro + 1, v2=resumo(d.texto_outro, 600))
            elif d.tipo == SO_AQUI:
                texto = tr("Só neste: {v}").format(v=resumo(d.texto_aqui, 80))
                dica = tr("Só existe neste documento:\n{v}").format(v=resumo(d.texto_aqui, 600))
            else:
                texto = tr("Só no outro: {v}").format(v=resumo(d.texto_outro, 80))
                dica = (tr("Só existe no outro arquivo (página {v}); o tracinho vermelho mostra onde falta aqui:\n{v2}").format(v=d.pagina_outro + 1, v2=resumo(d.texto_outro, 600)))
            item = QTreeWidgetItem([texto])
            item.setIcon(0, _amostra(d.tipo))
            item.setToolTip(0, dica)
            item.setData(0, PAPEL, n)
            grupo.addChild(item)
            self._itens.append(item)
        self.arvore.expandAll()
        self.marcar_atual(comparacao.atual)

    def marcar_atual(self, n: Optional[int]) -> None:
        total = len(self._itens)
        self.botao_anterior.setEnabled(total > 0)
        self.botao_proxima.setEnabled(total > 0)
        self.botao_ver_outro.setEnabled(self._comparacao is not None and n is not None)
        if n is None or not (0 <= n < total):
            self.posicao.setText(tr("{total} no total").format(total=total) if total else "")
            self.arvore.clearSelection()
            return
        self.arvore.blockSignals(True)
        self.arvore.setCurrentItem(self._itens[n])
        self.arvore.blockSignals(False)
        self.arvore.scrollToItem(self._itens[n])
        self.posicao.setText(tr("{v} de {total}").format(v=n + 1, total=total))

    def passo(self, direcao: int) -> None:
        total = len(self._itens)
        if not total or self._comparacao is None:
            return
        atual = self._comparacao.atual
        if atual is None:
            n = 0 if direcao > 0 else total - 1
        else:
            n = (atual + direcao) % total
        self.irPara.emit(n)

    def _clicou(self, item: QTreeWidgetItem, _coluna: int = 0) -> None:
        n = item.data(0, PAPEL)
        if n is not None:
            self.irPara.emit(int(n))

    def _ver_no_outro(self) -> None:
        if self._comparacao is not None and self._comparacao.atual is not None:
            self.pedirVerNoOutro.emit(self._comparacao.atual)

    # -------------------------------------------------------------- progresso
    def iniciar_progresso(self, texto: str) -> None:
        self.estado.setText(texto)
        self.barra.setRange(0, 0)
        self.botao_cancelar.setEnabled(True)
        self.area_progresso.show()

    def atualizar_progresso(self, feitas: int, total: int, texto: str) -> None:
        self.estado.setText(texto)
        if total > 0:
            self.barra.setRange(0, total)
            self.barra.setValue(feitas)
        else:
            self.barra.setRange(0, 0)

    def terminar_progresso(self) -> None:
        self.area_progresso.hide()
