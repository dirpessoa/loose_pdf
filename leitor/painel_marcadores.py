"""Painel de marcadores: o índice do PDF em níveis, como no Foxit.

- clique num marcador para ir até ele;
- Ctrl+B cria um marcador no ponto que está no alto da tela;
- arraste para mudar a ordem ou pôr um marcador dentro de outro;
- F2 renomeia, Delete exclui, Tab e Shift+Tab mudam o nível.

O painel não grava nada sozinho: cada mudança vira um pedido para a janela,
que aplica no documento (com desfazer) e recarrega a árvore.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Callable, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QToolBar,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
    QWidget,
)

from leitor import marcadores as mod
from leitor.documento import Documento
from leitor.marcadores import Marcador
from leitor.idioma import tr  # noqa: E402

PAPEL = Qt.ItemDataRole.UserRole


class ArvoreMarcadores(QTreeWidget):
    estruturaMudou = Signal()  # o usuário arrastou um marcador
    pedirNivel = Signal(int)  # +1 (Tab) ou -1 (Shift+Tab)
    pedirExcluir = Signal()
    pedirIr = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setColumnCount(1)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDropIndicatorShown(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setUniformRowHeights(True)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setIndentation(16)

    def dropEvent(self, evento) -> None:
        super().dropEvent(evento)
        self.estruturaMudou.emit()

    def keyPressEvent(self, evento) -> None:
        tecla = evento.key()
        if self.state() != QAbstractItemView.State.EditingState:
            if tecla == Qt.Key.Key_Tab:
                self.pedirNivel.emit(+1)
                return
            if tecla == Qt.Key.Key_Backtab:
                self.pedirNivel.emit(-1)
                return
            if tecla == Qt.Key.Key_Delete:
                self.pedirExcluir.emit()
                return
            if tecla in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.pedirIr.emit()
                return
        super().keyPressEvent(evento)

    def focusNextPrevChild(self, proximo: bool) -> bool:
        return False  # Tab muda o nível do marcador, não o foco


class PainelMarcadores(QWidget):
    """Árvore de marcadores com barra de ações."""

    irPara = Signal(int, object)  # página, ponto (sem giro) ou None
    pedirAlteracao = Signal(object, str, int)  # nova lista, descrição do desfazer, posição a escolher depois
    pedirGerar = Signal()  # índice automático
    pedirSumario = Signal()  # página de sumário com links
    pedirExcluirSumario = Signal()
    aviso = Signal(str)

    def __init__(self, documento: Documento, parent=None):
        super().__init__(parent)
        self.documento = documento
        # a janela informa onde o leitor está e sugere um título (texto selecionado ou a linha do topo)
        self.posicao_atual: Callable[[], tuple[int, object]] = lambda: (0, None)
        self.titulo_sugerido: Callable[[int, object], str] = lambda pagina, ponto: tr("Página {v}").format(v=pagina + 1)
        self._lista: list[Marcador] = []
        self._carregando = False

        self.barra = QToolBar()
        self.barra.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.barra2 = QToolBar()
        self.barra2.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.a_novo = self._acao(tr("Novo"), self.novo, tr("Novo marcador no ponto que está no alto da tela (Ctrl+B)"))
        self.a_filho = self._acao(tr("Dentro"), lambda: self.novo(como_filho=True),
                                  tr("Novo marcador dentro do marcador escolhido (um nível abaixo)"))
        self.a_renomear = self._acao(tr("Renomear"), self.renomear, tr("Mudar o nome do marcador (F2)"))
        self.a_excluir = self._acao(tr("Excluir"), self.excluir, tr("Excluir o marcador escolhido (Delete)"))
        self.a_esquerda = self._acao("◀", lambda: self.mudar_nivel(-1), tr("Subir um nível (Shift+Tab)"))
        self.a_direita = self._acao("▶", lambda: self.mudar_nivel(+1),
                                    tr("Descer um nível: fica dentro do marcador de cima (Tab)"))
        self.a_destino = self._acao(tr("Destino aqui"), self.definir_destino,
                                    tr("O marcador escolhido passa a apontar para o ponto no alto da tela"))
        self.a_gerar = self._acao(tr("Gerar índice..."), self.pedirGerar.emit,
                                  tr("Criar os marcadores automaticamente, pelo sumário ou pelos títulos do documento"))
        self.a_sumario = self._acao(tr("Sumário..."), self.pedirSumario.emit,
                                    tr("Pôr no PDF uma página de sumário, com links, feita a partir dos marcadores"))
        self.a_inserir_sumario = self._acao(tr("Inserir página de sumário..."), self.pedirSumario.emit,
                                            self.a_sumario.toolTip())
        self.a_excluir_sumario = self._acao(tr("Excluir página de sumário..."), self.pedirExcluirSumario.emit,
                                            tr("Tirar do PDF a página de sumário feita pelo programa"))
        menu_sumario = QMenu(self)
        menu_sumario.addActions([self.a_inserir_sumario, self.a_excluir_sumario])
        self.a_sumario.setMenu(menu_sumario)  # na barra: clique insere; a setinha mostra as duas opções
        self.a_expandir = self._acao(tr("Expandir tudo"), lambda: self.arvore.expandAll(), "")
        self.a_recolher = self._acao(tr("Recolher tudo"), lambda: self.arvore.collapseAll(), "")
        self.barra.addActions([self.a_novo, self.a_filho, self.a_renomear, self.a_excluir])
        self.barra2.addActions([self.a_esquerda, self.a_direita])
        self.barra2.addSeparator()
        self.barra2.addActions([self.a_gerar, self.a_sumario])

        self.arvore = ArvoreMarcadores()
        self.arvore.itemClicked.connect(lambda item, _c: self._ir(item))
        self.arvore.itemChanged.connect(self._ao_mudar_texto)
        self.arvore.estruturaMudou.connect(self._ao_arrastar)
        self.arvore.pedirNivel.connect(self.mudar_nivel)
        self.arvore.pedirExcluir.connect(self.excluir)
        self.arvore.pedirIr.connect(lambda: self._ir(self.arvore.currentItem()))
        self.arvore.itemSelectionChanged.connect(self._atualizar_acoes)
        self.arvore.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.arvore.customContextMenuRequested.connect(self._menu)

        vazio = QWidget()
        coluna_vazio = QVBoxLayout(vazio)
        explicacao = QLabel(
            tr("Este PDF ainda não tem marcadores.\n\nPara marcar um ponto, deixe-o no alto da tela e tecle Ctrl+B (ou clique em Novo).\n\nOu deixe o programa criar o índice sozinho, a partir do sumário ou dos títulos do documento:")
        )
        explicacao.setWordWrap(True)
        botao = QPushButton(tr("Gerar índice automaticamente..."))
        botao.clicked.connect(self.pedirGerar.emit)
        coluna_vazio.addWidget(explicacao)
        coluna_vazio.addWidget(botao)
        coluna_vazio.addStretch()

        self.pilha = QStackedWidget()
        self.pilha.addWidget(vazio)
        self.pilha.addWidget(self.arvore)

        coluna = QVBoxLayout(self)
        coluna.setContentsMargins(0, 0, 0, 0)
        coluna.setSpacing(0)
        coluna.addWidget(self.barra)
        coluna.addWidget(self.barra2)
        coluna.addWidget(self.pilha, 1)
        self._atualizar_acoes()

    def _acao(self, texto: str, funcao, dica: str) -> QAction:
        acao = QAction(texto, self)
        acao.setToolTip(dica or texto)
        acao.setStatusTip(dica)
        acao.triggered.connect(lambda _=False: funcao())
        return acao

    @property
    def tem_marcadores(self) -> bool:
        return bool(self._lista)

    # ------------------------------------------------------------- leitura
    def recarregar(self, selecionar: Optional[int] = None) -> None:
        """Lê os marcadores do documento e remonta a árvore.

        Se a árvore não mudou (por exemplo, depois de mexer nas páginas), os
        marcadores abertos e o escolhido continuam como estavam. Se mudou, vale o
        que está gravado no PDF (cada alteração grava também o que está aberto).
        """
        estrutura_antes = [(m.titulo, m.nivel) for m in self._lista]
        abertos_antes = self._abertos()
        atual_antes = self._posicao_atual_na_lista() if selecionar is None else selecionar
        self._lista = self.documento.marcadores() if self.documento.aberto else []
        if [(m.titulo, m.nivel) for m in self._lista] != estrutura_antes:
            abertos_antes = None
        self._carregando = True
        self.arvore.clear()
        pais: list[QTreeWidgetItem] = []
        itens: list[QTreeWidgetItem] = []
        for m in self._lista:
            item = QTreeWidgetItem([m.titulo])
            item.setData(0, PAPEL, m)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsDragEnabled
                          | Qt.ItemFlag.ItemIsDropEnabled)
            self._aplicar_estilo(item, m)
            while len(pais) >= m.nivel:
                pais.pop()
            if pais:
                pais[-1].addChild(item)
            else:
                self.arvore.addTopLevelItem(item)
            pais.append(item)
            itens.append(item)
        for i, (item, m) in enumerate(zip(itens, self._lista)):
            if item.childCount():
                item.setExpanded(i in abertos_antes if abertos_antes is not None else not m.recolhido)
        self._carregando = False
        self.pilha.setCurrentIndex(1 if self._lista else 0)
        if atual_antes is not None and 0 <= atual_antes < len(itens):
            alvo = itens[atual_antes]
            pai = alvo.parent()
            while pai is not None:
                pai.setExpanded(True)
                pai = pai.parent()
            self.arvore.setCurrentItem(alvo)
            self.arvore.scrollToItem(alvo)
        self._atualizar_acoes()

    def _abertos(self) -> Optional[set[int]]:
        if not self._lista or self.arvore.topLevelItemCount() == 0:
            return None
        return {i for i, item in enumerate(self._itens_em_ordem()) if item.childCount() and item.isExpanded()}

    def _aplicar_estilo(self, item: QTreeWidgetItem, m: Marcador) -> None:
        fonte = QFont(item.font(0))
        fonte.setBold(bool(m.extras.get("bold")))
        fonte.setItalic(bool(m.extras.get("italic")))
        item.setFont(0, fonte)
        cor = m.extras.get("color")
        if cor and len(cor) == 3 and max(cor) > 0 and not m.externo:
            item.setForeground(0, QColor.fromRgbF(*[min(1.0, max(0.0, float(c))) for c in cor]))
        if m.externo:
            destino = m.extras["destino"]
            alvo = destino.get("uri") or destino.get("file") or tr("fora do documento")
            item.setToolTip(0, tr("{titulo}\nAponta para fora do documento: {alvo}\n(por segurança, não é aberto)").format(titulo=m.titulo, alvo=alvo))
            item.setForeground(0, QColor("#888888"))
        elif m.tem_destino:
            item.setToolTip(0, tr("{titulo}\nPágina {v}").format(titulo=m.titulo, v=m.pagina + 1))
        else:
            item.setToolTip(0, tr("{titulo}\n(sem destino)").format(titulo=m.titulo))
            item.setForeground(0, QColor("#888888"))

    def _itens_em_ordem(self) -> list[QTreeWidgetItem]:
        itens = []
        iterador = QTreeWidgetItemIterator(self.arvore)
        while iterador.value():
            itens.append(iterador.value())
            iterador += 1
        return itens

    def lista_da_arvore(self) -> list[Marcador]:
        """Marcadores como estão na árvore agora (ordem, níveis, nomes e o que está recolhido)."""
        saida = []

        def visitar(item: QTreeWidgetItem, nivel: int) -> None:
            m = item.data(0, PAPEL)
            titulo = " ".join(item.text(0).split()) or m.titulo
            saida.append(replace(m, titulo=titulo, nivel=nivel,
                                 recolhido=bool(item.childCount()) and not item.isExpanded()))
            for k in range(item.childCount()):
                visitar(item.child(k), nivel + 1)

        for k in range(self.arvore.topLevelItemCount()):
            visitar(self.arvore.topLevelItem(k), 1)
        return saida

    def _posicao_atual_na_lista(self) -> Optional[int]:
        atual = self.arvore.currentItem()
        if atual is None:
            return None
        for i, item in enumerate(self._itens_em_ordem()):
            if item is atual:
                return i
        return None

    def _atualizar_acoes(self) -> None:
        aberto = self.documento.aberto
        escolhido = self.arvore.currentItem() is not None and bool(self._lista)
        for acao in (self.a_novo, self.a_gerar):
            acao.setEnabled(aberto)
        for acao in (self.a_filho, self.a_renomear, self.a_excluir, self.a_destino):
            acao.setEnabled(aberto and escolhido)
        i = self._posicao_atual_na_lista()
        lista = self._lista
        self.a_esquerda.setEnabled(aberto and i is not None and i < len(lista) and lista[i].nivel > 1)
        self.a_direita.setEnabled(aberto and i is not None and self._irmao_anterior(lista, i) is not None)
        self.a_sumario.setEnabled(aberto)  # sem marcadores, a janela oferece gerar o índice

    # ------------------------------------------------------------ navegação
    def _ir(self, item: Optional[QTreeWidgetItem]) -> None:
        if item is None:
            return
        m: Marcador = item.data(0, PAPEL)
        if m.tem_destino:
            self.irPara.emit(m.pagina, m.ponto)
        elif m.externo:
            self.aviso.emit(tr("Este marcador aponta para fora do documento. Por segurança, o programa não o abre."))
        else:
            self.aviso.emit(tr("Este marcador não tem destino. Use “Destino aqui” para ligá-lo a um ponto do documento."))

    def _menu(self, posicao) -> None:
        item = self.arvore.itemAt(posicao)
        if item is not None:
            self.arvore.setCurrentItem(item)
        menu = QMenu(self)
        if item is not None:
            ir = menu.addAction(tr("Ir até o marcador"))
            ir.triggered.connect(lambda: self._ir(item))
            menu.addSeparator()
        menu.addActions([self.a_novo, self.a_filho])
        if item is not None:
            menu.addActions([self.a_renomear, self.a_destino, self.a_esquerda, self.a_direita, self.a_excluir])
        menu.addSeparator()
        menu.addActions([self.a_expandir, self.a_recolher])
        menu.addSeparator()
        menu.addActions([self.a_gerar, self.a_sumario])
        menu.exec(self.arvore.viewport().mapToGlobal(posicao))

    # -------------------------------------------------------------- edição
    def _pedir(self, lista: list[Marcador], descricao: str, selecionar: int) -> None:
        # adiado: a árvore é remontada depois, quando a edição ou o arrasto já terminaram
        # (remontar no meio deles apagaria o item que o Qt ainda está usando)
        QTimer.singleShot(0, lambda: self.pedirAlteracao.emit(lista, descricao, selecionar))

    def novo(
        self, como_filho: bool = False, titulo: Optional[str] = None,
        destino: Optional[tuple[int, object]] = None, sugestao: Optional[str] = None,
    ) -> None:
        """Novo marcador no ponto que está no alto da tela (ou no `destino` dado: página e ponto sem giro).

        Sem `titulo`, pergunta o nome, já preenchido com a `sugestao` (ou com a sugestão da janela).
        """
        from PySide6.QtWidgets import QInputDialog

        if not self.documento.aberto:
            return
        pagina, ponto = destino if destino is not None else self.posicao_atual()
        if sugestao is None:
            sugestao = titulo if titulo is not None else self.titulo_sugerido(pagina, ponto)
        if titulo is None:
            texto, ok = QInputDialog.getText(
                self, tr("Novo marcador"), tr("Nome do marcador (página {v}):").format(v=pagina + 1), text=sugestao
            )
            if not ok:
                return
            titulo = " ".join(texto.split()) or tr("Página {v}").format(v=pagina + 1)
        ponto_xy = (round(float(ponto.x), 2), round(float(ponto.y), 2)) if ponto is not None else None
        lista = self.lista_da_arvore()
        i = self._posicao_atual_na_lista()
        if i is None or i >= len(lista):
            posicao = mod.posicao_por_ordem(lista, pagina, ponto_xy[1] if ponto_xy else 0.0)
            nivel = 1
        elif como_filho:
            posicao = mod.fim_da_subarvore(lista, i)
            nivel = lista[i].nivel + 1
        else:
            posicao = mod.fim_da_subarvore(lista, i)
            nivel = lista[i].nivel
        novo = Marcador(titulo, nivel, pagina, ponto_xy)
        lista.insert(posicao, novo)
        self._pedir(lista, tr("Novo marcador"), posicao)

    def renomear(self) -> None:
        item = self.arvore.currentItem()
        if item is not None:
            self.arvore.editItem(item, 0)

    def _ao_mudar_texto(self, item: QTreeWidgetItem, _coluna: int) -> None:
        if self._carregando:
            return
        m: Marcador = item.data(0, PAPEL)
        novo_titulo = " ".join(item.text(0).split())
        if not novo_titulo:
            self._carregando = True
            item.setText(0, m.titulo)
            self._carregando = False
            return
        if novo_titulo != m.titulo:
            self._pedir(self.lista_da_arvore(), "Renomear marcador", self._posicao_atual_na_lista() or 0)

    def _ao_arrastar(self) -> None:
        if self._carregando:
            return
        nova = self.lista_da_arvore()
        if [(m.titulo, m.nivel, m.pagina) for m in nova] != [(m.titulo, m.nivel, m.pagina) for m in self._lista]:
            self._pedir(nova, "Mover marcador", self._posicao_atual_na_lista() or 0)

    def excluir(self) -> None:
        i = self._posicao_atual_na_lista()
        lista = self.lista_da_arvore()
        if i is None or i >= len(lista):
            return
        levar = False
        if mod.tem_filhos(lista, i):
            caixa = QMessageBox(self)
            caixa.setWindowTitle(tr("Excluir marcador"))
            caixa.setText(tr("“{titulo}” tem marcadores dentro dele.").format(titulo=lista[i].titulo))
            caixa.setInformativeText(tr("Excluir também os de dentro?"))
            todos = caixa.addButton(tr("Excluir todos"), QMessageBox.ButtonRole.DestructiveRole)
            so_ele = caixa.addButton(tr("Só este (os de dentro sobem)"), QMessageBox.ButtonRole.AcceptRole)
            caixa.addButton(tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
            caixa.exec()
            if caixa.clickedButton() not in (todos, so_ele):
                return
            levar = caixa.clickedButton() is todos
        nova = mod.remover(lista, [i], levar_filhos=levar)
        self._pedir(nova, tr("Excluir marcador"), min(i, len(nova) - 1) if nova else -1)

    @staticmethod
    def _irmao_anterior(lista: list[Marcador], i: int) -> Optional[int]:
        if i >= len(lista):
            return None
        nivel = lista[i].nivel
        for j in range(i - 1, -1, -1):
            if lista[j].nivel < nivel:
                return None
            if lista[j].nivel == nivel:
                return j
        return None

    def mudar_nivel(self, direcao: int) -> None:
        i = self._posicao_atual_na_lista()
        lista = self.lista_da_arvore()
        if i is None or i >= len(lista):
            return
        fim = mod.fim_da_subarvore(lista, i)
        if direcao > 0:
            if self._irmao_anterior(lista, i) is None:
                self.aviso.emit(tr("Para descer um nível, o marcador precisa ter outro do mesmo nível logo acima."))
                return
            nova = lista[:i] + [replace(m, nivel=m.nivel + 1) for m in lista[i:fim]] + lista[fim:]
            self._pedir(nova, tr("Descer o nível do marcador"), i)
            return
        if lista[i].nivel <= 1:
            return
        # sobe um nível: sai de dentro do "pai" e fica logo depois dele
        pai = max(j for j in range(i) if lista[j].nivel == lista[i].nivel - 1)
        bloco = [replace(m, nivel=m.nivel - 1) for m in lista[i:fim]]
        resto = lista[:i] + lista[fim:]
        fim_pai = mod.fim_da_subarvore(resto, pai)
        nova = resto[:fim_pai] + bloco + resto[fim_pai:]
        self._pedir(nova, tr("Subir o nível do marcador"), fim_pai)

    def definir_destino(self) -> None:
        i = self._posicao_atual_na_lista()
        lista = self.lista_da_arvore()
        if i is None or i >= len(lista):
            return
        pagina, ponto = self.posicao_atual()
        ponto_xy = (round(float(ponto.x), 2), round(float(ponto.y), 2)) if ponto is not None else None
        extras = {k: v for k, v in lista[i].extras.items() if k != "destino"}
        lista[i] = replace(lista[i], pagina=pagina, ponto=ponto_xy, extras=extras)
        self._pedir(lista, tr("Mudar o destino do marcador"), i)


def atalho_novo_marcador() -> QKeySequence:
    return QKeySequence("Ctrl+B")
