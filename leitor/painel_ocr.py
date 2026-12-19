"""Parte visível do OCR: leitura em segundo plano, painel de texto e diálogos.

- TrabalhoOCR: lê páginas numa linha de execução separada (a janela não trava);
- TrabalhoIA: converte páginas difíceis com a IA (Granite-Docling), também em segundo plano;
- PainelOCR: painel lateral com o texto reconhecido (OCR comum ou IA) e a interpretação;
- DialogoPesquisavel: escolhe as páginas para "Tornar pesquisável";
- DialogoConverterIA: escolhe as páginas para converter com a IA.

Este arquivo não importa numpy nem onnxruntime: o programa abre mesmo que
esses componentes ainda não estejam instalados (eles só são carregados
quando o OCR é usado).
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import pymupdf
from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from leitor.documento import Documento
from leitor.intervalos import IntervaloInvalido, ler_intervalos
from leitor.ocr.cache import CacheOCR, chave_pagina
from leitor.ocr.ia import CacheIA, ErroIA, ResultadoIA, chave_ia
from leitor.ocr.interpretacao import interpretar
from leitor.ocr.resultado import ResultadoPagina
from leitor.idioma import tr  # noqa: E402
from leitor import idioma

log = logging.getLogger(__name__)

MENSAGEM_SEM_COMPONENTES = (
    tr("O OCR precisa de componentes que ainda não estão instalados.\n\nFeche o programa e rode o instalar.bat de novo: ele instala só o que falta.")
)


class TrabalhoOCR(QThread):
    """Lê uma lista de páginas (ou uma área) em segundo plano."""

    paginaPronta = Signal(int, object)  # índice da página, ResultadoPagina
    progresso = Signal(int, int, str)  # feitas, total, texto
    falhou = Signal(str)

    def __init__(self, dados: bytes, paginas: list[int], area=None, parent=None, usar_placa: bool = False):
        """`dados`: PDF só com as páginas a ler; `paginas`: índice de cada uma no documento aberto."""
        super().__init__(parent)
        self._dados = dados
        self.paginas = list(paginas)
        self.usar_placa = usar_placa
        self.dispositivo = ""
        self.aviso_dispositivo = ""
        self.area = pymupdf.Rect(area) if area is not None else None
        self._cancelado = False
        self.lidas = 0
        self.erro: Optional[str] = None  # falha que impediu tudo (ex.: OCR não carregou)
        self.erros_paginas: list[tuple[int, str]] = []  # páginas que falharam (as outras seguem)

    def cancelar(self) -> None:
        self._cancelado = True

    def foi_cancelado(self) -> bool:
        return self._cancelado

    def _falhar(self, texto: str) -> None:
        self.erro = texto
        self.falhou.emit(texto)

    def run(self) -> None:  # noqa: C901 - fluxo linear com vários pontos de falha
        total = len(self.paginas)
        try:
            from leitor.ocr import servico
            from leitor.ocr.modelos import ErroModelo
            from leitor.ocr.motor import Cancelado
        except ImportError:
            self._falhar(MENSAGEM_SEM_COMPONENTES)
            return
        self.progresso.emit(0, total, "Preparando o OCR...")
        try:
            motor = servico.motor(self.usar_placa)
        except ImportError:
            self._falhar(MENSAGEM_SEM_COMPONENTES)
            return
        except ErroModelo as erro:
            self._falhar(str(erro))
            return
        except Exception as erro:  # noqa: BLE001
            log.exception("Falha ao carregar o OCR")
            self._falhar(tr("Não foi possível carregar o OCR:\n{erro}").format(erro=erro))
            return
        try:
            doc = pymupdf.open(stream=self._dados, filetype="pdf")
        except Exception as erro:  # noqa: BLE001
            self._falhar(tr("Não foi possível preparar o documento para o OCR:\n{erro}").format(erro=erro))
            return
        self._dados = b""  # libera a memória da cópia
        cache = CacheOCR()
        area = tuple(self.area) if self.area is not None else None
        try:
            for n, indice in enumerate(self.paginas):
                if self._cancelado:
                    break
                if total == 1:
                    texto = tr("Lendo a página {v}...").format(v=indice + 1)
                else:
                    texto = tr("Lendo a página {v} ({v2} de {total})...").format(v=indice + 1, v2=n + 1, total=total)
                self.progresso.emit(n, total, texto)
                try:
                    pagina = doc[n]  # a cópia tem só as páginas pedidas, na mesma ordem
                    chave = chave_pagina(pagina, area)
                    resultado = cache.ler(chave)
                    if resultado is None:
                        resultado = motor.ler_pagina(pagina, area=self.area, cancelado=self.foi_cancelado)
                        cache.gravar(chave, resultado)
                    else:
                        resultado.da_memoria = True
                except Cancelado:
                    raise
                except Exception as erro:  # noqa: BLE001 - uma página ruim não para as outras
                    log.exception("Falha no OCR da página %d", indice + 1)
                    self.erros_paginas.append((indice, str(erro)))
                    continue
                resultado.indice = indice
                self.lidas += 1
                self.paginaPronta.emit(indice, resultado)
            self.progresso.emit(total, total, "")
        except Cancelado:
            pass
        except Exception as erro:  # noqa: BLE001
            log.exception("Falha no OCR")
            self._falhar(tr("Falha ao ler o texto:\n{erro}").format(erro=erro))
        finally:
            self.dispositivo = getattr(motor, "dispositivo", "")
            self.aviso_dispositivo = getattr(motor, "aviso_dispositivo", "")
            doc.close()
            try:
                cache.podar()
            except Exception:  # noqa: BLE001
                log.exception("Falha ao organizar a memória do OCR")


class TrabalhoIA(QThread):
    """Converte páginas com a IA (Granite-Docling) em segundo plano. Mesmos sinais do TrabalhoOCR."""

    paginaPronta = Signal(int, object)  # índice da página, ResultadoIA
    progresso = Signal(int, int, str)  # feitas, total, texto
    falhou = Signal(str)

    def __init__(self, dados: bytes, paginas: list[int], parent=None):
        """`dados`: PDF só com as páginas a converter; `paginas`: índice de cada uma no documento aberto."""
        super().__init__(parent)
        self._dados = dados
        self.paginas = list(paginas)
        self.area = None
        self.dispositivo = ""
        self.aviso_dispositivo = ""
        self._cancelado = False
        self.lidas = 0
        self.erro: Optional[str] = None
        self.erros_paginas: list[tuple[int, str]] = []

    def cancelar(self) -> None:
        self._cancelado = True

    def foi_cancelado(self) -> bool:
        return self._cancelado

    def _falhar(self, texto: str) -> None:
        self.erro = texto
        self.falhou.emit(texto)

    def run(self) -> None:  # noqa: C901 - fluxo linear com vários pontos de falha
        total = len(self.paginas)
        try:
            from leitor.ocr import servico
            from leitor.ocr.docling import ConversaoCancelada
        except ImportError:
            self._falhar(MENSAGEM_SEM_COMPONENTES)
            return
        self.progresso.emit(0, total, "Carregando a IA (leva alguns segundos)...")
        try:
            motor = servico.motor_ia()
        except ImportError:
            self._falhar(MENSAGEM_SEM_COMPONENTES)
            return
        except ErroIA as erro:
            self._falhar(str(erro))
            return
        except Exception as erro:  # noqa: BLE001
            log.exception("Falha ao carregar o modelo de IA")
            self._falhar(tr("Não foi possível carregar a IA:\n{erro}").format(erro=erro))
            return
        try:
            doc = pymupdf.open(stream=self._dados, filetype="pdf")
        except Exception as erro:  # noqa: BLE001
            self._falhar(tr("Não foi possível preparar o documento para a IA:\n{erro}").format(erro=erro))
            return
        self._dados = b""
        cache = CacheIA()
        try:
            for n, indice in enumerate(self.paginas):
                if self._cancelado:
                    break
                posicao = "" if total == 1 else tr(" ({i} de {total})").format(i=n + 1, total=total)
                rotulo = tr("IA, página {v}{posicao}").format(v=indice + 1, posicao=posicao)
                self.progresso.emit(n, total, f"{rotulo}...")
                try:
                    pagina = doc[n]  # a cópia tem só as páginas pedidas, na mesma ordem
                    chave = chave_ia(pagina)
                    resultado = cache.ler(chave)
                    if resultado is None:
                        def avisar(texto: str, _palavras: int, n=n, rotulo=rotulo) -> None:
                            self.progresso.emit(n, total, f"{rotulo}: {texto}")

                        resultado = motor.converter(pagina, progresso=avisar, cancelado=self.foi_cancelado)
                        cache.gravar(chave, resultado)
                except ConversaoCancelada:
                    raise
                except Exception as erro:  # noqa: BLE001 - uma página ruim não para as outras
                    log.exception("Falha na conversão com IA da página %d", indice + 1)
                    self.erros_paginas.append((indice, str(erro)))
                    continue
                resultado.indice = indice
                self.lidas += 1
                self.paginaPronta.emit(indice, resultado)
            self.progresso.emit(total, total, "")
        except ConversaoCancelada:
            pass
        except Exception as erro:  # noqa: BLE001
            log.exception("Falha na conversão com IA")
            self._falhar(tr("Falha ao converter com a IA:\n{erro}").format(erro=erro))
        finally:
            self.dispositivo = getattr(motor, "dispositivo", "")
            doc.close()
            try:
                CacheOCR().podar()  # a memória da IA fica dentro da do OCR: o limite vale para as duas
            except Exception:  # noqa: BLE001
                log.exception("Falha ao organizar a memória do OCR")


def _duracao(segundos: float) -> str:
    if segundos < 60:
        return idioma.decimal(f"{segundos:.1f}") + " s"
    minutos, resto = divmod(int(round(segundos)), 60)
    return tr("{minutos} min {resto:02d} s").format(minutos=minutos, resto=resto)


class PainelOCR(QDockWidget):
    """Painel lateral: texto reconhecido da página atual (ou da área lida)."""

    pedirCancelar = Signal()
    pedirCopiar = Signal(str)

    def __init__(self, documento: Documento, parent=None):
        super().__init__(tr("Texto reconhecido (OCR)"), parent)
        self.setObjectName("painelOCR")
        self.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)
        self.documento = documento
        self._paginas: dict[int, ResultadoPagina] = {}  # xref da página -> resultado da página inteira
        self._areas: dict[int, ResultadoPagina] = {}  # xref da página -> última área lida nela
        self._ia: dict[int, ResultadoIA] = {}  # xref da página -> página convertida pela IA
        self._exibido: Optional[ResultadoPagina | ResultadoIA] = None
        self._titulo_exibido = ""
        self._indice_exibido: Optional[int] = None

        conteudo = QWidget()
        coluna = QVBoxLayout(conteudo)
        coluna.setContentsMargins(6, 6, 6, 6)
        self.titulo = QLabel()
        self.titulo.setWordWrap(True)
        self.titulo.setStyleSheet("font-weight: 600;")
        self.avisos = QLabel()
        self.avisos.setWordWrap(True)
        self.avisos.setStyleSheet("color: #8a4b00;")
        self.avisos.hide()

        self.linha_origem = QWidget()
        origem = QHBoxLayout(self.linha_origem)
        origem.setContentsMargins(0, 0, 0, 0)
        self.origem = QComboBox()
        self.origem.addItems([tr("Conversão com IA"), tr("OCR comum")])
        self.origem.setToolTip(tr("Esta página foi lida das duas formas: escolha qual mostrar (e salvar)."))
        origem.addWidget(QLabel(tr("Mostrar:")))
        origem.addWidget(self.origem)
        origem.addStretch()
        self.linha_origem.hide()

        controles = QHBoxLayout()
        self.modo = QComboBox()
        self.modo.addItems([tr("Estrutura"), tr("Texto simples")])
        self.modo.setToolTip(
            tr("Estrutura: títulos, listas, tabelas e campos (Markdown).\nTexto simples: só o texto, na ordem de leitura.")
        )
        self.duvidas = QCheckBox(tr("Marcar dúvidas"))
        self.duvidas.setChecked(True)
        self.duvidas.setToolTip(tr("Põe (?) depois das palavras que o OCR leu com pouca certeza."))
        self.botao_copiar = QPushButton(tr("Copiar"))
        self.botao_salvar = QPushButton(tr("Salvar..."))
        self.botao_salvar.setToolTip(tr("Salva o texto de todas as páginas já lidas (Markdown ou texto)."))
        controles.addWidget(self.modo)
        controles.addWidget(self.duvidas)
        controles.addStretch()
        controles.addWidget(self.botao_copiar)
        controles.addWidget(self.botao_salvar)

        self.texto = QTextBrowser()
        self.texto.setOpenLinks(False)
        self.vazio = QLabel(
            tr("Nenhum texto lido nesta página ainda.\n\nUse o menu OCR:\n• Ler texto desta página (Ctrl+Shift+O)\n• Ler área: arraste um retângulo sobre a página\n• Converter com IA: para páginas difíceis (tabelas, formulários)\n• Tornar pesquisável: põe o texto no PDF para buscar e copiar")
        )
        self.vazio.setWordWrap(True)
        self.vazio.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.vazio.setStyleSheet("color: #555; padding: 8px;")

        linha_progresso = QHBoxLayout()
        self.barra = QProgressBar()
        self.barra.setTextVisible(False)
        self.barra.setMaximumHeight(10)
        self.estado = QLabel()
        self.botao_cancelar = QPushButton(tr("Cancelar"))
        linha_progresso.addWidget(self.estado, 1)
        linha_progresso.addWidget(self.botao_cancelar)
        self.area_progresso = QWidget()
        coluna_progresso = QVBoxLayout(self.area_progresso)
        coluna_progresso.setContentsMargins(0, 0, 0, 0)
        coluna_progresso.addLayout(linha_progresso)
        coluna_progresso.addWidget(self.barra)
        self.area_progresso.hide()

        coluna.addWidget(self.area_progresso)
        coluna.addWidget(self.titulo)
        coluna.addWidget(self.avisos)
        coluna.addWidget(self.linha_origem)
        coluna.addLayout(controles)
        coluna.addWidget(self.texto, 1)
        coluna.addWidget(self.vazio, 1)
        self.setWidget(conteudo)
        self.setMinimumWidth(300)

        self.modo.currentIndexChanged.connect(lambda _: self._redesenhar())
        self.origem.currentIndexChanged.connect(lambda _: self._trocar_origem())
        self.duvidas.toggled.connect(lambda _: self._redesenhar())
        self.botao_copiar.clicked.connect(self._copiar)
        self.botao_salvar.clicked.connect(self._salvar)
        self.botao_cancelar.clicked.connect(self.pedirCancelar.emit)
        self._mostrar_vazio("")

    # ------------------------------------------------------------ dados
    def limpar(self) -> None:
        self._paginas.clear()
        self._areas.clear()
        self._ia.clear()
        self._mostrar_vazio("")

    def trocar(self, documento: Documento, paginas: dict, areas: dict, ia: Optional[dict] = None) -> None:
        """Passa a mostrar outro documento (outra aba). `paginas`, `areas` e `ia` são a memória
        dessa aba: o painel grava nelas mesmas (não em cópias)."""
        self.documento = documento
        self._paginas = paginas
        self._areas = areas
        self._ia = ia if ia is not None else {}
        self._mostrar_vazio("")

    def _xref(self, indice: int) -> Optional[int]:
        try:
            return self.documento.xref_pagina(indice)
        except Exception:  # noqa: BLE001 - documento fechado ou índice fora
            return None

    def guardar(self, xref: int, resultado: ResultadoPagina | ResultadoIA) -> None:
        """Guarda pelo número interno da página (segue a página se ela mudar de lugar)."""
        if isinstance(resultado, ResultadoIA):
            self._ia[xref] = resultado
        elif resultado.area:
            self._areas[xref] = resultado
        else:
            self._paginas[xref] = resultado

    def remapear(self, antes: list[int], depois: list[int]) -> None:
        """Depois de salvar, o PDF pode renumerar os objetos: atualiza as chaves pela posição."""
        troca = dict(zip(antes, depois))
        for memoria in (self._paginas, self._areas, self._ia):  # muda no lugar: a memória é a da aba
            novas = {troca[x]: r for x, r in memoria.items() if x in troca}
            memoria.clear()
            memoria.update(novas)

    def resultado_da_pagina(self, indice: int) -> Optional[ResultadoPagina]:
        xref = self._xref(indice)
        return self._paginas.get(xref) if xref is not None else None

    def resultado_ia(self, indice: int) -> Optional[ResultadoIA]:
        xref = self._xref(indice)
        return self._ia.get(xref) if xref is not None else None

    def _preferir_ia(self) -> bool:
        return self.origem.currentIndex() == 0

    def resultado_escolhido(self, indice: int) -> Optional[ResultadoPagina | ResultadoIA]:
        """O que mostrar (e salvar) da página inteira: a conversão com IA ou o OCR comum, conforme a escolha."""
        ocr, ia = self.resultado_da_pagina(indice), self.resultado_ia(indice)
        if ia is not None and (ocr is None or self._preferir_ia()):
            return ia
        return ocr

    def paginas_lidas(self) -> list[int]:
        """Índices (na ordem atual) das páginas inteiras já lidas (pelo OCR comum ou pela IA)."""
        if not self.documento.aberto:
            return []
        lidas = []
        for i in range(self.documento.num_paginas):
            xref = self._xref(i)
            if xref in self._paginas or xref in self._ia:
                lidas.append(i)
        return lidas

    # --------------------------------------------------------- exibição
    def mostrar(self, indice: int, preferir_area: bool = False, preferir_ia: bool = False) -> None:
        """Mostra o que já foi lido na página: a conversão com IA, a página inteira ou a última área."""
        xref = self._xref(indice)
        pagina = self._paginas.get(xref) if xref is not None else None
        area = self._areas.get(xref) if xref is not None else None
        convertida = self._ia.get(xref) if xref is not None else None
        self._indice_exibido = indice
        if preferir_ia and convertida is not None and not self._preferir_ia():
            self.origem.blockSignals(True)
            self.origem.setCurrentIndex(0)  # acabou de converter: mostra a conversão
            self.origem.blockSignals(False)
        self.linha_origem.setVisible(convertida is not None and pagina is not None)
        if preferir_area and area:
            escolhido = area
        else:
            escolhido = self.resultado_escolhido(indice) or area
        if escolhido is None:
            self._mostrar_vazio(tr("Página {v}").format(v=indice + 1))
            return
        if isinstance(escolhido, ResultadoPagina) and escolhido.area:
            rotulo = tr("Área da página {v}").format(v=indice + 1)
        else:
            rotulo = tr("Página {v}").format(v=indice + 1)
        self._exibir(escolhido, rotulo)

    def _trocar_origem(self) -> None:
        if self._indice_exibido is not None and self.documento.aberto:
            self.mostrar(self._indice_exibido)

    def _mostrar_vazio(self, rotulo: str) -> None:
        self._exibido = None
        self.titulo.setText(rotulo)
        self.titulo.setVisible(bool(rotulo))
        self.avisos.hide()
        self.linha_origem.hide()
        self.texto.hide()
        self.vazio.show()
        for w in (self.modo, self.duvidas, self.botao_copiar):
            w.setEnabled(False)
        self.botao_salvar.setEnabled(bool(self._paginas))

    def _exibir(self, resultado: ResultadoPagina | ResultadoIA, rotulo: str) -> None:
        self._exibido = resultado
        self._titulo_exibido = rotulo
        self._redesenhar()

    def _redesenhar_ia(self, r: ResultadoIA) -> None:
        info = tr("{titulo_exibido} — convertida pela IA").format(titulo_exibido=self._titulo_exibido)
        if r.da_memoria:
            info += tr(" · da memória")
        elif r.segundos:
            info += tr(" · em {duracao}").format(duracao=_duracao(r.segundos))
            if r.dispositivo:
                info += tr(" na placa de vídeo") if r.dispositivo == tr("placa de vídeo") else tr(" no {dispositivo}").format(dispositivo=tr(r.dispositivo))
        self.titulo.setText(info)
        self.titulo.show()
        if r.avisos:
            self.avisos.setText("\n".join(r.avisos))
            self.avisos.show()
        else:
            self.avisos.hide()
        if self.modo.currentIndex() == 0:
            self.texto.setMarkdown(r.markdown())
        else:
            self.texto.setPlainText(r.texto())
        self.vazio.hide()
        self.texto.show()
        for w in (self.modo, self.botao_copiar, self.botao_salvar):
            w.setEnabled(True)
        self.duvidas.setEnabled(False)  # a IA não informa a certeza de cada palavra

    def _redesenhar(self) -> None:
        r = self._exibido
        if r is None:
            return
        if isinstance(r, ResultadoIA):
            self._redesenhar_ia(r)
            return
        interpretacao = interpretar(r, marcar_duvidas=self.duvidas.isChecked())
        info = f"{self._titulo_exibido} — {interpretacao.tipo_pagina}"
        if r.linhas:
            linhas = tr("1 linha") if len(r.linhas) == 1 else tr("{v} linhas").format(v=len(r.linhas))
            info += tr(" · {linhas} · certeza média {v:.0f}%").format(linhas=linhas, v=r.confianca * 100)
        if r.da_memoria:
            info += tr(" · da memória")
        elif r.segundos:
            if r.dispositivo == tr("placa de vídeo"):
                onde = tr(" na placa de vídeo")
            elif r.dispositivo:
                onde = tr(" no {dispositivo}").format(dispositivo=tr(r.dispositivo))
            else:
                onde = ""
            segundos = idioma.decimal(f"{r.segundos:.1f}")
            info += tr(" · lido em {segundos} s{onde}").format(segundos=segundos, onde=onde)
        self.titulo.setText(info)
        self.titulo.show()
        if interpretacao.avisos:
            self.avisos.setText("\n".join(interpretacao.avisos))
            self.avisos.show()
        else:
            self.avisos.hide()
        if self.modo.currentIndex() == 0:
            self.texto.setMarkdown(interpretacao.markdown())
        else:
            self.texto.setPlainText(interpretacao.texto_simples())
        self.vazio.hide()
        self.texto.show()
        for w in (self.modo, self.duvidas, self.botao_copiar, self.botao_salvar):
            w.setEnabled(True)

    def texto_exibido(self) -> str:
        """O que está no painel, como texto (Markdown no modo Estrutura)."""
        if self._exibido is None:
            return ""
        if isinstance(self._exibido, ResultadoIA):
            return self._exibido.markdown() if self.modo.currentIndex() == 0 else self._exibido.texto()
        interpretacao = interpretar(self._exibido, marcar_duvidas=self.duvidas.isChecked())
        return interpretacao.markdown() if self.modo.currentIndex() == 0 else interpretacao.texto_simples()

    def _copiar(self) -> None:
        texto = self.texto_exibido()
        if texto:
            self.pedirCopiar.emit(texto)

    def texto_documento(self, markdown: bool) -> str:
        """Texto de todas as páginas inteiras já lidas, na ordem atual do documento."""
        partes = []
        if markdown:
            partes.append(f"# {Path(self.documento.nome).stem}\n")
        for indice in self.paginas_lidas():
            r = self.resultado_escolhido(indice)
            if isinstance(r, ResultadoIA):
                if markdown:
                    partes.append(r.markdown(titulo=tr("Página {v}").format(v=indice + 1)))
                else:
                    partes.append(tr("--- Página {v} ---").format(v=indice + 1) + f"\n{r.texto()}")
                continue
            interpretacao = interpretar(r, marcar_duvidas=self.duvidas.isChecked())
            if markdown:
                partes.append(interpretacao.markdown(titulo=tr("Página {v}").format(v=indice + 1)))
            else:
                partes.append(tr("--- Página {v} ---").format(v=indice + 1) + f"\n{interpretacao.texto_simples()}")
        return "\n".join(partes)

    def _salvar(self) -> None:
        lidas = self.paginas_lidas()
        if not lidas and self._exibido is None:
            return
        base = Path(self.documento.nome).stem
        pasta = self.documento.caminho.parent if self.documento.caminho else Path.home()
        caminho, filtro = QFileDialog.getSaveFileName(
            self,
            tr("Salvar texto reconhecido"),
            str(pasta / tr("{base} - texto.md").format(base=base)),
            tr("Markdown (*.md);;Texto simples (*.txt)"),
        )
        if not caminho:
            return
        destino = Path(caminho)
        markdown = destino.suffix.lower() != ".txt" and "*.txt" not in filtro
        if lidas:
            conteudo = self.texto_documento(markdown)
        elif isinstance(self._exibido, ResultadoIA):
            conteudo = self._exibido.markdown(self._titulo_exibido) if markdown else self._exibido.texto()
        else:
            interpretacao = interpretar(self._exibido, marcar_duvidas=self.duvidas.isChecked())
            conteudo = interpretacao.markdown(self._titulo_exibido) if markdown else interpretacao.texto_simples()
        try:
            destino.write_text(conteudo, encoding="utf-8")
        except OSError as erro:
            QMessageBox.warning(self, tr("Salvar texto"), tr("Não consegui gravar {name}:\n{erro}").format(name=destino.name, erro=erro))
            return
        partes = tr("{v} página(s)").format(v=len(lidas)) if lidas else tr("a área lida")
        QMessageBox.information(self, tr("Salvar texto"), tr("Texto de {partes} salvo em:\n{destino}").format(partes=partes, destino=destino))

    # --------------------------------------------------------- progresso
    def iniciar_progresso(self, texto: str) -> None:
        self.estado.setText(texto)
        self.barra.setRange(0, 0)  # animação "ocupado" até a primeira página
        self.botao_cancelar.setEnabled(True)
        self.area_progresso.show()

    def atualizar_progresso(self, feitas: int, total: int, texto: str) -> None:
        if texto:
            self.estado.setText(texto)
        if total > 1:
            self.barra.setRange(0, total)
            self.barra.setValue(feitas)

    def terminar_progresso(self) -> None:
        self.area_progresso.hide()


class DialogoPesquisavel(QDialog):
    """Escolhe as páginas que vão ganhar a camada de texto invisível."""

    def __init__(self, parent: QWidget, documento: Documento, atual: int, escolhidas: list[int]):
        super().__init__(parent)
        self.documento = documento
        self.total = documento.num_paginas
        self.paginas: list[int] = []
        self.setWindowTitle(tr("Tornar pesquisável (OCR)"))
        self.setMinimumWidth(460)

        explicacao = QLabel(
            tr("O texto lido pelo OCR é posto de forma invisível sobre a imagem de cada página. A aparência não muda, mas o texto passa a poder ser buscado, selecionado e copiado (aqui e em outros leitores). Depois, salve o arquivo.")
        )
        explicacao.setWordWrap(True)
        self.op_todas = QRadioButton(tr("Todas as páginas ({total})").format(total=self.total))
        self.op_atual = QRadioButton(tr("Só a página atual ({v})").format(v=atual + 1))
        self.op_escolhidas = QRadioButton(tr("Páginas escolhidas nas miniaturas ({v})").format(v=len(escolhidas)))
        self.op_escolhidas.setEnabled(len(escolhidas) > 1)
        self.op_intervalo = QRadioButton(tr("Intervalo:"))
        self.campo_intervalo = QLineEdit(placeholderText="ex.: 1-3, 5, 8-")
        self.grupo = QButtonGroup(self)
        for botao in (self.op_todas, self.op_atual, self.op_escolhidas, self.op_intervalo):
            self.grupo.addButton(botao)
        self.op_todas.setChecked(True)
        self.pular = QCheckBox(tr("Pular páginas que já têm texto (recomendado)"))
        self.pular.setChecked(True)
        self.campo_intervalo.textEdited.connect(lambda _: self.op_intervalo.setChecked(True))
        self._atual = atual
        self._escolhidas = list(escolhidas)

        grade = QGridLayout()
        grade.addWidget(self.op_todas, 0, 0, 1, 2)
        grade.addWidget(self.op_atual, 1, 0, 1, 2)
        grade.addWidget(self.op_escolhidas, 2, 0, 1, 2)
        grade.addWidget(self.op_intervalo, 3, 0)
        grade.addWidget(self.campo_intervalo, 3, 1)
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        botoes.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Ler e tornar pesquisável"))
        botoes.accepted.connect(self._aceitar)
        botoes.rejected.connect(self.reject)
        coluna = QVBoxLayout(self)
        coluna.addWidget(explicacao)
        coluna.addSpacing(6)
        coluna.addLayout(grade)
        coluna.addWidget(self.pular)
        coluna.addWidget(botoes)

    def _aceitar(self) -> None:
        if self.op_todas.isChecked():
            paginas = list(range(self.total))
        elif self.op_atual.isChecked():
            paginas = [self._atual]
        elif self.op_escolhidas.isChecked():
            paginas = sorted(self._escolhidas)
        else:
            try:
                grupos = ler_intervalos(self.campo_intervalo.text(), self.total)
            except IntervaloInvalido as erro:
                QMessageBox.warning(self, self.windowTitle(), str(erro))
                return
            paginas = sorted({i for g in grupos for i in g})
        if self.pular.isChecked():
            paginas = [i for i in paginas if not self.documento.tem_texto(i)]
            if not paginas:
                QMessageBox.information(
                    self, self.windowTitle(), tr("Todas as páginas escolhidas já têm texto. Nada a fazer.")
                )
                return
        self.paginas = paginas
        self.accept()


class DialogoConverterIA(QDialog):
    """Escolhe as páginas que a IA vai converter (é lenta: o padrão é só a página atual)."""

    AVISO_MUITAS = 10  # a partir de quantas páginas pede confirmação

    def __init__(self, parent: QWidget, documento: Documento, atual: int, escolhidas: list[int]):
        super().__init__(parent)
        self.documento = documento
        self.total = documento.num_paginas
        self.paginas: list[int] = []
        self.setWindowTitle(tr("Converter com IA (páginas difíceis)"))
        self.setMinimumWidth(480)

        explicacao = QLabel(
            tr("A IA olha a imagem da página e escreve o conteúdo organizado: títulos, parágrafos, listas e tabelas. Ela é bem mais lenta que o OCR comum (pode levar alguns minutos por página): use nas páginas em que o OCR comum se perde, como tabelas complicadas, formulários e páginas com várias colunas.")
        )
        explicacao.setWordWrap(True)
        detalhes = QLabel(
            tr("• Tudo roda neste computador, sem internet.\n• O resultado aparece no painel de texto reconhecido, para copiar ou salvar. O PDF não muda.\n• A IA aprendeu principalmente com documentos em inglês: confira acentos e números.")
        )
        detalhes.setWordWrap(True)
        detalhes.setStyleSheet("color: #444;")
        self.op_atual = QRadioButton(tr("Só a página atual ({v})").format(v=atual + 1))
        self.op_escolhidas = QRadioButton(tr("Páginas escolhidas nas miniaturas ({v})").format(v=len(escolhidas)))
        self.op_escolhidas.setEnabled(len(escolhidas) > 1)
        self.op_intervalo = QRadioButton(tr("Intervalo:"))
        self.campo_intervalo = QLineEdit(placeholderText="ex.: 1-3, 5")
        self.op_todas = QRadioButton(tr("Todas as páginas ({total})").format(total=self.total))
        self.grupo = QButtonGroup(self)
        for botao in (self.op_atual, self.op_escolhidas, self.op_intervalo, self.op_todas):
            self.grupo.addButton(botao)
        self.op_atual.setChecked(True)
        self.campo_intervalo.textEdited.connect(lambda _: self.op_intervalo.setChecked(True))
        self._atual = atual
        self._escolhidas = list(escolhidas)

        grade = QGridLayout()
        grade.addWidget(self.op_atual, 0, 0, 1, 2)
        grade.addWidget(self.op_escolhidas, 1, 0, 1, 2)
        grade.addWidget(self.op_intervalo, 2, 0)
        grade.addWidget(self.campo_intervalo, 2, 1)
        grade.addWidget(self.op_todas, 3, 0, 1, 2)
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        botoes.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Converter"))
        botoes.accepted.connect(self._aceitar)
        botoes.rejected.connect(self.reject)
        coluna = QVBoxLayout(self)
        coluna.addWidget(explicacao)
        coluna.addWidget(detalhes)
        coluna.addSpacing(6)
        coluna.addLayout(grade)
        coluna.addWidget(botoes)

    def _aceitar(self) -> None:
        if self.op_atual.isChecked():
            paginas = [self._atual]
        elif self.op_escolhidas.isChecked():
            paginas = sorted(self._escolhidas)
        elif self.op_todas.isChecked():
            paginas = list(range(self.total))
        else:
            try:
                grupos = ler_intervalos(self.campo_intervalo.text(), self.total)
            except IntervaloInvalido as erro:
                QMessageBox.warning(self, self.windowTitle(), str(erro))
                return
            paginas = sorted({i for g in grupos for i in g})
        if len(paginas) >= self.AVISO_MUITAS:
            resposta = QMessageBox.question(
                self, self.windowTitle(),
                tr("São {v} páginas. A IA pode levar alguns minutos em cada uma.\n\nDá para continuar usando o programa enquanto isso, e cancelar quando quiser (as páginas já convertidas ficam guardadas). Continuar?").format(v=len(paginas)),
            )
            if resposta != QMessageBox.StandardButton.Yes:
                return
        self.paginas = paginas
        self.accept()
