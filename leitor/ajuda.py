"""Guia rápido (Ajuda > Guia rápido, F1): as tarefas principais em poucas linhas, em português ou inglês.
O Compilador tem o guia dele (botão Guia, F1, na janela do Compilador).

Os guias ficam dentro do programa (não dependem de arquivo nenhum) e podem ser salvos em PDF pelo botão
"Salvar como PDF...". Aqui fica só o caminho de cada tarefa nos menus.
O texto não tem links: o programa não abre páginas da internet."""

from __future__ import annotations

from html import escape

from pathlib import Path

from PySide6.QtCore import QMarginsF, QStandardPaths
from PySide6.QtGui import QPageLayout, QPageSize, QPdfWriter, QTextDocument
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QMessageBox, QTextBrowser, QVBoxLayout, QWidget,
)

from leitor import EMAIL_SUPORTE, NOME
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
            tr("O Compilador tem o guia dele: botão Guia (F1), na janela do Compilador."),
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
    partes.append(f"<p><i>{escape(tr('Atalhos: Ajuda > Atalhos do teclado. Erros e sugestões: Ajuda > '
                                     'Relatar um problema ou sugerir melhoria (e-mail {EMAIL}).').format(EMAIL=EMAIL_SUPORTE))}"
                  "</i></p>")
    return "".join(partes)


def secoes_do_compilador() -> list[tuple[str, list[str]]]:
    """(título, itens) do guia do Compilador, já no idioma da tela."""
    return [
        (tr("Começar"), [
            tr("Em \"Pasta com as subpastas de PDFs\", escolha a pasta dos documentos. Em \"Pasta onde gravar "
               "os .md\", escolha outra pasta, de preferência vazia."),
            tr("Em \"Como gerar os .md\", escolha um .md por subpasta (junta os PDFs de cada pasta) ou um .md "
               "para cada PDF."),
            tr("Confira a lista: cada linha em negrito é um .md; dentro dela ficam os PDFs que entram nele."),
            tr("Clique em Compilar. Na primeira vez todos os PDFs são convertidos, o que pode demorar."),
            tr("No NotebookLM, suba só os arquivos .md. Cada .md vira uma fonte."),
        ]),
        (tr("Um .md por subpasta"), [
            tr("\"Um .md por subpasta do nível\": no nível 1, cada subpasta da pasta escolhida vira um .md, com "
               "tudo o que está dentro dela; no nível 2, cada subpasta das subpastas; e assim por diante."),
            tr("PDFs soltos acima do nível vão para o .md da pasta onde estão."),
            tr("Pastas com o mesmo nome ganham o caminho no nome do .md (ex.: ADM 1 - Cadastros.md)."),
        ]),
        (tr("Um .md para cada PDF"), [
            tr("Cada PDF da pasta e de todas as subpastas vira um .md com o mesmo nome "
               "(ex.: IT-001 REV 3.pdf → IT-001 REV 3.md)."),
            tr("PDFs com o mesmo nome em pastas diferentes ganham o caminho no nome do .md."),
            tr("Quando um PDF sai da pasta ou ganha uma revisão nova, o .md antigo dele sobra; no fim da "
               "compilação, o Compilador pergunta se pode apagá-lo."),
        ]),
        (tr("Organizar os .md em pastas"), [
            tr("\"Separar em pastas pelo nível\": \"não\" grava todos os .md juntos; 1 cria uma pasta para cada "
               "subpasta da pasta escolhida; 2 ou mais repete as subpastas até esse nível."),
            tr("Bom para fazer um caderno do NotebookLM para cada pasta."),
        ]),
        (tr("O que entra em cada .md"), [
            tr("Marque o que quiser: descrever as imagens, ler com o OCR as páginas escaneadas, transcrever as "
               "fórmulas (mais lento) e reconhecer os títulos dos PDFs sem marcadores."),
            tr("\"Dividir o .md quando passar de\": acima do limite de palavras ou de MB, o .md é dividido em "
               "partes (_parte1, _parte2...), cada uma abaixo do limite. O NotebookLM aceita cerca de 500 mil "
               "palavras por fonte."),
        ]),
        (tr("Atualizar depois (só o que mudou)"), [
            tr("Verificar alterações: compara a pasta com o que já foi compilado, sem converter nada."),
            tr("A coluna Situação mostra cada PDF: novo, revisado (mudou o número da REV), modificado (mesmo "
               "nome, conteúdo diferente), apagado da pasta ou mudado de lugar."),
            tr("O que mudou já vem marcado. Desmarque o que quiser deixar para depois; \"Marcar tudo\" converte "
               "tudo de novo (demorado); \"Mostrar só o que mudou\" esconde o resto."),
            tr("Compilar converte só os PDFs marcados; os outros entram no .md com a conversão guardada."),
        ]),
        (tr("Relatórios"), [
            tr("Salvar relatório...: grava a verificação num .csv que abre no Excel."),
            tr("O arquivo \"{REGISTRO}\", na pasta dos .md, guarda o histórico: quando cada PDF foi compilado, a "
               "revisão e o que aconteceu.").format(REGISTRO=tr("Registro do Compilador.csv")),
        ]),
        (tr("Bom saber"), [
            tr("Mudar o modo, o nível, a separação em pastas ou o limite não converte nada de novo: os .md são "
               "montados com as conversões guardadas."),
            tr("PDFs com senha ou estragados ficam de fora; a janela avisa quais e por quê."),
            tr("Cancelar termina o PDF da vez; os .md que já ficaram prontos continuam gravados."),
            tr("Na pasta dos .md ficam também a pasta oculta .loose_compilador e o arquivo .loose_compilador.json. "
               "Não suba os dois para o NotebookLM e não os apague: sem eles, a próxima compilação converte tudo "
               "de novo."),
        ]),
    ]


def html_do_guia_do_compilador() -> str:
    partes = [f"<h2>{escape(tr('Guia do Compilador'))}</h2>",
              f"<p>{escape(tr('O Compilador converte os PDFs de uma pasta em arquivos Markdown (.md), prontos para '
                              'o NotebookLM. Tudo funciona sem internet: nenhum arquivo sai do seu computador.'))}</p>"]
    for titulo, itens in secoes_do_compilador():
        partes.append(f"<h3>{escape(titulo)}</h3><ul>")
        partes += [f"<li>{escape(item)}</li>" for item in itens]
        partes.append("</ul>")
    partes.append(f"<p><i>{escape(tr('Erros e sugestões: botão Relatar um problema (e-mail {EMAIL}).').format(EMAIL=EMAIL_SUPORTE))}"
                  "</i></p>")
    return "".join(partes)


class DialogoGuia(QDialog):
    def __init__(self, parent: QWidget | None = None, titulo: str | None = None, html: str | None = None):
        super().__init__(parent)
        self.titulo = titulo or tr("Guia rápido")
        self.html = html or html_do_guia()
        self.setWindowTitle(self.titulo)
        self.resize(660, 700)
        texto = QTextBrowser()
        texto.setOpenLinks(False)
        texto.setOpenExternalLinks(False)
        texto.setHtml(self.html)
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        salvar = botoes.addButton(tr("Salvar como PDF..."), QDialogButtonBox.ButtonRole.ActionRole)
        salvar.clicked.connect(self._salvar_pdf)
        botoes.rejected.connect(self.reject)
        coluna = QVBoxLayout(self)
        coluna.addWidget(texto, 1)
        coluna.addWidget(botoes)

    def _salvar_pdf(self) -> None:
        pasta = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        destino, _ = QFileDialog.getSaveFileName(self, tr("Salvar como PDF..."),
                                                 str(Path(pasta) / f"{self.titulo}.pdf"), "PDF (*.pdf)")
        if not destino:
            return
        if not destino.lower().endswith(".pdf"):
            destino += ".pdf"
        try:
            salvar_guia_em_pdf(self.html, Path(destino), self.titulo)
        except OSError as erro:
            QMessageBox.warning(self, self.titulo, tr("Não consegui salvar o PDF: {erro}").format(erro=erro))


def salvar_guia_em_pdf(html: str, destino: Path, titulo: str = "") -> None:
    """Grava o guia num PDF A4 (para guardar ou imprimir). Só escreve o arquivo escolhido."""
    escritor = QPdfWriter(str(destino))
    escritor.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                                       QMarginsF(18, 18, 18, 18), QPageLayout.Unit.Millimeter))
    escritor.setTitle(titulo)
    escritor.setCreator(NOME)
    documento = QTextDocument()
    documento.setHtml(html)
    documento.print_(escritor)
    if not destino.exists() or destino.stat().st_size == 0:
        raise OSError(tr("o arquivo não foi criado"))
