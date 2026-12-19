"""Área que mostra as páginas, com rolagem contínua, zoom, seleção de texto e anotações.

As páginas são desenhadas só quando aparecem na tela e ficam guardadas num cache
com limite de memória. Em telas com escala do Windows (125%, 150%...), o desenho
é feito na resolução real da tela, para o texto sair nítido.
"""

from __future__ import annotations

import bisect
import html
from collections import OrderedDict
from dataclasses import dataclass
from enum import Enum, auto

import numpy as np
import pymupdf
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QCompleter, QLabel, QLineEdit, QMenu, QPlainTextEdit, QScrollArea, QToolTip, QVBoxLayout,
    QWidget,
)

from leitor import formulario
from leitor import links as mod_links
from leitor import selecao
from leitor.documento import Documento
from leitor.idioma import tr  # noqa: E402

ESCALA_TELA = 96 / 72  # em 100%, 1 ponto do PDF = 1,333 pixel da tela
ZOOM_MIN = 0.25
ZOOM_MAX = 3.0
CACHE_MAX_BYTES = 256 * 1024 * 1024
MAX_LADO_PIXELS = 12000
MARGEM_DESTINO = 6.0  # o marcador criado na página aponta um pouco acima do texto
MAX_HISTORICO = 50  # pontos guardados para o "Voltar"

COR_FUNDO = QColor("#d9dce1")
COR_TARJA = QColor(0, 0, 0, 90)
COR_FUNDO_NOTURNO = QColor("#202124")
# Modo noturno: inverte claro e escuro e gira as cores meia volta, para que o
# amarelo continue amarelo e o azul continue azul (o mesmo truque dos sites com
# tema escuro). Depois, fundo cinza-escuro e letra cinza-clara, que cansam menos
# que preto e branco puros.
_GIRO_DE_COR = np.array([[-0.574, 1.430, 0.144],
                         [0.426, 0.430, 0.144],
                         [0.426, 1.430, -0.856]], dtype=np.float32)
_NOTURNO_BASE, _NOTURNO_FAIXA = 28.0, 200.0 / 255.0
COR_SELECAO = QColor(0, 120, 215, 70)
COR_BUSCA = QColor(255, 210, 0, 90)
COR_BUSCA_ATUAL = QColor(255, 120, 0, 120)
COR_AREA = QColor(255, 200, 0, 70)
COR_CAMPO = QColor(40, 120, 230, 30)  # campos de formulário para preencher: fundo azul bem claro
COR_CAMPO_BORDA = QColor(40, 120, 230, 120)


class Ferramenta(Enum):
    SELECIONAR = auto()
    DESTACAR = auto()  # marcar texto: destacar, sublinhar ou tachar (o estilo e a cor ficam na janela)
    NOTA = auto()
    LER_AREA = auto()  # arrastar um retângulo para ler o texto dele (OCR)
    LER_FORMULA = auto()  # arrastar um retângulo sobre uma fórmula para a IA ler (LaTeX)
    TEXTO = auto()  # caixa de texto: clicar (ou arrastar para escolher a largura)
    TARJA = auto()  # marcar o que esconder: arrastar sobre o texto (com Shift, uma área livre)


@dataclass
class Geometria:
    largura: float  # em pontos, como aparece (já girada)
    altura: float
    para_tela: pymupdf.Matrix  # sem rotação -> girada
    para_pdf: pymupdf.Matrix  # girada -> sem rotação


class CacheImagens:
    """Guarda as últimas páginas desenhadas, até um limite de memória."""

    def __init__(self, limite: int = CACHE_MAX_BYTES) -> None:
        self.limite = limite
        self._itens: OrderedDict[tuple, QImage] = OrderedDict()
        self._bytes = 0

    def pegar(self, chave):
        imagem = self._itens.get(chave)
        if imagem is not None:
            self._itens.move_to_end(chave)
        return imagem

    def guardar(self, chave, imagem: QImage) -> None:
        self._itens[chave] = imagem
        self._bytes += imagem.sizeInBytes()
        while self._bytes > self.limite and len(self._itens) > 1:
            _, velha = self._itens.popitem(last=False)
            self._bytes -= velha.sizeInBytes()

    def limpar(self) -> None:
        self._itens.clear()
        self._bytes = 0


def desenhar_pagina(pagina: pymupdf.Page, escala: float, noturno: bool = False) -> QImage:
    """Desenha a página (com anotações) numa imagem do Qt."""
    lado = max(pagina.rect.width, pagina.rect.height) * escala
    if lado > MAX_LADO_PIXELS:
        escala *= MAX_LADO_PIXELS / lado
    pix = pagina.get_pixmap(matrix=pymupdf.Matrix(escala, escala), alpha=False, annots=True)
    if noturno:
        return cores_noturnas(pix)
    return pixmap_para_qimage(pix)


def cores_noturnas(pix: pymupdf.Pixmap) -> QImage:
    """A página com fundo escuro e letra clara (veja _GIRO_DE_COR)."""
    largura, altura = pix.width, pix.height
    rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(altura, pix.stride)[:, : largura * 3]
    claro = 255.0 - rgb.reshape(altura, largura, 3).astype(np.float32)
    girado = claro @ _GIRO_DE_COR.T
    saida = np.clip(girado * _NOTURNO_FAIXA + _NOTURNO_BASE, 0, 255).astype(np.uint8)
    amostras = saida.tobytes()
    imagem = QImage(amostras, largura, altura, largura * 3, QImage.Format.Format_RGB888)
    copia = imagem.copy()
    del imagem, amostras
    return copia


def pixmap_para_qimage(pix: pymupdf.Pixmap) -> QImage:
    """Converte com cópia. A variável `amostras` mantém os bytes vivos até a cópia
    terminar; sem ela, o Python pode liberar a memória antes e a imagem sai com lixo."""
    amostras = pix.samples
    imagem = QImage(amostras, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888)
    copia = imagem.copy()
    del imagem, amostras
    return copia


def dica_segura(texto: str, limite: int = 300) -> str:
    """Texto de dica sempre como texto simples: um PDF não consegue pôr formatação (HTML) na dica."""
    if len(texto) > limite:
        texto = texto[:limite] + "…"
    return "<p>" + html.escape(texto).replace("\n", "<br>") + "</p>"


def executar_menu(menu: QMenu, ponto: QPoint):
    """Mostra o menu e devolve a opção escolhida (separado para os testes poderem escolher)."""
    return menu.exec(ponto)


def descrever_campo(campo) -> str:
    """Dica do campo: o rótulo e, quando ajuda, o que fazer com ele."""
    rotulo = campo.rotulo or tr("Campo sem nome")
    if campo.tipo == formulario.ASSINATURA:
        return tr("{rotulo}\n(campo de assinatura digital: o Loose PDF não assina)").format(rotulo=rotulo)
    if campo.tipo == formulario.BOTAO:
        return tr("{rotulo}\n(botão do formulário: por segurança, não é executado)").format(rotulo=rotulo)
    if campo.bloqueado:
        return tr("{rotulo}\n(bloqueado pelo próprio PDF)").format(rotulo=rotulo)
    if campo.tipo in (formulario.ESCOLHA, formulario.LISTA):
        escolhido = campo.texto_da_opcao(str(campo.valor)) if campo.valor else tr("nada")
        return tr("{rotulo}\nEscolhido: {escolhido} (clique para trocar)").format(rotulo=rotulo, escolhido=escolhido)
    return rotulo


class _FiltroEditor(QObject):
    """Teclas do campo em edição: Enter confirma, Esc desiste, Tab vai para o próximo campo.
    Ao clicar fora, o que foi digitado fica."""

    def __init__(self, visualizador: "Visualizador", multilinha: bool) -> None:
        super().__init__(visualizador)
        self.v = visualizador
        self.multilinha = multilinha

    def _acao_da_tecla(self, evento):
        tecla = evento.key()
        ctrl = bool(evento.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if tecla == Qt.Key.Key_Escape:
            return lambda: self.v.terminar_edicao(salvar=False)
        if tecla == Qt.Key.Key_Backtab or (
            tecla == Qt.Key.Key_Tab and evento.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            return lambda: self.v.terminar_edicao(direcao=-1)
        if tecla == Qt.Key.Key_Tab:
            return lambda: self.v.terminar_edicao(direcao=1)
        if tecla in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (ctrl or not self.multilinha):
            return lambda: self.v.terminar_edicao()
        return None

    def eventFilter(self, objeto, evento) -> bool:
        tipo = evento.type()
        if tipo == QEvent.Type.ShortcutOverride:
            # sem isso, o Esc e o Enter iriam para os atalhos da janela
            if self._acao_da_tecla(evento) is not None:
                evento.accept()
                return True
        elif tipo == QEvent.Type.KeyPress:
            acao = self._acao_da_tecla(evento)
            if acao is not None:
                acao()
                return True
        elif tipo == QEvent.Type.FocusOut:
            # menu do botão direito do campo ou troca de janela: continua editando
            if evento.reason() not in (Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason):
                QTimer.singleShot(0, self.v.terminar_edicao_se_sem_foco)
        return False


class EditorCampo:
    """Caixa de digitação posta em cima de um campo de texto da página."""

    def __init__(self, visualizador: "Visualizador", indice: int, campo) -> None:
        self.indice = indice
        self.campo = campo
        pai = visualizador.widget_pagina(indice)
        if campo.multilinha:
            caixa = QPlainTextEdit(pai)
            caixa.setPlainText(str(campo.valor or ""))
            caixa.setTabChangesFocus(False)
        else:
            caixa = QLineEdit(pai)
            caixa.setText(str(campo.valor or ""))
            if campo.senha:
                caixa.setEchoMode(QLineEdit.EchoMode.Password)
            caixa.setMaxLength(campo.max_letras or formulario.MAX_LETRAS_TEXTO)
            if campo.opcoes:  # caixa de escolha que aceita digitar: sugere as opções
                sugestoes = QCompleter([o[1] for o in campo.opcoes], caixa)
                sugestoes.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
                caixa.setCompleter(sugestoes)
            caixa.selectAll()
        caixa.setStyleSheet(
            "QLineEdit, QPlainTextEdit { background: white; color: black; border: 2px solid #1a73e8; }"
        )
        caixa.setToolTip(campo.rotulo)
        self.caixa = caixa
        self.filtro = _FiltroEditor(visualizador, campo.multilinha)
        caixa.installEventFilter(self.filtro)
        self.posicionar(visualizador)
        caixa.show()
        caixa.setFocus(Qt.FocusReason.OtherFocusReason)

    def posicionar(self, visualizador: "Visualizador") -> None:
        escala = visualizador.escala(self.indice)
        tela = visualizador.para_tela(self.indice, self.campo.rect)
        # largura e altura do campo no sentido do texto dele (em página girada, o campo
        # aparece em pé; a caixa de digitação fica deitada, para dar para ler o que se digita)
        largura = self.campo.rect.width * escala
        altura_campo = self.campo.rect.height * escala
        if self.campo.multilinha:
            pixels = max(11, min(32, round(10 * escala)))
        else:
            pixels = max(11, min(32, round(min(altura_campo, largura * 2) * 0.6)))
        letra = self.caixa.font()
        letra.setPixelSize(pixels)
        self.caixa.setFont(letra)
        largura = max(60, round(largura))
        altura = max(round(altura_campo), pixels + 10)
        pai = self.caixa.parentWidget()
        x = min(round(tela.x()), max(0, pai.width() - largura))
        y = min(round(tela.y()), max(0, pai.height() - altura))
        self.caixa.setGeometry(x, y, largura, altura)

    def texto(self) -> str:
        if isinstance(self.caixa, QPlainTextEdit):
            return self.caixa.toPlainText()
        texto = self.caixa.text()
        for gravado, mostrado in self.campo.opcoes:  # digitou o texto de uma opção: grava o valor dela
            if texto == mostrado:
                return gravado
        return texto

    def tem_foco(self) -> bool:
        foco = QApplication.focusWidget()
        return foco is not None and (foco is self.caixa or self.caixa.isAncestorOf(foco))

    def fechar(self) -> None:
        self.caixa.removeEventFilter(self.filtro)
        self.caixa.hide()
        self.caixa.deleteLater()
        self.filtro.deleteLater()


class Fundo(QWidget):
    """Fundo cinza atrás das páginas (pintado aqui, sem depender de estilo)."""

    cor = COR_FUNDO

    def paintEvent(self, evento) -> None:
        QPainter(self).fillRect(evento.rect(), self.cor)


class PaginaWidget(QWidget):
    """Uma página na tela. Desenha a imagem e cuida do mouse."""

    def __init__(self, visualizador: "Visualizador", indice: int) -> None:
        super().__init__()
        self.v = visualizador
        self.indice = indice
        self._inicio: QPointF | None = None
        self._atual: QPointF | None = None
        self._dica_visivel = False
        self._dica_atual = ""
        self._depois_do_duplo = False  # o soltar que vem depois de um clique duplo não segue link
        self._campo_apertado: int | None = None  # xref do campo de formulário onde o botão desceu
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # Ctrl+C funciona depois de clicar na página
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    # --------------------------------------------------------------- desenho
    def paintEvent(self, evento) -> None:
        pintor = QPainter(self)
        imagem = self.v.imagem(self.indice, self.devicePixelRatioF())
        if imagem is not None:
            pintor.drawImage(QPointF(0, 0), imagem)
        else:
            pintor.fillRect(self.rect(), COR_FUNDO_NOTURNO if self.v.noturno else Qt.GlobalColor.white)
        pintor.setPen(QPen(QColor(0, 0, 0, 70)))
        pintor.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if self.v.mostrar_campos:
            pintor.setPen(QPen(COR_CAMPO_BORDA, 1))
            pintor.setBrush(COR_CAMPO)
            for campo in self.v.campos(self.indice):
                if campo.preenchivel:
                    pintor.drawRect(self.v.para_tela(self.indice, campo.rect))
            pintor.setBrush(Qt.BrushStyle.NoBrush)

        for retangulo, atual in self.v.realces_busca(self.indice):
            pintor.fillRect(self.v.para_tela(self.indice, retangulo), COR_BUSCA_ATUAL if atual else COR_BUSCA)
        for retangulo, cor, contorno in self.v.realces(self.indice):
            tela = self.v.para_tela(self.indice, retangulo)
            if tela.width() < 3:  # tracinho (onde falta texto): pelo menos 3 pixels
                tela = QRectF(tela.center().x() - 1.5, tela.top(), 3, tela.height())
            pintor.fillRect(tela, cor)
            if contorno:
                forte = QColor(cor)
                forte.setAlpha(255)
                pintor.setPen(QPen(forte, 2))
                pintor.setBrush(Qt.BrushStyle.NoBrush)
                pintor.drawRect(tela.adjusted(-2, -2, 2, 2))
        cor = {Ferramenta.DESTACAR: COR_AREA, Ferramenta.TARJA: COR_TARJA}.get(self.v.ferramenta, COR_SELECAO)
        for retangulo in self.v.retangulos_selecao(self.indice):
            tela = self.v.para_tela(self.indice, retangulo)
            pintor.fillRect(tela, cor)
            if self.v.ferramenta in (Ferramenta.LER_AREA, Ferramenta.LER_FORMULA, Ferramenta.TEXTO):
                caneta = QPen(QColor(0, 90, 200), 1.5, Qt.PenStyle.DashLine)
                pintor.setPen(caneta)
                pintor.drawRect(tela)

    # ----------------------------------------------------------------- mouse
    def mousePressEvent(self, evento) -> None:
        if evento.button() == Qt.MouseButton.BackButton:  # botão "voltar" do mouse
            self.v.voltar()
            return
        if evento.button() == Qt.MouseButton.LeftButton:
            campo = self.v.campo_em(self.indice, evento.position())
            if campo is not None:  # clique num campo de formulário: preencher, e não selecionar texto
                self._campo_apertado = campo.xref
                self.v.limpar_selecao()
                return
            self._inicio = self._atual = evento.position()
            if self.v.ferramenta != Ferramenta.NOTA:
                self.v.limpar_selecao()
        super().mousePressEvent(evento)

    def mouseMoveEvent(self, evento) -> None:
        if self._inicio is not None and evento.buttons() & Qt.MouseButton.LeftButton:
            self._atual = evento.position()
            area_livre = self.v.ferramenta in (Ferramenta.LER_AREA, Ferramenta.LER_FORMULA, Ferramenta.TEXTO) or (
                self.v.ferramenta == Ferramenta.TARJA and evento.modifiers() & Qt.KeyboardModifier.ShiftModifier
            )
            if area_livre:
                self.v.atualizar_area(self.indice, self._inicio, self._atual)
            elif self.v.ferramenta in (Ferramenta.SELECIONAR, Ferramenta.DESTACAR, Ferramenta.TARJA):
                self.v.atualizar_selecao(self.indice, self._inicio, self._atual)
            self.v.rolar_se_perto_da_borda(self.mapTo(self.v.viewport(), evento.position().toPoint()))
            return
        self._atualizar_dica_e_cursor(evento)

    def mouseReleaseEvent(self, evento) -> None:
        if evento.button() == Qt.MouseButton.LeftButton and self._campo_apertado is not None:
            xref, self._campo_apertado = self._campo_apertado, None
            campo = self.v.campo_em(self.indice, evento.position())
            if campo is not None and campo.xref == xref:
                self.v.abrir_campo(self.indice, campo)
            return
        if evento.button() != Qt.MouseButton.LeftButton or self._inicio is None:
            return super().mouseReleaseEvent(evento)
        inicio, fim = self._inicio, evento.position()
        self._inicio = self._atual = None
        arrastou = (fim - inicio).manhattanLength() > 4
        ferramenta = self.v.ferramenta
        if ferramenta == Ferramenta.NOTA:
            if not arrastou and self.v.anotacao_em(self.indice, fim) is None:
                self.v.pedirNota.emit(self.indice, self.v.para_pdf(self.indice, fim))
        elif ferramenta == Ferramenta.DESTACAR:
            if arrastou:
                retangulos = self.v.retangulos_selecao(self.indice)
                self.v.limpar_selecao()
                if retangulos:
                    self.v.pedirDestaque.emit(self.indice, retangulos)
        elif ferramenta == Ferramenta.TARJA:
            if arrastou:
                retangulos = self.v.retangulos_selecao(self.indice)
                self.v.limpar_selecao()
                if retangulos:
                    self.v.pedirTarja.emit(self.indice, retangulos)
        elif ferramenta == Ferramenta.LER_AREA:
            area = self.v.area_selecionada(self.indice) if arrastou else None
            self.v.limpar_selecao()
            if area is not None:
                self.v.pedirLerArea.emit(self.indice, area)
        elif ferramenta == Ferramenta.LER_FORMULA:
            area = self.v.area_selecionada(self.indice) if arrastou else None
            self.v.limpar_selecao()
            if area is None and not arrastou:  # um clique numa imagem de fórmula: lê a imagem inteira
                area = self.v.imagem_de_formula_em(self.indice, fim)
            if area is not None:
                self.v.pedirLerFormula.emit(self.indice, area)
        elif ferramenta == Ferramenta.TEXTO:
            area = self.v.area_selecionada(self.indice) if arrastou else None
            self.v.limpar_selecao()
            if area is None and not arrastou and self.v.anotacao_em(self.indice, fim) is None:
                ponto = self.v.para_pdf(self.indice, fim)
                area = pymupdf.Rect(ponto, ponto)  # só um clique: a largura vem do texto
            if area is not None:
                self.v.pedirCaixaTexto.emit(self.indice, area)
        else:
            if not arrastou:
                self.v.limpar_selecao()
                # clique (sem arrastar) num link: vai até o destino
                link = self.v.link_em(self.indice, fim)
                duplo, self._depois_do_duplo = self._depois_do_duplo, False
                if link is not None and not duplo and self.v.link_em(self.indice, inicio) is link:
                    self.v.seguir_link(link)
                    return
        self._depois_do_duplo = False
        self.update()

    def mouseDoubleClickEvent(self, evento) -> None:
        campo = self.v.campo_em(self.indice, evento.position())
        if campo is not None and evento.button() == Qt.MouseButton.LeftButton:
            self._campo_apertado = campo.xref  # vale como um segundo clique no campo
            return
        self._depois_do_duplo = True
        anotacao = self.v.anotacao_em(self.indice, evento.position())
        if anotacao and anotacao["tipo"] in ("Text", "FreeText"):
            self.v.pedirEditarNota.emit(self.indice, anotacao["xref"])
            return
        super().mouseDoubleClickEvent(evento)

    def contextMenuEvent(self, evento) -> None:
        menu = QMenu(self)
        posicao = QPointF(evento.pos())
        if self.v.pode_voltar:
            menu.addAction(tr("Voltar ao ponto anterior (Alt+←)"), self.v.voltar)
            menu.addSeparator()
        link = self.v.link_em(self.indice, posicao)
        if link is not None:
            if link.interno:
                menu.addAction(tr("Ir para a página {v} (destino do link)").format(v=link.pagina + 1),
                               lambda: self.v.seguir_link(link))
            elif link.endereco:
                menu.addAction(tr("Copiar endereço do link"), lambda: self.v.pedirCopiar.emit(link.endereco))
            menu.addSeparator()
        anotacao = self.v.anotacao_em(self.indice, posicao)
        if anotacao:
            if anotacao["tipo"] in ("Text", "FreeText"):
                menu.addAction(
                    tr("Editar nota") if anotacao["tipo"] == "Text" else tr("Editar o texto da caixa"),
                    lambda: self.v.pedirEditarNota.emit(self.indice, anotacao["xref"]),
                )
            menu.addAction(
                tr("Excluir anotação"), lambda: self.v.pedirExcluirAnotacao.emit(self.indice, anotacao["xref"])
            )
            menu.addSeparator()
        selecionado = self.v.tem_selecao(self.indice)
        if selecionado:
            menu.addAction(tr("Copiar texto"), self.v.copiar_selecao)
            menu.addAction(tr("{acao} seleção").format(acao=self.v.nome_marcacao), self.v.destacar_selecao)
            menu.addAction(tr("Criar marcador com este texto"), self.v.marcador_da_selecao)
            menu.addAction(tr("Tarjar seleção (esconder de verdade)"), self.v.tarjar_selecao)
            menu.addSeparator()
        area = self.v.area_selecionada(self.indice)
        imagem_formula = self.v.imagem_de_formula_em(self.indice, posicao) if self.v.ler_formulas else None
        if imagem_formula is not None and area is None:
            menu.addAction(tr("Ler esta fórmula (IA)"), lambda: self.v.pedirLerFormula.emit(self.indice, imagem_formula))
            menu.addSeparator()
        if area is not None:
            menu.addAction(tr("Ler o texto desta área (OCR)"), lambda: self.v.pedirLerArea.emit(self.indice, area))
            if self.v.ler_formulas:
                menu.addAction(tr("Ler esta área como fórmula (IA)"),
                               lambda: self.v.pedirLerFormula.emit(self.indice, area))
            menu.addAction(tr("Tarjar esta área (esconder de verdade)"),
                           lambda: self.v.pedirTarja.emit(self.indice, [area]))
        menu.addAction(tr("Ler o texto desta página (OCR)"), lambda: self.v.pedirLerPagina.emit(self.indice))
        menu.addSeparator()
        ponto = self.v.para_pdf(self.indice, posicao)
        if selecionado:
            linhas = self.v.retangulos_selecao(self.indice)
            menu.addAction(tr("Ler a seleção em voz alta"),
                           lambda: self.v.pedirLerEmVozAlta.emit(self.indice, 0.0, linhas))
        menu.addAction(tr("Ler em voz alta a partir daqui"),
                       lambda: self.v.pedirLerEmVozAlta.emit(self.indice, float(ponto.y) - 3, None))
        menu.addSeparator()
        menu.addAction(tr("Adicionar nota aqui"), lambda: self.v.pedirNota.emit(self.indice, ponto))
        if not selecionado:
            menu.addAction(tr("Criar marcador aqui"), lambda: self.v.marcador_no_ponto(self.indice, posicao))
        if self.v.documento.e_pagina_de_sumario(self.indice):
            menu.addSeparator()
            menu.addAction(tr("Excluir a página de sumário"), self.v.pedirExcluirSumario.emit)
        menu.exec(evento.globalPos())

    def leaveEvent(self, evento) -> None:
        if self._dica_visivel:
            QToolTip.hideText()
            self._dica_visivel = False
            self._dica_atual = ""
        super().leaveEvent(evento)

    def _mostrar_dica(self, evento, texto: str) -> None:
        if not self._dica_visivel or texto != self._dica_atual:
            QToolTip.showText(evento.globalPosition().toPoint(), dica_segura(texto), self)
        self._dica_visivel = True
        self._dica_atual = texto

    def _atualizar_dica_e_cursor(self, evento) -> None:
        campo = self.v.campo_em(self.indice, evento.position())
        if campo is not None:
            if not campo.preenchivel:
                self.setCursor(Qt.CursorShape.ForbiddenCursor)
            elif campo.tipo == formulario.TEXTO:
                self.setCursor(Qt.CursorShape.IBeamCursor)
            else:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            self._mostrar_dica(evento, descrever_campo(campo))
            return
        anotacao = self.v.anotacao_em(self.indice, evento.position())
        if anotacao and anotacao["tipo"] == "Text":
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self._mostrar_dica(evento, anotacao["texto"] or tr("(nota vazia)"))
            return
        if self.v.ferramenta == Ferramenta.SELECIONAR:
            link = self.v.link_em(self.indice, evento.position())
            if link is not None:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                self._mostrar_dica(evento, link.descricao())
                return
        if self._dica_visivel:
            QToolTip.hideText()
            self._dica_visivel = False
            self._dica_atual = ""
        cursores = {
            Ferramenta.SELECIONAR: Qt.CursorShape.IBeamCursor,
            Ferramenta.DESTACAR: Qt.CursorShape.CrossCursor,
            Ferramenta.NOTA: Qt.CursorShape.PointingHandCursor,
            Ferramenta.LER_AREA: Qt.CursorShape.CrossCursor,
            Ferramenta.LER_FORMULA: Qt.CursorShape.CrossCursor,
            Ferramenta.TEXTO: Qt.CursorShape.CrossCursor,
            Ferramenta.TARJA: Qt.CursorShape.CrossCursor,
        }
        self.setCursor(cursores.get(self.v.ferramenta, Qt.CursorShape.ArrowCursor))


class Visualizador(QScrollArea):
    """Mostra o documento inteiro em rolagem contínua."""

    paginaAtualMudou = Signal(int)
    zoomMudou = Signal(float)
    selecaoMudou = Signal(bool)
    pedirDestaque = Signal(int, object)  # página, lista de retângulos sem rotação
    pedirNota = Signal(int, object)  # página, ponto sem rotação
    pedirCaixaTexto = Signal(int, object)  # página, retângulo sem rotação (sem tamanho, num clique)
    pedirTarja = Signal(int, object)  # página, lista de retângulos sem rotação
    pedirEditarNota = Signal(int, int)  # página, xref
    pedirExcluirAnotacao = Signal(int, int)  # página, xref
    pedirCopiar = Signal(str)
    pedirLerArea = Signal(int, object)  # página, retângulo sem rotação
    pedirLerFormula = Signal(int, object)  # página, retângulo sem rotação (a IA lê a fórmula)
    pedirLerPagina = Signal(int)
    pedirMarcador = Signal(int, object, str)  # página, ponto sem rotação, nome sugerido ("" = a janela sugere)
    pedirExcluirSumario = Signal()
    linkExterno = Signal(object)  # link para fora do documento (não é aberto: a janela mostra o endereço)
    historicoMudou = Signal(bool)  # há (ou não) ponto anterior para o "Voltar"
    pedirLerEmVozAlta = Signal(int, float, object)  # página, altura (sem giro), retângulos da seleção ou None
    pedirCampo = Signal(int, int, object)  # página, xref do campo, valor novo (texto ou marcado)

    MARGEM = 16
    ESPACO = 12

    def __init__(self, documento: Documento, parent=None) -> None:
        super().__init__(parent)
        self.documento = documento
        self.zoom = 1.0
        self.ajustar_a_largura = True
        self.ferramenta = Ferramenta.SELECIONAR
        self._paginas: list[PaginaWidget] = []
        self._geo: list[Geometria] = []
        self._cache = CacheImagens()
        self._cache_palavras: dict[int, list] = {}
        self._cache_anotacoes: dict[int, list] = {}
        self._cache_links: dict[int, list] = {}
        self._cache_imagens: dict[int, list] = {}
        self.ler_formulas = False  # a IA de fórmulas está disponível (a janela liga quando o modelo existe)
        self._cache_campos: dict[int, list] = {}
        self._editor: EditorCampo | None = None
        self.mostrar_campos = True  # fundo azul nos campos de formulário
        self._historico: list[tuple[int, pymupdf.Point]] = []
        self._versao_caches = -1
        self._pagina_atual = 0
        self._largura_aplicada = 0.0
        self._busca: dict[int, list[tuple[int, pymupdf.Rect]]] = {}
        self._busca_atual: int | None = None
        # destaques extras, por camada (diferenças da comparação, trecho lido em voz alta)
        self._realces: dict[str, dict[int, list[tuple[pymupdf.Rect, QColor, bool]]]] = {}
        self._sel_pagina: int | None = None
        self._sel_palavras: list = []
        self._sel_area: pymupdf.Rect | None = None
        self.noturno = False
        self.nome_marcacao = tr("Destacar")  # a janela troca por "Sublinhar" ou "Tachar"

        self._container = Fundo()
        self._pintar_fundo()
        self.viewport().setAutoFillBackground(True)
        # Barra vertical sempre visível: a largura útil não muda quando o documento
        # cresce, e o "Ajustar à largura" não fica pulando.
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self._layout = QVBoxLayout(self._container)
        self._layout.setContentsMargins(self.MARGEM, self.MARGEM, self.MARGEM, self.MARGEM)
        self._layout.setSpacing(self.ESPACO)
        self._layout.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.setWidget(self._container)
        self.setWidgetResizable(False)  # o tamanho do fundo é controlado em _ajustar_fundo()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.verticalScrollBar().valueChanged.connect(self._ao_rolar)
        self._timer_ajuste = QTimer(self, singleShot=True, interval=60)
        self._timer_ajuste.timeout.connect(self._reajustar_largura)
        self._timer_rolagem = QTimer(self, interval=30)
        self._timer_rolagem.timeout.connect(self._rolar_automatico)
        self._passo_rolagem = 0

    # ------------------------------------------------------------ montagem
    def recarregar(self, pagina: int | None = None, manter_posicao: bool = True) -> None:
        """Chame depois de qualquer mudança no documento."""
        self.terminar_edicao()
        fracao = self._fracao_na_pagina() if (manter_posicao and pagina is None) else 0.0
        pagina = self._pagina_atual if pagina is None else pagina
        pagina = max(0, min(pagina, self.documento.num_paginas - 1))
        self._verificar_caches()
        self._geo = []
        if self.documento.aberto:
            for i in range(self.documento.num_paginas):
                p = self.documento.pagina(i)
                self._geo.append(Geometria(p.rect.width, p.rect.height, p.rotation_matrix, p.derotation_matrix))
        if len(self._paginas) != len(self._geo):
            self._recriar_widgets()
        self.limpar_selecao()
        self._aplicar_tamanhos()
        self.ir_para_pagina(pagina, fracao)
        for w in self._paginas:
            w.update()
        self.zoomMudou.emit(self.zoom_efetivo())
        if self.ajustar_a_largura:
            self._timer_ajuste.start()  # confere de novo quando a janela terminar de se ajeitar

    def _recriar_widgets(self) -> None:
        self.setUpdatesEnabled(False)
        for w in self._paginas:
            self._layout.removeWidget(w)
            w.hide()  # some já; a remoção de verdade acontece logo depois
            w.deleteLater()
        self._paginas = []
        for i in range(len(self._geo)):
            w = PaginaWidget(self, i)
            self._layout.addWidget(w, 0, Qt.AlignmentFlag.AlignHCenter)
            # Com a janela já visível, o Qt deixa a página nova escondida até show();
            # escondida, ela não conta no tamanho do fundo e a rolagem fica errada.
            w.show()
            self._paginas.append(w)
        self.setUpdatesEnabled(True)

    def _aplicar_tamanhos(self) -> None:
        self._largura_aplicada = self._largura_disponivel()
        for i, (w, g) in enumerate(zip(self._paginas, self._geo)):
            escala = self._escala_pagina(i)
            w.setFixedSize(QSize(max(1, round(g.largura * escala)), max(1, round(g.altura * escala))))
        self._ajustar_fundo()
        if self._editor is not None:
            self._editor.posicionar(self)

    def _ajustar_fundo(self) -> None:
        """Fundo cinza: largo como a tela (para centralizar) e alto como todas as páginas."""
        self._layout.invalidate()
        dica = self._layout.sizeHint()
        self._container.resize(
            max(self.viewport().width(), dica.width()), max(self.viewport().height(), dica.height())
        )
        self._layout.activate()

    def _verificar_caches(self) -> None:
        if self._versao_caches != self.documento.versao_paginas:
            self._versao_caches = self.documento.versao_paginas
            self._cache.limpar()
            self._cache_palavras.clear()
            self._cache_anotacoes.clear()
            self._cache_links.clear()
            self._cache_imagens.clear()
            self._cache_campos.clear()
            if self._historico:  # as páginas mudaram: os pontos guardados podem não valer mais
                self._historico.clear()
                self.historicoMudou.emit(False)

    # --------------------------------------------------------- coordenadas
    def _largura_disponivel(self) -> float:
        return max(100.0, self.viewport().width() - 2 * self.MARGEM - 2)

    def _escala_pagina(self, indice: int) -> float:
        """Pixels por ponto do PDF para esta página.

        Em "Ajustar à largura" cada página ocupa a largura da tela (páginas deitadas
        não forçam as outras a ficarem pequenas). Nos outros casos vale o zoom escolhido.
        """
        if self.ajustar_a_largura and indice < len(self._geo):
            # Usa a largura do último ajuste (não a atual), para a imagem e o tamanho
            # da página combinarem até o próximo ajuste.
            largura = self._largura_aplicada or self._largura_disponivel()
            escala = largura / self._geo[indice].largura
            return max(ZOOM_MIN * ESCALA_TELA, min(ZOOM_MAX * ESCALA_TELA, escala))
        return self.zoom * ESCALA_TELA

    def zoom_efetivo(self) -> float:
        """Zoom da página atual, em fração (1.0 = 100%)."""
        if not self._geo:
            return self.zoom
        return self._escala_pagina(min(self._pagina_atual, len(self._geo) - 1)) / ESCALA_TELA

    def para_tela(self, indice: int, retangulo: pymupdf.Rect) -> QRectF:
        r = pymupdf.Rect(retangulo) * self._geo[indice].para_tela
        e = self._escala_pagina(indice)
        return QRectF(r.x0 * e, r.y0 * e, r.width * e, r.height * e)

    def para_pdf(self, indice: int, ponto: QPointF) -> pymupdf.Point:
        e = self._escala_pagina(indice)
        return pymupdf.Point(ponto.x() / e, ponto.y() / e) * self._geo[indice].para_pdf

    # ------------------------------------------------------------- dados
    def imagem(self, indice: int, dpr: float) -> QImage | None:
        if not self.documento.aberto or indice >= self.documento.num_paginas:
            return None
        self._verificar_caches()
        escala_tela = self._escala_pagina(indice)
        escala = escala_tela * dpr
        chave = (indice, round(escala, 4), self.noturno)
        imagem = self._cache.pegar(chave)
        if imagem is None:
            imagem = desenhar_pagina(self.documento.pagina(indice), escala, self.noturno)
            imagem.setDevicePixelRatio(imagem.width() / max(1.0, self._geo[indice].largura * escala_tela))
            self._cache.guardar(chave, imagem)
        return imagem

    def palavras(self, indice: int) -> list:
        self._verificar_caches()
        if indice not in self._cache_palavras:
            self._cache_palavras[indice] = self.documento.palavras(indice)
        return self._cache_palavras[indice]

    def anotacoes(self, indice: int) -> list[dict]:
        self._verificar_caches()
        if indice not in self._cache_anotacoes:
            self._cache_anotacoes[indice] = self.documento.anotacoes(indice)
        return self._cache_anotacoes[indice]

    def links(self, indice: int) -> list:
        self._verificar_caches()
        if indice not in self._cache_links:
            self._cache_links[indice] = self.documento.links(indice)
        return self._cache_links[indice]

    def imagem_de_formula_em(self, indice: int, ponto: QPointF):
        """O retângulo (sem giro) da imagem sob o ponto, se ela tiver tamanho de fórmula; senão None."""
        if not self.documento.aberto or indice >= self.documento.num_paginas:
            return None
        self._verificar_caches()
        if indice not in self._cache_imagens:
            try:
                infos = self.documento.pagina(indice).get_image_info()
            except Exception:  # noqa: BLE001 - página estranha: sem imagens
                infos = []
            self._cache_imagens[indice] = [pymupdf.Rect(i["bbox"]) for i in infos]
        p = self.para_pdf(indice, ponto)
        from leitor.ocr import formulas

        achadas = [r for r in self._cache_imagens[indice]
                   if r.contains(p) and formulas.tamanho_de_formula(r.width, r.height)]
        return min(achadas, key=lambda r: r.width * r.height) if achadas else None

    def campos(self, indice: int) -> list:
        """Campos de formulário da página (com cache)."""
        if not self.documento.aberto or indice >= self.documento.num_paginas:
            return []
        self._verificar_caches()
        if indice not in self._cache_campos:
            self._cache_campos[indice] = self.documento.campos(indice)
        return self._cache_campos[indice]

    def campo_em(self, indice: int, ponto: QPointF):
        """Campo de formulário sob o ponto da tela (o menor, se um estiver dentro do outro).
        Os campos só respondem ao clique com a ferramenta de seleção."""
        if self.ferramenta != Ferramenta.SELECIONAR or not self.documento.aberto or indice >= len(self._geo):
            return None
        p = self.para_pdf(indice, ponto)
        achados = [c for c in self.campos(indice) if c.rect.contains(p)]
        if not achados:
            return None
        return min(achados, key=lambda c: abs(c.rect.width * c.rect.height))

    def link_em(self, indice: int, ponto: QPointF):
        """Link sob o ponto da tela (os links ficam na página como ela aparece, já girada)."""
        if not self.documento.aberto or indice >= len(self._geo):
            return None
        e = self._escala_pagina(indice)
        return mod_links.link_em(self.links(indice), ponto.x() / e, ponto.y() / e)

    def anotacao_em(self, indice: int, ponto: QPointF) -> dict | None:
        """Anotação sob o ponto da tela (as notas têm prioridade sobre os destaques)."""
        if not self.documento.aberto:
            return None
        p = self.para_pdf(indice, ponto)
        achadas = [a for a in self.anotacoes(indice) if a["rect"].contains(p)]
        achadas.sort(key=lambda a: a["tipo"] != "Text")
        return achadas[0] if achadas else None

    # --------------------------------------------------------- navegação
    @property
    def pagina_atual(self) -> int:
        return self._pagina_atual

    def _indice_no_y(self, y: float) -> int:
        topos = [w.y() for w in self._paginas]
        return max(0, bisect.bisect_right(topos, y) - 1)

    def _ao_rolar(self, _valor=None) -> None:
        if not self._paginas:
            return
        referencia = self.verticalScrollBar().value() + self.viewport().height() / 3
        indice = self._indice_no_y(referencia)
        if indice != self._pagina_atual:
            self._pagina_atual = indice
            self.paginaAtualMudou.emit(indice)

    def _fracao_na_pagina(self) -> float:
        if not self._paginas or self._pagina_atual >= len(self._paginas):
            return 0.0
        w = self._paginas[self._pagina_atual]
        return (self.verticalScrollBar().value() - w.y() + self.ESPACO) / max(1, w.height())

    def ir_para_pagina(self, indice: int, fracao: float = 0.0) -> None:
        if not self._paginas:
            return
        indice = max(0, min(indice, len(self._paginas) - 1))
        self._layout.activate()
        w = self._paginas[indice]
        self.verticalScrollBar().setValue(round(w.y() - self.ESPACO + fracao * w.height()))
        if indice != self._pagina_atual:
            self._pagina_atual = indice
            self.paginaAtualMudou.emit(indice)

    def posicao_no_topo(self) -> tuple[int, pymupdf.Point]:
        """Página e ponto (sem giro) que aparecem no alto da tela agora (para marcadores)."""
        if not self._paginas:
            return 0, pymupdf.Point(0, 0)
        self._layout.activate()
        topo = self.verticalScrollBar().value() + self.ESPACO
        indice = self._indice_no_y(topo)
        w = self._paginas[indice]
        y = min(max(0.0, topo - w.y()), w.height())
        x = min(max(0.0, self.horizontalScrollBar().value() - w.x()), w.width())
        return indice, self.para_pdf(indice, QPointF(x, y))

    def ir_para_ponto(self, indice: int, ponto=None) -> None:
        """Rola até o ponto (sem giro) da página, deixando-o no alto da tela."""
        if not self._paginas:
            return
        indice = max(0, min(indice, len(self._paginas) - 1))
        if ponto is None:
            self.ir_para_pagina(indice)
            return
        self._layout.activate()
        w = self._paginas[indice]
        p = pymupdf.Point(ponto)
        r = self.para_tela(indice, pymupdf.Rect(p, p))
        self.verticalScrollBar().setValue(round(w.y() + r.top() - self.ESPACO))
        barra = self.horizontalScrollBar()
        x = w.x() + r.left()
        if not (barra.value() <= x < barra.value() + self.viewport().width() * 0.8):
            barra.setValue(round(x - 20))
        if indice != self._pagina_atual:
            self._pagina_atual = indice
            self.paginaAtualMudou.emit(indice)

    # ------------------------------------------------- links e "Voltar"
    @property
    def pode_voltar(self) -> bool:
        return bool(self._historico)

    def lembrar_posicao(self) -> None:
        """Guarda onde o leitor está, para o "Voltar" (antes de seguir um link ou marcador)."""
        if not self._paginas:
            return
        self._historico.append(self.posicao_no_topo())
        del self._historico[:-MAX_HISTORICO]
        self.historicoMudou.emit(True)

    def ir_para_destino(self, indice: int, ponto=None) -> None:
        """Como ir_para_ponto, mas guardando o ponto de partida para o "Voltar"."""
        self.lembrar_posicao()
        self.ir_para_ponto(indice, ponto)

    def voltar(self) -> None:
        if not self._historico:
            return
        indice, ponto = self._historico.pop()
        self.ir_para_ponto(indice, ponto)
        self.historicoMudou.emit(bool(self._historico))

    def seguir_link(self, link) -> None:
        if link.interno:
            self.ir_para_destino(link.pagina, link.ponto)
        else:
            self.linkExterno.emit(link)

    # ------------------------------------------ marcador criado na página
    def destino_da_selecao(self) -> tuple[int, pymupdf.Point] | None:
        """Página e ponto (sem giro) um pouco acima do começo do texto selecionado."""
        if self._sel_pagina is None or not self._sel_palavras:
            return None
        indice = self._sel_pagina
        g = self._geo[indice]
        na_tela = [pymupdf.Rect(r) * g.para_tela for r in self.retangulos_selecao(indice)]
        if not na_tela:
            return None
        topo = min(r.y0 for r in na_tela)
        esquerda = min(r.x0 for r in na_tela)
        ponto = pymupdf.Point(max(0.0, esquerda - 20), max(0.0, topo - MARGEM_DESTINO)) * g.para_pdf
        return indice, ponto

    def marcador_da_selecao(self) -> None:
        destino = self.destino_da_selecao()
        if destino is None:
            return
        texto = " ".join(self.texto_selecionado().split())
        if len(texto) > 150:
            texto = texto[:150].rstrip() + "…"
        self.pedirMarcador.emit(destino[0], destino[1], texto)

    def marcador_no_ponto(self, indice: int, posicao: QPointF) -> None:
        """Marcador no ponto clicado: aponta um pouco acima da linha que está ali."""
        if indice >= len(self._geo):
            return
        g = self._geo[indice]
        y = posicao.y() / self._escala_pagina(indice)  # na página como aparece
        topo = y
        for palavra in self.palavras(indice):
            caixa = pymupdf.Rect(palavra[:4]) * g.para_tela
            if caixa.y0 - 2 <= y <= caixa.y1 + 2:
                topo = min(topo, caixa.y0)
        ponto = pymupdf.Point(0, max(0.0, topo - MARGEM_DESTINO)) * g.para_pdf
        self.pedirMarcador.emit(indice, ponto, "")

    def garantir_visivel(self, indice: int, retangulo: pymupdf.Rect) -> None:
        """Rola só se o trecho não estiver inteiro na tela (para acompanhar a leitura em voz alta)."""
        if not 0 <= indice < len(self._paginas):
            return
        self._layout.activate()
        w = self._paginas[indice]
        r = self.para_tela(indice, retangulo)
        rolagem = self.verticalScrollBar().value()
        topo, base = w.y() + r.top() - rolagem, w.y() + r.bottom() - rolagem
        if topo < 0 or base > self.viewport().height():
            self.mostrar_retangulo(indice, retangulo)

    def pagina_selecionada(self) -> int | None:
        """A página do texto escolhido (None se não há seleção)."""
        return self._sel_pagina if self.tem_selecao() else None

    def mostrar_retangulo(self, indice: int, retangulo: pymupdf.Rect) -> None:
        """Rola até o trecho, deixando-o no terço de cima da tela."""
        self._layout.activate()
        w = self._paginas[indice]
        r = self.para_tela(indice, retangulo)
        self.verticalScrollBar().setValue(round(w.y() + r.top() - self.viewport().height() / 3))
        centro_x = w.x() + r.center().x()
        barra = self.horizontalScrollBar()
        if not (barra.value() < centro_x < barra.value() + self.viewport().width()):
            barra.setValue(round(centro_x - self.viewport().width() / 2))

    # ------------------------------------------------- formulários
    def widget_pagina(self, indice: int) -> QWidget:
        return self._paginas[indice]

    def escala(self, indice: int) -> float:
        return self._escala_pagina(indice)

    @property
    def editando_campo(self) -> bool:
        return self._editor is not None

    def definir_mostrar_campos(self, ligado: bool) -> None:
        self.mostrar_campos = bool(ligado)
        for w in self._paginas:
            w.update()

    def abrir_campo(self, indice: int, campo) -> None:
        """O que acontece ao clicar no campo: escrever, marcar ou escolher."""
        self.terminar_edicao()
        if campo.tipo == formulario.ASSINATURA:
            self.mostrar_aviso(tr("Campo de assinatura digital: o Loose PDF ainda não assina documentos."), 4000)
        elif campo.tipo == formulario.BOTAO:
            self.mostrar_aviso(tr("Botão do formulário: por segurança, o Loose PDF não executa botões."), 4000)
        elif campo.bloqueado:
            self.mostrar_aviso(tr("O campo “{rotulo}” é bloqueado pelo próprio PDF.").format(rotulo=campo.rotulo), 3500)
        elif campo.tipo == formulario.TEXTO:
            self.editar_campo(indice, campo)
        elif campo.tipo == formulario.MARCAR:
            self.pedirCampo.emit(indice, campo.xref, not campo.valor)
        elif campo.tipo == formulario.OPCAO:
            if not campo.valor:
                self.pedirCampo.emit(indice, campo.xref, True)
        else:
            self._menu_de_opcoes(indice, campo)

    def _menu_de_opcoes(self, indice: int, campo) -> None:
        menu = QMenu(self)
        for gravado, mostrado in campo.opcoes:
            acao = menu.addAction(mostrado or tr("(vazio)"))
            acao.setCheckable(True)
            acao.setChecked(gravado == campo.valor)
            acao.setData(gravado)
        if campo.digitavel:
            if campo.opcoes:
                menu.addSeparator()
            menu.addAction(tr("Digitar outro valor...")).setData(None)
        if campo.valor:
            menu.addSeparator()
            menu.addAction(tr("Deixar em branco")).setData("")
        if menu.isEmpty():
            self.mostrar_aviso(tr("O campo “{rotulo}” não tem opções para escolher.").format(rotulo=campo.rotulo), 3000)
            return
        tela = self.para_tela(indice, campo.rect)
        escolhida = executar_menu(menu, self._paginas[indice].mapToGlobal(tela.bottomLeft().toPoint()))
        if escolhida is None:
            return
        valor = escolhida.data()
        if valor is None:
            self.editar_campo(indice, campo)
        elif valor != campo.valor:
            self.pedirCampo.emit(indice, campo.xref, valor)

    def editar_campo(self, indice: int, campo) -> None:
        """Abre a caixa de digitação em cima do campo."""
        self.terminar_edicao()
        if not 0 <= indice < len(self._paginas):
            return
        self.garantir_visivel(indice, campo.rect)
        self._editor = EditorCampo(self, indice, campo)

    def terminar_edicao_se_sem_foco(self) -> None:
        if self._editor is not None and not self._editor.tem_foco():
            self.terminar_edicao()

    def terminar_edicao(self, salvar: bool = True, direcao: int = 0) -> None:
        """Fecha a caixa de digitação; com salvar, o texto vai para o campo.
        direcao 1 ou -1: depois abre o próximo (ou o anterior) campo de texto."""
        editor, self._editor = self._editor, None
        if editor is None:
            return
        texto = editor.texto()
        indice, campo = editor.indice, editor.campo
        tinha_foco = editor.tem_foco()
        editor.fechar()
        if tinha_foco and 0 <= indice < len(self._paginas):
            self._paginas[indice].setFocus()  # os atalhos do teclado voltam a valer
        if salvar and texto != campo.valor:
            self.pedirCampo.emit(indice, campo.xref, texto)
        if direcao:
            QTimer.singleShot(0, lambda: self.ir_para_campo(indice, campo.xref, direcao))

    def ir_para_campo(self, indice: int, xref: int, direcao: int) -> None:
        """Abre o campo de texto seguinte (direcao 1) ou anterior (-1), na ordem do documento."""
        ordem = [(i, c) for i in range(len(self._paginas)) for c in self.campos(i)
                 if c.preenchivel and c.tipo == formulario.TEXTO]
        if not ordem:
            return
        posicao = next((n for n, (i, c) in enumerate(ordem) if i == indice and c.xref == xref), None)
        if posicao is None:
            posicao = -1 if direcao > 0 else 0
        i, campo = ordem[(posicao + direcao) % len(ordem)]
        self.editar_campo(i, campo)

    def primeiro_campo_vazio(self) -> bool:
        """Vai para o primeiro campo ainda vazio (a partir da página atual) e abre, se for de texto."""
        ordem = [(i, c) for i in range(len(self._paginas)) for c in self.campos(i)
                 if c.preenchivel and c.tipo != formulario.OPCAO]
        vazios = [(i, c) for i, c in ordem if c.valor in ("", False)]
        if not vazios:
            return False
        depois = [(i, c) for i, c in vazios if i >= self._pagina_atual]
        i, campo = (depois or vazios)[0]
        if campo.tipo == formulario.TEXTO:
            self.editar_campo(i, campo)
        else:
            self.mostrar_retangulo(i, campo.rect)
            self.mostrar_aviso(tr("Próximo campo vazio: {rotulo}").format(rotulo=campo.rotulo), 3000)
        return True

    # ------------------------------------------------- modo noturno e avisos
    def _pintar_fundo(self) -> None:
        cor = COR_FUNDO_NOTURNO if self.noturno else COR_FUNDO
        self._container.cor = cor
        paleta = self.viewport().palette()
        paleta.setColor(self.viewport().backgroundRole(), cor)
        self.viewport().setPalette(paleta)

    def definir_noturno(self, ligado: bool) -> None:
        """Páginas com fundo escuro e letra clara (só na tela: imprimir e salvar não mudam)."""
        if self.noturno == bool(ligado):
            return
        self.noturno = bool(ligado)
        self._cache.limpar()
        self._pintar_fundo()
        self._container.update()
        for w in self._paginas:
            w.update()

    def mostrar_aviso(self, texto: str, ms: int = 2500) -> None:
        """Aviso rápido no alto da área das páginas (some sozinho)."""
        if not hasattr(self, "_aviso"):
            self._aviso = QLabel(self.viewport())
            self._aviso.setStyleSheet(
                "QLabel { background: rgba(32, 33, 36, 220); color: white; padding: 8px 14px; border-radius: 6px; }"
            )
            self._timer_aviso = QTimer(self, singleShot=True, timeout=self._aviso.hide)
        self._aviso.setText(texto)
        self._aviso.adjustSize()
        self._aviso.move(max(0, (self.viewport().width() - self._aviso.width()) // 2), 16)
        self._aviso.show()
        self._aviso.raise_()
        self._timer_aviso.start(ms)

    def esconder_aviso(self) -> None:
        if hasattr(self, "_aviso"):
            self._timer_aviso.stop()
            self._aviso.hide()

    # ----------------------------------------------------------------- zoom
    def definir_zoom(self, zoom: float, ajustar_a_largura: bool = False) -> None:
        pagina, fracao = self._pagina_atual, self._fracao_na_pagina()
        self.ajustar_a_largura = ajustar_a_largura
        if not ajustar_a_largura:
            self.zoom = max(ZOOM_MIN, min(ZOOM_MAX, zoom))
        self._aplicar_tamanhos()
        self.ir_para_pagina(pagina, fracao)
        for w in self._paginas:
            w.update()
        self.zoomMudou.emit(self.zoom_efetivo())

    def aumentar_zoom(self) -> None:
        self.definir_zoom(self.zoom_efetivo() * 1.2)

    def diminuir_zoom(self) -> None:
        self.definir_zoom(self.zoom_efetivo() / 1.2)

    def _reajustar_largura(self) -> None:
        if not (self.ajustar_a_largura and self._paginas):
            return
        if abs(self._largura_disponivel() - self._largura_aplicada) >= 1:
            self.definir_zoom(self.zoom, ajustar_a_largura=True)

    def resizeEvent(self, evento) -> None:
        super().resizeEvent(evento)
        self._ajustar_fundo()
        if self.ajustar_a_largura:
            self._timer_ajuste.start()

    def wheelEvent(self, evento) -> None:
        if evento.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if evento.angleDelta().y() > 0:
                self.aumentar_zoom()
            elif evento.angleDelta().y() < 0:
                self.diminuir_zoom()
            evento.accept()
            return
        super().wheelEvent(evento)

    def keyPressEvent(self, evento) -> None:
        tecla = evento.key()
        if tecla == Qt.Key.Key_Home and not evento.modifiers():
            self.ir_para_pagina(0)
        elif tecla == Qt.Key.Key_End and not evento.modifiers():
            self.ir_para_pagina(len(self._paginas) - 1)
        elif tecla == Qt.Key.Key_Escape:
            self.limpar_selecao()
        else:
            super().keyPressEvent(evento)

    # ----------------------------------------------- rolagem ao arrastar
    def rolar_se_perto_da_borda(self, ponto: QPoint) -> None:
        altura = self.viewport().height()
        if ponto.y() < 20:
            self._passo_rolagem = -max(4, (20 - ponto.y()))
        elif ponto.y() > altura - 20:
            self._passo_rolagem = max(4, ponto.y() - (altura - 20))
        else:
            self._passo_rolagem = 0
        if self._passo_rolagem and not self._timer_rolagem.isActive():
            self._timer_rolagem.start()
        elif not self._passo_rolagem:
            self._timer_rolagem.stop()

    def _rolar_automatico(self) -> None:
        if not QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
            self._timer_rolagem.stop()
            return
        barra = self.verticalScrollBar()
        barra.setValue(barra.value() + int(self._passo_rolagem))

    # ------------------------------------------------------------ seleção
    def definir_ferramenta(self, ferramenta: Ferramenta) -> None:
        self.terminar_edicao()
        self.ferramenta = ferramenta
        self.limpar_selecao()

    def atualizar_selecao(self, indice: int, inicio: QPointF, fim: QPointF) -> None:
        a, b = self.para_pdf(indice, inicio), self.para_pdf(indice, fim)
        palavras = self.palavras(indice)
        anterior = self._sel_pagina
        self._sel_pagina = indice
        if palavras:
            self._sel_palavras = selecao.palavras_entre(palavras, a, b)
            self._sel_area = None
        else:
            # Página sem texto (escaneada): seleciona a área do arrasto.
            self._sel_palavras = []
            self._sel_area = pymupdf.Rect(a, b).normalize()
        if anterior is not None and anterior != indice and anterior < len(self._paginas):
            self._paginas[anterior].update()
        self._paginas[indice].update()
        self.selecaoMudou.emit(bool(self._sel_palavras))

    def atualizar_area(self, indice: int, inicio: QPointF, fim: QPointF) -> None:
        """Retângulo livre (ferramenta Ler área), sem procurar palavras."""
        a, b = self.para_pdf(indice, inicio), self.para_pdf(indice, fim)
        anterior = self._sel_pagina
        self._sel_pagina = indice
        self._sel_palavras = []
        self._sel_area = pymupdf.Rect(a, b).normalize()
        if anterior is not None and anterior != indice and anterior < len(self._paginas):
            self._paginas[anterior].update()
        self._paginas[indice].update()

    def area_selecionada(self, indice: int) -> pymupdf.Rect | None:
        """Área retangular escolhida na página (sem rotação), se houver uma de tamanho útil."""
        if indice != self._sel_pagina or self._sel_area is None:
            return None
        area = pymupdf.Rect(self._sel_area)
        return area if area.width > 4 and area.height > 4 else None

    def limpar_selecao(self) -> None:
        pagina = self._sel_pagina
        self._sel_pagina = None
        self._sel_palavras = []
        self._sel_area = None
        if pagina is not None and pagina < len(self._paginas):
            self._paginas[pagina].update()
        self.selecaoMudou.emit(False)

    def tem_selecao(self, indice: int | None = None) -> bool:
        if indice is not None and indice != self._sel_pagina:
            return False
        return bool(self._sel_palavras)

    def retangulos_selecao(self, indice: int) -> list[pymupdf.Rect]:
        if indice != self._sel_pagina:
            return []
        if self._sel_palavras:
            return selecao.retangulos_por_linha(self._sel_palavras)
        if self._sel_area is not None and self._sel_area.width > 2 and self._sel_area.height > 2:
            return [self._sel_area]
        return []

    def texto_selecionado(self) -> str:
        return selecao.texto(self._sel_palavras)

    def copiar_selecao(self) -> None:
        texto = self.texto_selecionado()
        if texto:
            self.pedirCopiar.emit(texto)

    def destacar_selecao(self) -> None:
        if self._sel_pagina is None:
            return
        indice = self._sel_pagina
        retangulos = self.retangulos_selecao(indice)
        self.limpar_selecao()
        if retangulos:
            self.pedirDestaque.emit(indice, retangulos)

    def tarjar_selecao(self) -> None:
        if self._sel_pagina is None:
            return
        indice = self._sel_pagina
        retangulos = self.retangulos_selecao(indice)
        self.limpar_selecao()
        if retangulos:
            self.pedirTarja.emit(indice, retangulos)

    # --------------------------------------------------------------- busca
    def definir_busca(self, resultados: list[tuple[int, object]], atual: int | None) -> None:
        """Destaques da busca. Cada resultado tem um retângulo ou uma lista deles (um por linha)."""
        self._busca = {}
        for n, (indice, retangulos) in enumerate(resultados):
            if not isinstance(retangulos, list):
                retangulos = [retangulos]
            for retangulo in retangulos:
                self._busca.setdefault(indice, []).append((n, pymupdf.Rect(retangulo)))
        self._busca_atual = atual
        for w in self._paginas:
            w.update()

    def realces_busca(self, indice: int) -> list[tuple[pymupdf.Rect, bool]]:
        return [(r, n == self._busca_atual) for n, r in self._busca.get(indice, [])]

    def definir_realces(self, camada: str, realces: list[tuple[int, object, QColor, bool]]) -> None:
        """Destaques extras sobre as páginas, numa camada com nome (ex.: "comparacao", "leitura").
        Cada um: (página, retângulo sem giro, cor, com contorno?). Lista vazia apaga a camada."""
        por_pagina: dict[int, list[tuple[pymupdf.Rect, QColor, bool]]] = {}
        for indice, retangulo, cor, contorno in realces:
            por_pagina.setdefault(indice, []).append((pymupdf.Rect(retangulo), cor, contorno))
        paginas = set(por_pagina) | set(self._realces.get(camada, {}))
        if por_pagina:
            self._realces[camada] = por_pagina
        else:
            self._realces.pop(camada, None)
        for indice in paginas:
            if 0 <= indice < len(self._paginas):
                self._paginas[indice].update()

    def realces(self, indice: int) -> list[tuple[pymupdf.Rect, QColor, bool]]:
        return [r for camada in self._realces.values() for r in camada.get(indice, [])]
