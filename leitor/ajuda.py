"""Guia rápido (Ajuda > Guia rápido, F1): as tarefas principais em poucas linhas, em português ou inglês.

O manual completo é o LEIA-ME.md, na pasta do programa. Aqui fica só o caminho de cada tarefa nos menus.
O texto não tem links: o programa não abre páginas da internet."""

from __future__ import annotations

from html import escape

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser, QVBoxLayout, QWidget

from leitor import NOME
from leitor.idioma import tr


def secoes() -> list[tuple[str, list[str]]]:
    """(título, itens) de cada parte do guia, já no idioma da tela."""
    return [
        (tr("Abrir e ler"), [
            tr("Arquivo > Abrir (Ctrl+O), ou arraste o PDF para a janela. Cada PDF abre numa aba."),
            tr("Painel lateral (F4): miniaturas das páginas e marcadores."),
            tr("Zoom: Ctrl + roda do mouse. Exibir > Ajustar à largura (Ctrl+0)."),
            tr("Exibir > Modo noturno (Ctrl+Shift+N) e Ler em voz alta (F9)."),
        ]),
        (tr("Anotar"), [
            tr("Anotações > Destacar, Sublinhar ou Tachar, e depois arraste o mouse sobre o texto."),
            tr("Anotações > Nota ou Texto, e depois clique no lugar da página."),
            tr("Lista de anotações (F7): ver todas e exportar."),
        ]),
        (tr("Preencher formulários"), [
            tr("Clique no campo e digite. Ctrl+Shift+E vai para o próximo campo vazio."),
            tr("Formulário > Fixar as respostas: o que foi escrito vira parte da página."),
        ]),
        (tr("Organizar páginas"), [
            tr("Menu Páginas, ou clique com o botão direito numa miniatura: girar, inserir outro PDF, "
               "extrair, separar e excluir."),
            tr("Arquivo > Unir PDFs: junta vários arquivos num só."),
        ]),
        (tr("Encontrar texto"), [
            tr("Editar > Buscar (Ctrl+F): a palavra exata."),
            tr("Editar > Busca inteligente (Ctrl+Shift+F): também variações, sinônimos e frases com o mesmo sentido."),
        ]),
        (tr("Páginas escaneadas (OCR)"), [
            tr("OCR > Ler texto desta página ou de todas as páginas: reconhece o texto das imagens."),
            tr("OCR > Tornar pesquisável: grava o texto reconhecido dentro do PDF."),
            tr("OCR > Ler fórmula (IA) e Converter com IA: para fórmulas e páginas difíceis."),
        ]),
        (tr("Segurança"), [
            tr("Segurança > Tarjar e depois Aplicar as tarjas: o texto escondido sai do arquivo de verdade."),
            tr("Salvar com senha, Tirar a senha e Limpar antes de enviar (você escolhe o que apagar: autor e datas, "
               "anexos, programas embutidos, links, anotações)."),
        ]),
        (tr("Comparar, exportar e imprimir"), [
            tr("Arquivo > Comparar com outra versão: mostra o que mudou entre dois PDFs."),
            tr("Arquivo > Exportar: texto em Markdown ou páginas como imagem. Diminuir o tamanho: arquivo menor."),
            tr("Arquivo > Visualizar impressão (Ctrl+Shift+P) e Imprimir (Ctrl+P)."),
        ]),
        (tr("Compilador"), [
            tr("Programa à parte (atalho \"{NOME} - Compilador\"): junta os PDFs de cada pasta em arquivos "
               ".md, ou faz um .md para cada PDF, por exemplo para o NotebookLM.").format(NOME=NOME),
            tr("Guarda o que já foi feito: na próxima vez, converte só os PDFs novos ou alterados."),
        ]),
    ]


def html_do_guia() -> str:
    partes = [f"<h2>{escape(tr('Guia rápido do {NOME}').format(NOME=NOME))}</h2>",
              f"<p>{escape(tr('Tudo funciona sem internet: nenhum arquivo sai do seu computador.'))}</p>"]
    for titulo, itens in secoes():
        partes.append(f"<h3>{escape(titulo)}</h3><ul>")
        partes += [f"<li>{escape(item)}</li>" for item in itens]
        partes.append("</ul>")
    partes.append(f"<p><i>{escape(tr('Manual completo: o arquivo LEIA-ME.md, na pasta do programa. '
                                     'Atalhos: Ajuda > Atalhos do teclado.'))}</i></p>")
    return "".join(partes)


class DialogoGuia(QDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Guia rápido"))
        self.resize(620, 640)
        texto = QTextBrowser()
        texto.setOpenLinks(False)
        texto.setOpenExternalLinks(False)
        texto.setHtml(html_do_guia())
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        botoes.rejected.connect(self.reject)
        coluna = QVBoxLayout(self)
        coluna.addWidget(texto, 1)
        coluna.addWidget(botoes)
