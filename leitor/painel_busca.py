"""Painel "Busca inteligente": busca exata, por variações e sinônimos, e por significado.

- TrabalhoBusca: prepara a busca numa linha de execução separada (lê o texto
  das páginas e calcula os vetores de significado), sem travar a janela;
- PainelBusca: campo de busca, resultados em três grupos e navegação.

A busca exata e por sinônimos fica pronta em segundos; a por significado
chega logo depois (na primeira vez, o cálculo leva mais; depois vem da memória).
"""
from __future__ import annotations

import html
import logging
from typing import Optional

import pymupdf
from PySide6.QtCore import QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from leitor.busca import buscador
from leitor.busca.buscador import EXATA, NOMES_GRUPOS, PARECIDA, SIGNIFICADO, Resultado
from leitor.busca.indice import Cancelado, IndiceDocumento
from leitor.documento import Documento
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

AJUDA = tr("\n<p><b>Como funciona</b></p>\n<p>Digite uma palavra ou uma frase e tecle Enter. A busca mostra três grupos:</p>\n<ul>\n<li><b>Exatas</b>: o que você digitou, sem diferenciar maiúsculas e acentos\n(\"condominio\" acha \"Condomínio\").</li>\n<li><b>Variações e sinônimos</b>: outras formas da palavra (\"contrato\" acha\n\"contratos\" e \"contratação\"), sinônimos (\"aluguel\" acha \"locação\") e, para\nvárias palavras, trechos em que todas aparecem perto, mesmo fora de ordem.</li>\n<li><b>Por significado</b>: trechos sobre o mesmo assunto, mesmo com outras\npalavras (\"penalidade por atraso\" acha \"sanção pecuniária\").</li>\n</ul>\n<p>Clique num resultado para ir até ele. Tudo roda neste computador, sem internet.</p>\n")


class TrabalhoBusca(QThread):
    """Prepara a busca de um documento: texto das páginas e, depois, os vetores de significado."""

    progresso = Signal(int, int, str)  # feitos, total, texto
    textoPronto = Signal(object)  # IndiceDocumento (sem vetores)
    vetoresProntos = Signal(object, object)  # matriz de vetores, lista de trechos
    aviso = Signal(str)  # a busca por significado não está disponível (motivo)

    def __init__(self, dados: bytes, versao: int, parent=None):
        super().__init__(parent)
        self._dados = dados
        self.versao = versao
        self._cancelado = False
        self.erro: Optional[str] = None

    def cancelar(self) -> None:
        self._cancelado = True

    def foi_cancelado(self) -> bool:
        return self._cancelado

    def run(self) -> None:
        from leitor.busca import indice as mod_indice
        from leitor.busca import servico

        try:
            doc = pymupdf.open(stream=self._dados, filetype="pdf")
        except Exception as erro:  # noqa: BLE001
            self.erro = tr("Não foi possível preparar o documento para a busca:\n{erro}").format(erro=erro)
            return
        self._dados = b""
        try:
            self.progresso.emit(0, doc.page_count, tr("Lendo o texto das páginas..."))
            servico.sinonimos()  # carrega agora (cerca de 1 s), fora da janela
            indice = mod_indice.construir(
                doc,
                progresso=lambda feitas, total: self.progresso.emit(
                    feitas, total, tr("Lendo o texto das páginas ({feitas} de {total})...").format(feitas=feitas, total=total)
                ),
                cancelado=self.foi_cancelado,
            )
        except Cancelado:
            return
        except Exception as erro:  # noqa: BLE001
            log.exception("Falha ao preparar a busca")
            self.erro = tr("Não foi possível ler o texto do documento:\n{erro}").format(erro=erro)
            return
        finally:
            doc.close()
        self.textoPronto.emit(indice)
        if self._cancelado or indice.total_trechos == 0:
            return

        motivo = servico.motivo_sem_significado()
        if motivo:
            self.aviso.emit(tr("A busca por significado não está disponível: {motivo}.").format(motivo=motivo))
            return
        try:
            self.progresso.emit(0, 0, tr("Carregando o modelo de significado..."))
            modelo = servico.modelo()
            vetores, trechos = mod_indice.calcular_vetores(
                indice,
                modelo,
                progresso=lambda feitos, total: self.progresso.emit(
                    feitos, total, tr("Preparando a busca por significado ({feitos} de {total} trechos)...").format(feitos=feitos, total=total)
                ),
                cancelado=self.foi_cancelado,
            )
        except Cancelado:
            return
        except Exception as erro:  # noqa: BLE001 - a busca por palavras continua funcionando
            log.exception("Falha ao preparar a busca por significado")
            self.aviso.emit(tr("A busca por significado falhou: {erro}").format(erro=erro))
            return
        self.vetoresProntos.emit(vetores, trechos)


class PainelBusca(QDockWidget):
    """Painel lateral da busca inteligente."""

    # destaques [(página, [retângulos])], índice do atual, página e retângulo para rolar até ele
    mostrarResultado = Signal(object, int, int, object)
    limparDestaques = Signal()

    def __init__(self, documento: Documento, parent=None):
        super().__init__(tr("Busca inteligente"), parent)
        self.setObjectName("painelBusca")
        self.documento = documento
        self._indice: Optional[IndiceDocumento] = None
        self._versao_indice = -1
        self._trabalho: Optional[TrabalhoBusca] = None
        self._antigos: list[TrabalhoBusca] = []  # cancelados, esperando terminar
        self._calculando_significado = False
        self._aviso_significado = ""
        self._consulta = ""
        self._resultados: list[Resultado] = []
        self._tambem = ""
        self._atual: Optional[int] = None
        self._ir_ao_primeiro = True
        self._atualizar = QTimer(self, singleShot=True, interval=700)
        self._atualizar.timeout.connect(self._atualizar_depois_de_mudanca)

        conteudo = QWidget()
        coluna = QVBoxLayout(conteudo)
        coluna.setContentsMargins(6, 6, 6, 6)

        linha = QHBoxLayout()
        self.campo = QLineEdit()
        self.campo.setPlaceholderText(tr("Palavras ou frase (Enter)"))
        self.campo.setClearButtonEnabled(True)
        self.botao_buscar = QPushButton(tr("Buscar"))
        linha.addWidget(self.campo, 1)
        linha.addWidget(self.botao_buscar)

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

        self.avisos = QLabel()
        self.avisos.setWordWrap(True)
        self.avisos.setStyleSheet("color: #8a4b00;")
        self.avisos.hide()

        self.lista = QTextBrowser()
        self.lista.setOpenLinks(False)
        self.lista.setOpenExternalLinks(False)

        navegacao = QHBoxLayout()
        self.botao_anterior = QPushButton(tr("◀ Anterior"))
        self.botao_proximo = QPushButton(tr("Próximo ▶"))
        self.posicao = QLabel()
        navegacao.addWidget(self.botao_anterior)
        navegacao.addWidget(self.botao_proximo)
        navegacao.addStretch()
        navegacao.addWidget(self.posicao)

        coluna.addLayout(linha)
        coluna.addWidget(self.area_progresso)
        coluna.addWidget(self.avisos)
        coluna.addWidget(self.lista, 1)
        coluna.addLayout(navegacao)
        self.setWidget(conteudo)
        self.setMinimumWidth(300)

        self.campo.returnPressed.connect(self._enter)
        self.botao_buscar.clicked.connect(self.buscar)
        self.botao_cancelar.clicked.connect(self.cancelar)
        self.botao_anterior.clicked.connect(lambda: self.passo(-1))
        self.botao_proximo.clicked.connect(lambda: self.passo(+1))
        self.lista.anchorClicked.connect(self._clicou)
        self._mostrar_ajuda()

    # ------------------------------------------------------------- estado
    def focar(self, texto: str = "") -> None:
        self.show()
        self.raise_()
        if texto:
            self.campo.setText(texto)
        self.campo.setFocus()
        self.campo.selectAll()

    def trocar_documento(self, documento: Documento) -> None:
        """Passa a buscar em outro documento (outra aba). Se havia uma busca, ela é refeita nele."""
        if documento is self.documento:
            return
        self.documento = documento
        self.documento_mudou()

    def documento_mudou(self) -> None:
        """O documento mudou (abriu, fechou, páginas, OCR): a preparação da busca precisa ser refeita."""
        self._parar_trabalho()
        self._indice = None
        self._versao_indice = -1
        self._aviso_significado = ""
        self._calculando_significado = False
        if not self.documento.aberto:
            self._consulta = ""
            self._resultados = []
            self._atual = None
            self.area_progresso.hide()
            self.avisos.hide()
            self._mostrar_ajuda()
            return
        if self._consulta and self.isVisible():
            self._resultados = []
            self._atual = None
            self.limparDestaques.emit()
            self._mostrar_mensagem(tr("O documento mudou. Atualizando a busca..."))
            self._atualizar.start()
        elif self._consulta:
            self._resultados = []
            self._atual = None
            self._mostrar_ajuda()

    def _atualizar_depois_de_mudanca(self) -> None:
        if self._consulta and self.isVisible() and self.documento.aberto:
            self.buscar(self._consulta, automatica=True)

    def _parar_trabalho(self) -> None:
        if self._trabalho is not None:
            self._trabalho.cancelar()
            for sinal in (self._trabalho.progresso, self._trabalho.textoPronto,
                          self._trabalho.vetoresProntos, self._trabalho.aviso, self._trabalho.finished):
                try:
                    sinal.disconnect()
                except (RuntimeError, TypeError):
                    pass
            antigo = self._trabalho
            self._antigos.append(antigo)
            antigo.finished.connect(lambda t=antigo: self._descartar(t))
            self._trabalho = None
        self.area_progresso.hide()

    def _descartar(self, trabalho: TrabalhoBusca) -> None:
        if trabalho in self._antigos:
            self._antigos.remove(trabalho)
        trabalho.deleteLater()

    def cancelar(self) -> None:
        self._parar_trabalho()
        self._calculando_significado = False
        if self._indice is None:
            self._mostrar_mensagem(tr("Busca cancelada."))
        else:
            self._renderizar()

    def encerrar(self) -> None:
        """Chamado ao fechar a janela: espera as linhas de execução terminarem."""
        self._parar_trabalho()
        for trabalho in list(self._antigos):
            trabalho.wait(5000)

    # ------------------------------------------------------------- busca
    def _enter(self) -> None:
        consulta = self.campo.text().strip()
        if consulta and consulta == self._consulta and self._resultados and self._indice is not None:
            self.passo(+1)  # Enter de novo: próximo resultado
        else:
            self.buscar()

    def buscar(self, consulta: Optional[str] = None, automatica: bool = False) -> None:
        """Busca. `automatica`: refeita depois de uma mudança no documento (não mexe na página exibida)."""
        if consulta is None:
            consulta = self.campo.text()
        consulta = " ".join(consulta.split())
        if not consulta:
            return
        if consulta != self.campo.text().strip():
            self.campo.setText(consulta)
        self._consulta = consulta
        self._ir_ao_primeiro = not automatica
        self._resultados = []
        self._atual = None
        if not self.documento.aberto:
            self._mostrar_mensagem(tr("Abra um documento para buscar."))
            return
        if self._indice is not None and self._versao_indice == self.documento.versao_paginas:
            self._executar()
            return
        if self._trabalho is not None and self._trabalho.versao == self.documento.versao_paginas:
            return  # já está preparando: a busca roda quando o texto ficar pronto
        self._preparar()

    def _preparar(self) -> None:
        self._parar_trabalho()
        self._indice = None
        try:
            dados = self.documento.copia_para_busca()
        except Exception as erro:  # noqa: BLE001
            self._mostrar_mensagem(tr("Não foi possível preparar a busca: {v}").format(v=html.escape(str(erro))))
            return
        trabalho = TrabalhoBusca(dados, self.documento.versao_paginas, self)
        trabalho.progresso.connect(self._progresso)
        trabalho.textoPronto.connect(self._texto_pronto)
        trabalho.vetoresProntos.connect(self._vetores_prontos)
        trabalho.aviso.connect(self._aviso)
        trabalho.finished.connect(self._terminou)
        self._trabalho = trabalho
        self._aviso_significado = ""
        self._calculando_significado = False
        self.estado.setText(tr("Preparando a busca..."))
        self.barra.setRange(0, 0)
        self.area_progresso.show()
        self._mostrar_mensagem(tr("Preparando a busca: lendo o texto do documento..."))
        trabalho.start()

    def _progresso(self, feitos: int, total: int, texto: str) -> None:
        self.estado.setText(texto)
        if total > 0:
            self.barra.setRange(0, total)
            self.barra.setValue(feitos)
        else:
            self.barra.setRange(0, 0)
        self.area_progresso.show()

    def _texto_pronto(self, indice: IndiceDocumento) -> None:
        trabalho = self.sender()
        if trabalho is not self._trabalho or trabalho.versao != self.documento.versao_paginas:
            return
        self._indice = indice
        self._versao_indice = trabalho.versao
        self._calculando_significado = indice.total_trechos > 0
        if self._consulta:
            self._executar()

    def _vetores_prontos(self, vetores, trechos) -> None:
        trabalho = self.sender()
        if trabalho is not self._trabalho or self._indice is None:
            return
        self._indice.vetores = vetores
        self._indice.trechos = trechos
        self._calculando_significado = False
        if self._consulta:
            # se ainda não havia resultado escolhido (nada achado pelas palavras), vai ao primeiro
            self._executar(manter_atual=self._atual is not None)

    def _aviso(self, texto: str) -> None:
        if self.sender() is not self._trabalho:
            return
        self._aviso_significado = texto
        self._calculando_significado = False
        self._renderizar()

    def _terminou(self) -> None:
        trabalho = self.sender()
        if trabalho is not self._trabalho:
            return
        self._trabalho = None
        trabalho.deleteLater()
        self.area_progresso.hide()
        self._calculando_significado = False
        if trabalho.erro:
            self._mostrar_mensagem(html.escape(trabalho.erro).replace("\n", "<br>"))
        elif self._indice is not None:
            self._renderizar()

    def _executar(self, manter_atual: bool = False) -> None:
        """Roda a busca no índice pronto e mostra os resultados."""
        from leitor.busca import servico

        indice = self._indice
        if indice is None:
            return
        anterior = self._resultados[self._atual] if (manter_atual and self._atual is not None) else None
        termos = buscador.termos_da_busca(self._consulta)
        if not termos:
            self._resultados = []
            self._mostrar_mensagem(tr("Digite palavras ou números para buscar."))
            return
        exatas = buscador.buscar_exatas(indice, termos)
        conceitos = buscador.conceitos(indice, termos, servico.sinonimos(), buscador.palavras_digitadas(self._consulta))
        parecidas = buscador.buscar_parecidas(indice, conceitos, exatas)
        significado: list[Resultado] = []
        modelo = servico.modelo_carregado()
        if indice.vetores is not None and modelo is not None:
            try:
                vetor = modelo.vetores([self._consulta], tipo="query")[0]
                significado = buscador.buscar_significado(indice, vetor, exatas + parecidas)
            except Exception:  # noqa: BLE001
                log.exception("Falha na busca por significado")
        self._resultados = exatas + parecidas + significado
        self._tambem = buscador.descrever_conceitos(conceitos)
        self._atual = None
        if anterior is not None:
            for n, r in enumerate(self._resultados):
                if (r.grupo, r.pagina, r.palavras) == (anterior.grupo, anterior.pagina, anterior.palavras):
                    self._atual = n
                    break
        self._renderizar()
        if self._resultados and self._atual is None and not manter_atual and self._ir_ao_primeiro:
            self.ir(0)

    # ---------------------------------------------------------- navegação
    def passo(self, direcao: int) -> None:
        if not self._resultados:
            return
        if self._atual is None:
            self.ir(0 if direcao > 0 else len(self._resultados) - 1)
        else:
            self.ir((self._atual + direcao) % len(self._resultados))

    def ir(self, n: int) -> None:
        if not (0 <= n < len(self._resultados)):
            return
        if self._indice is None or self._versao_indice != self.documento.versao_paginas:
            return  # resultados de uma versão antiga do documento
        self._atual = n
        atual = self._resultados[n]
        destaques = []
        posicao_atual = 0
        for r in self._resultados:
            if r.grupo == SIGNIFICADO and r is not atual:
                continue  # trechos inteiros de outros resultados poluiriam a página
            if r is atual:
                posicao_atual = len(destaques)
            destaques.append((r.pagina, list(r.rets)))
        ret = atual.rets[0] if atual.rets else (0, 0, 0, 0)
        self.mostrarResultado.emit(destaques, posicao_atual, atual.pagina, ret)
        self._renderizar()
        self.lista.scrollToAnchor(f"r{n}")

    def _clicou(self, url: QUrl) -> None:
        texto = url.toString()
        if texto.startswith("r:"):
            try:
                self.ir(int(texto[2:]))
            except ValueError:
                pass

    # ---------------------------------------------------------- exibição
    def _mostrar_ajuda(self) -> None:
        self.lista.setHtml(AJUDA)
        self.posicao.setText("")
        self._atualizar_botoes()

    def _mostrar_mensagem(self, texto: str) -> None:
        self.lista.setHtml(f"<p>{texto}</p>")
        self.posicao.setText("")
        self._atualizar_botoes()

    def _atualizar_botoes(self) -> None:
        tem = bool(self._resultados)
        self.botao_anterior.setEnabled(tem)
        self.botao_proximo.setEnabled(tem)

    def _avisos_do_indice(self) -> list[str]:
        avisos = []
        indice = self._indice
        if indice is not None:
            sem_texto = indice.sem_texto
            if sem_texto:
                n = len(sem_texto)
                quais = tr("1 página é") if n == 1 else tr("{n} páginas são").format(n=n)
                avisos.append(
                    tr("{quais} só imagem e ainda não passaram pelo OCR; o texto delas fica fora da busca. Use OCR → Ler texto de todas as páginas.").format(quais=quais)
                )
        if self._aviso_significado:
            avisos.append(self._aviso_significado)
        return avisos

    def _renderizar(self) -> None:
        avisos = self._avisos_do_indice()
        self.avisos.setText("\n".join(avisos))
        self.avisos.setVisible(bool(avisos))
        if not self._consulta or self._indice is None:
            return
        barra = self.lista.verticalScrollBar().value()
        cor_texto = self.palette().color(QPalette.ColorRole.Text).name()
        partes = [
            f"<style>a {{ color: {cor_texto}; text-decoration: none; }} "
            ".pag { color: #666; } .motivo { color: #777; } .tambem { color: #666; }</style>"
        ]
        if self._tambem:
            partes.append(tr("<p class='tambem'>Também procurado: {v}</p>").format(v=html.escape(self._tambem)))
        posicoes = {id(r): n for n, r in enumerate(self._resultados)}
        for grupo in (EXATA, PARECIDA, SIGNIFICADO):
            itens = [r for r in self._resultados if r.grupo == grupo]
            titulo = NOMES_GRUPOS[grupo]
            if grupo == SIGNIFICADO and self._calculando_significado:
                partes.append(f"<p><b>{titulo}</b> <span class='pag'>{tr('(preparando...)')}</span></p>")
                continue
            if grupo == SIGNIFICADO and self._aviso_significado and not itens:
                continue
            if not itens:
                partes.append("<p class='pag'>" + tr("{titulo}: nada encontrado").format(titulo=titulo) + "</p>")
                continue
            partes.append(f"<p><b>{titulo} ({len(itens)})</b></p>")
            partes.append("<table width='100%' cellspacing='0' cellpadding='4'>")
            for r in itens:
                n = posicoes[id(r)]
                fundo = " bgcolor='#fff1a8'" if n == self._atual else ""
                cor = " style='color: #000;'" if n == self._atual else ""
                motivo = f"<br><span class='motivo'>{html.escape(r.motivo)}</span>" if r.motivo else ""
                partes.append(
                    f"<tr><td{fundo}><a name='r{n}' href='r:{n}'{cor}>"
                    f"<span class='pag'>{tr('p. {v}').format(v=r.pagina + 1)}</span>&nbsp; {r.trecho}</a>{motivo}</td></tr>"
                )
            partes.append("</table>")
        self.lista.setHtml("".join(partes))
        self.lista.verticalScrollBar().setValue(barra)
        total = len(self._resultados)
        if total == 0:
            self.posicao.setText(tr("Nada encontrado"))
        elif self._atual is None:
            self.posicao.setText(tr("{total} resultado(s)").format(total=total))
        else:
            self.posicao.setText(tr("{v} de {total}").format(v=self._atual + 1, total=total))
        self._atualizar_botoes()
