"""O documento aberto: guarda o PDF na memória, aplica as mudanças e controla o desfazer.

Por que guardar na memória:
- o arquivo original não fica travado pelo Windows enquanto o programa está aberto;
- ao salvar, o programa grava primeiro um arquivo temporário e só então troca o
  original. Se algo falhar no meio, o original continua intacto.

Coordenadas: o PyMuPDF dá a posição de palavras e anotações como se a página
não estivesse girada. A conversão para a tela fica no visualizador.
"""

from __future__ import annotations

import itertools
import logging
import os
import tempfile
from pathlib import Path
from typing import Callable, Iterable, Sequence

import pymupdf

from leitor import marcadores as mod_marcadores
from leitor.marcadores import Marcador
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

# Histórico do desfazer: no máximo 40 passos e cerca de 500 MB de memória.
MAX_PASSOS = 40
MAX_BYTES = 500 * 1024 * 1024

_contador_estados = itertools.count(1)


# Cores das marcações: (clara para o marca-texto, escura para sublinhado e tachado)
CORES_MARCACAO = {
    "amarelo": ((1.0, 0.93, 0.25), (0.80, 0.62, 0.0)),
    "verde": ((0.56, 0.93, 0.48), (0.10, 0.55, 0.15)),
    "azul": ((0.53, 0.80, 1.0), (0.10, 0.40, 0.85)),
    "rosa": ((1.0, 0.62, 0.82), (0.85, 0.15, 0.50)),
    "laranja": ((1.0, 0.72, 0.35), (0.90, 0.42, 0.0)),
}
ESTILOS_MARCACAO = {"destacar": tr("Destacar"), "sublinhar": tr("Sublinhar"), "tachar": tr("Tachar")}
TAMANHO_CAIXA = 11  # letra das caixas de texto
COR_CAIXA = (1.0, 1.0, 0.86)
_LETRA_CAIXA = pymupdf.Font("helv")


def _caixa_para_texto(pagina: pymupdf.Page, inicio: pymupdf.Rect, texto: str) -> pymupdf.Rect:
    """Retângulo (na página como aparece) onde o texto cabe, a partir do canto de `inicio`.

    Usa a largura de `inicio` se ela for útil; senão, a da linha mais comprida (até 320 pontos).
    A altura é a das linhas quebradas nessa largura (ou a de `inicio`, se for maior).
    """
    folga = 8.0
    tamanho = TAMANHO_CAIXA

    def largura_de(trecho: str) -> float:
        return _LETRA_CAIXA.text_length(trecho, fontsize=tamanho)

    if inicio.width >= 40:
        largura = inicio.width
    else:
        maior = max((largura_de(linha) for linha in texto.splitlines() or [""]), default=0.0)
        largura = min(320.0, max(60.0, maior + folga + 4))
    util = largura - folga
    linhas = 0
    for paragrafo in texto.splitlines() or [""]:
        atual = ""
        linhas += 1
        for palavra in paragrafo.split():
            tentativa = f"{atual} {palavra}".strip()
            if atual and largura_de(tentativa) > util:
                linhas += 1
                atual = palavra
            else:
                atual = tentativa
    altura = max(inicio.height if inicio.width >= 40 else 0.0, linhas * tamanho * 1.3 + folga)
    caixa = pymupdf.Rect(inicio.x0, inicio.y0, inicio.x0 + largura, inicio.y0 + altura)
    # dentro da página
    limite = pagina.rect
    if caixa.x1 > limite.x1:
        caixa.x0, caixa.x1 = max(limite.x0, limite.x1 - caixa.width), limite.x1
    if caixa.y1 > limite.y1:
        caixa.y0, caixa.y1 = max(limite.y0, limite.y1 - caixa.height), limite.y1
    return caixa


NOMES_ANOTACAO = {
    "Highlight": tr("Destaque"), "Underline": tr("Sublinhado"), "StrikeOut": tr("Tachado"), "Squiggly": tr("Ondulado"),
    "Text": tr("Nota"), "FreeText": tr("Caixa de texto"), "Square": tr("Retângulo"), "Circle": tr("Círculo"), "Line": tr("Linha"),
    "PolyLine": tr("Linha"), "Polygon": tr("Polígono"), "Ink": tr("Desenho"), "Stamp": tr("Carimbo"), "Caret": tr("Inserção"),
    "Redact": tr("Tarja (ainda não aplicada)"), "FileAttachment": tr("Arquivo anexado"), "Sound": "Som",
}
_MARCAS_DE_TEXTO = ("Highlight", "Underline", "StrikeOut", "Squiggly")


def _nome_da_cor(cor) -> str:
    """Nome da cor de marcação mais parecida ("" se não parecer nenhuma)."""
    if not cor or len(cor) != 3:
        return ""
    melhor, distancia = "", 0.2
    for nome, tons in CORES_MARCACAO.items():
        for tom in tons:
            d = sum((a - b) ** 2 for a, b in zip(cor, tom)) ** 0.5
            if d < distancia:
                melhor, distancia = nome, d
    if not melhor and tuple(round(c, 2) for c in cor) == (1.0, 1.0, 0.0):
        return "amarelo"  # o amarelo padrão de outros programas
    return melhor


def _texto_marcado(pagina: pymupdf.Page, anotacao) -> str:
    """O texto que fica debaixo de um destaque, sublinhado ou tachado."""
    vertices = anotacao.vertices or []
    partes = []
    for k in range(0, len(vertices) - 3, 4):
        caixa = pymupdf.Quad(vertices[k: k + 4]).rect
        partes.append(pagina.get_textbox(caixa).strip())
    return " ".join(p for p in partes if p)


MANTER_SENHA = object()  # para salvar(): a senha continua como está


def _opcoes_de_gravacao(senha: str | None) -> dict:
    opcoes = {"garbage": 3, "deflate": True}
    if senha:
        opcoes.update(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=senha, owner_pw=senha)
    return opcoes


class ErroDocumento(Exception):
    """Erro com mensagem pronta para mostrar ao usuário."""


class SenhaNecessaria(ErroDocumento):
    """O PDF pede senha para abrir."""


def _abrir_bytes(dados: bytes, senha: str | None = None, nome: str = "") -> pymupdf.Document:
    """Abre um PDF a partir dos bytes, conferindo senha e páginas."""
    try:
        doc = pymupdf.open(stream=dados, filetype="pdf")
    except Exception as erro:  # o MuPDF levanta tipos variados para arquivo inválido
        raise ErroDocumento(tr("{v} não parece ser um PDF válido.").format(v=nome or tr("O arquivo"))) from erro
    if doc.needs_pass:
        if not senha or not doc.authenticate(senha):
            doc.close()
            raise SenhaNecessaria(tr("{v} é protegido por senha.").format(v=nome or tr("Este PDF")))
    if doc.page_count == 0:
        doc.close()
        raise ErroDocumento(tr("{v} não tem páginas.").format(v=nome or 'O PDF'))
    return doc


def _ler_arquivo(caminho: Path) -> bytes:
    try:
        return caminho.read_bytes()
    except OSError as erro:
        raise ErroDocumento(tr("Não consegui ler {name}:\n{erro}").format(name=caminho.name, erro=erro)) from erro


def _blocos_consecutivos(indices: Sequence[int]) -> list[tuple[int, int]]:
    """[2,3,4,8,9] -> [(2,4), (8,9)]: acelera a cópia de páginas vizinhas."""
    blocos: list[tuple[int, int]] = []
    for i in indices:
        if blocos and i == blocos[-1][1] + 1:
            blocos[-1] = (blocos[-1][0], i)
        else:
            blocos.append((i, i))
    return blocos


def gravar_com_seguranca(dados: bytes, destino: Path) -> None:
    """Grava num temporário na mesma pasta e só depois troca pelo arquivo final."""
    destino = Path(destino)
    try:
        fd, temporario = tempfile.mkstemp(prefix=".~salvando-", suffix=".pdf", dir=destino.parent)
    except OSError as erro:
        raise ErroDocumento(tr("Não consegui gravar na pasta {parent}:\n{erro}").format(parent=destino.parent, erro=erro)) from erro
    try:
        with os.fdopen(fd, "wb") as arquivo:
            arquivo.write(dados)
        os.replace(temporario, destino)
    except PermissionError as erro:
        _apagar(temporario)
        raise ErroDocumento(
            tr("Não consegui gravar {name}.\nTalvez ele esteja aberto em outro programa. Feche-o e tente de novo.").format(name=destino.name)
        ) from erro
    except OSError as erro:
        _apagar(temporario)
        raise ErroDocumento(tr("Não consegui gravar {name}:\n{erro}").format(name=destino.name, erro=erro)) from erro


def _apagar(caminho: str) -> None:
    try:
        os.remove(caminho)
    except OSError:
        pass


class Documento:
    """Um PDF aberto, com desfazer/refazer para todas as mudanças."""

    def __init__(self) -> None:
        self.doc: pymupdf.Document | None = None
        self.caminho: Path | None = None
        self.versao = 0  # muda a cada alteração
        # muda quando muda o conteúdo das páginas (não muda quando só os marcadores mudam):
        # a tela e a busca usam para saber o que redesenhar ou ler de novo
        self.versao_paginas = 0
        self._senha: str | None = None
        self._id = 0
        self._id_salvo: int | None = 0
        # (descrição, estado, identificador, só mudou marcadores?)
        self._desfazer: list[tuple[str, bytes, int, bool]] = []
        self._refazer: list[tuple[str, bytes, int, bool]] = []

    # ------------------------------------------------------------------ estado
    @property
    def aberto(self) -> bool:
        return self.doc is not None

    @property
    def num_paginas(self) -> int:
        return self.doc.page_count if self.doc is not None else 0

    @property
    def nome(self) -> str:
        return self.caminho.name if self.caminho else tr("Sem título.pdf")

    @property
    def modificado(self) -> bool:
        return self.aberto and self._id != self._id_salvo

    @property
    def tem_senha(self) -> bool:
        return bool(self._senha)

    @property
    def pode_desfazer(self) -> bool:
        return bool(self._desfazer)

    @property
    def pode_refazer(self) -> bool:
        return bool(self._refazer)

    @property
    def descricao_desfazer(self) -> str:
        return self._desfazer[-1][0] if self._desfazer else ""

    @property
    def descricao_refazer(self) -> str:
        return self._refazer[-1][0] if self._refazer else ""

    def pagina(self, indice: int) -> pymupdf.Page:
        return self.doc[indice]

    # ---------------------------------------------------------- abrir / fechar
    def abrir(self, caminho: str | Path, senha: str | None = None) -> None:
        caminho = Path(caminho)
        doc = _abrir_bytes(_ler_arquivo(caminho), senha, caminho.name)
        self._trocar(doc, caminho, senha, salvo=True)

    def novo_unindo(self, caminhos: Iterable[str | Path]) -> None:
        """Cria um documento novo, ainda sem nome, com as páginas de vários PDFs em ordem."""
        novo = pymupdf.open()
        grupos: list[tuple[str, int, list[Marcador]]] = []
        try:
            for caminho in caminhos:
                caminho = Path(caminho)
                origem = self._abrir_externo(caminho)
                try:
                    inicio = novo.page_count
                    novo.insert_pdf(origem)
                    grupos.append((caminho.stem, inicio, self._marcadores_de(origem)))
                finally:
                    origem.close()
        except Exception:
            novo.close()
            raise
        if novo.page_count == 0:
            novo.close()
            raise ErroDocumento(tr("Nenhuma página para unir."))
        # cada arquivo vira um marcador, com os marcadores que ele já tinha dentro
        lista: list[Marcador] = []
        for nome, inicio, proprios in grupos:
            if inicio < novo.page_count:
                lista.append(Marcador(nome, 1, inicio, (0.0, 0.0)))
                lista.extend(mod_marcadores.com_paginas_deslocadas(proprios, inicio, nivel_extra=1))
        try:
            mod_marcadores.gravar(novo, lista)
        except Exception:  # noqa: BLE001 - sem os marcadores, a união continua valendo
            log.exception("Não foi possível juntar os marcadores dos arquivos")
        self._trocar(novo, None, None, salvo=False)

    @staticmethod
    def _marcadores_de(doc: pymupdf.Document) -> list[Marcador]:
        try:
            return mod_marcadores.ler(doc)
        except Exception:  # noqa: BLE001 - marcadores estragados não impedem de usar as páginas
            log.exception("Marcadores ilegíveis")
            return []

    def fechar(self) -> None:
        if self.doc is not None:
            self.doc.close()
        self.doc = None
        self.caminho = None
        self._senha = None
        self._desfazer.clear()
        self._refazer.clear()
        self._id = self._id_salvo = 0
        self._mudou()

    def _trocar(self, doc, caminho, senha, salvo: bool) -> None:
        if self.doc is not None:
            self.doc.close()
        self.doc = doc
        self.caminho = caminho
        self._senha = senha
        self._desfazer.clear()
        self._refazer.clear()
        self._id = next(_contador_estados)
        self._id_salvo = self._id if salvo else None
        self._mudou()

    def _abrir_externo(self, caminho: Path) -> pymupdf.Document:
        try:
            return _abrir_bytes(_ler_arquivo(caminho), None, caminho.name)
        except SenhaNecessaria as erro:
            raise ErroDocumento(
                tr("{name} é protegido por senha.\nAbra esse arquivo aqui, salve uma cópia e use a cópia.").format(name=caminho.name)
            ) from erro

    # ---------------------------------------------------------------- histórico
    def _estado(self) -> bytes:
        return self.doc.tobytes()

    def _restaurar(self, dados: bytes) -> None:
        doc = _abrir_bytes(dados, self._senha)
        self.doc.close()
        self.doc = doc

    def _mudou(self, paginas: bool = True) -> None:
        self.versao += 1
        if paginas:
            self.versao_paginas += 1

    def _alterar(self, descricao: str, acao: Callable[[], object], so_marcadores: bool = False):
        """Guarda o estado atual, aplica a ação e registra no desfazer.

        Se a ação falhar, o documento volta a ficar como estava.
        """
        if self.doc is None:
            raise ErroDocumento(tr("Nenhum documento aberto."))
        antes = self._estado()
        try:
            resultado = acao()
        except ErroDocumento:
            self._restaurar(antes)
            raise
        except Exception as erro:
            log.exception("Falha em: %s", descricao)
            self._restaurar(antes)
            raise ErroDocumento(tr("Não foi possível concluir: {descricao}.\n{erro}").format(descricao=descricao, erro=erro)) from erro
        self._desfazer.append((descricao, antes, self._id, so_marcadores))
        self._refazer.clear()
        self._podar_historico()
        self._id = next(_contador_estados)
        self._mudou(paginas=not so_marcadores)
        return resultado

    def _podar_historico(self) -> None:
        while len(self._desfazer) > MAX_PASSOS:
            self._desfazer.pop(0)
        while len(self._desfazer) > 1 and sum(len(passo[1]) for passo in self._desfazer) > MAX_BYTES:
            self._desfazer.pop(0)

    def desfazer(self) -> str | None:
        if not self._desfazer:
            return None
        descricao, dados, id_antigo, so_marcadores = self._desfazer.pop()
        self._refazer.append((descricao, self._estado(), self._id, so_marcadores))
        self._restaurar(dados)
        self._id = id_antigo
        self._mudou(paginas=not so_marcadores)
        return descricao

    def refazer(self) -> str | None:
        if not self._refazer:
            return None
        descricao, dados, id_novo, so_marcadores = self._refazer.pop()
        self._desfazer.append((descricao, self._estado(), self._id, so_marcadores))
        self._restaurar(dados)
        self._id = id_novo
        self._mudou(paginas=not so_marcadores)
        return descricao

    # ------------------------------------------------------------- páginas
    def _validar(self, indices: Iterable[int]) -> list[int]:
        lista = sorted({int(i) for i in indices})
        if not lista:
            raise ErroDocumento(tr("Nenhuma página selecionada."))
        if lista[0] < 0 or lista[-1] >= self.num_paginas:
            raise ErroDocumento(tr("Página fora do documento."))
        return lista

    @staticmethod
    def _plural(n: int, singular: str, plural: str) -> str:
        return singular if n == 1 else f"{plural.format(n=n)}"

    def girar(self, indices: Iterable[int], graus: int) -> None:
        lista = self._validar(indices)

        def acao():
            for i in lista:
                pagina = self.doc[i]
                pagina.set_rotation((pagina.rotation + graus) % 360)

        self._alterar(self._plural(len(lista), tr("Girar página"), tr("Girar {n} páginas")), acao)

    def excluir(self, indices: Iterable[int]) -> None:
        lista = self._validar(indices)
        if len(lista) >= self.num_paginas:
            raise ErroDocumento(tr("O PDF precisa ficar com pelo menos uma página."))
        self._alterar(self._plural(len(lista), tr("Excluir página"), tr("Excluir {n} páginas")),
                      lambda: self._excluir_paginas(lista))

    def _excluir_paginas(self, lista: Sequence[int]) -> None:
        """Tira as páginas (sem registrar o desfazer: quem chama registra)."""
        antes = self._marcadores_de(self.doc)
        excluidas = set(lista)
        orfaos = [i for i, m in enumerate(antes) if m.tem_destino and m.pagina in excluidas]
        self.doc.delete_pages(sorted(excluidas))
        if orfaos:
            # marcadores das páginas excluídas saem; os filhos deles sobem um nível
            depois = self._marcadores_de(self.doc)
            if len(depois) == len(antes):
                mod_marcadores.gravar(self.doc, mod_marcadores.remover(depois, orfaos))

    def reordenar(self, nova_ordem: Sequence[int], descricao: str = tr("Reordenar páginas")) -> None:
        ordem = [int(i) for i in nova_ordem]
        if sorted(ordem) != list(range(self.num_paginas)):
            raise ErroDocumento(tr("Ordem de páginas inválida."))
        if ordem == list(range(self.num_paginas)):
            return
        self._alterar(descricao, lambda: self.doc.select(ordem))

    def mover(self, indices: Iterable[int], destino: int) -> list[int]:
        """Move as páginas para antes da posição `destino` (0 = início, num_paginas = fim).

        Devolve as posições que as páginas movidas passam a ocupar.
        """
        lista = self._validar(indices)
        conjunto = set(lista)
        resto = [i for i in range(self.num_paginas) if i not in conjunto]
        posicao = destino - sum(1 for i in lista if i < destino)
        posicao = max(0, min(posicao, len(resto)))
        ordem = resto[:posicao] + lista + resto[posicao:]
        self.reordenar(ordem, self._plural(len(lista), tr("Mover página"), tr("Mover {n} páginas")))
        return list(range(posicao, posicao + len(lista)))

    def inserir_pdf(self, caminho: str | Path, posicao: int | None = None) -> tuple[int, int]:
        """Insere as páginas de outro PDF antes de `posicao` (None = no fim).

        Devolve (posição da primeira página inserida, quantidade de páginas).
        """
        caminho = Path(caminho)
        origem = self._abrir_externo(caminho)
        inicio = self.num_paginas if posicao is None else max(0, min(int(posicao), self.num_paginas))
        quantidade = origem.page_count
        proprios = self._marcadores_de(origem)

        def acao():
            self.doc.insert_pdf(origem, start_at=inicio)
            if proprios:
                # os marcadores do arquivo inserido entram juntos, debaixo do nome dele
                grupo = [Marcador(caminho.stem, 1, inicio, (0.0, 0.0))]
                grupo += mod_marcadores.com_paginas_deslocadas(proprios, inicio, nivel_extra=1)
                atuais = self._marcadores_de(self.doc)
                mod_marcadores.gravar(self.doc, mod_marcadores.inserir_grupo(atuais, grupo))

        try:
            self._alterar(tr("Inserir {nome}").format(nome=caminho.name), acao)
        finally:
            origem.close()
        return inicio, quantidade

    # ------------------------------------------------------------ marcadores
    def marcadores(self) -> list[Marcador]:
        """Marcadores do documento (índice em níveis), em ordem."""
        if self.doc is None:
            return []
        return self._marcadores_de(self.doc)

    def definir_marcadores(self, lista: Sequence[Marcador], descricao: str = tr("Alterar marcadores")) -> None:
        """Troca todos os marcadores pelos da lista (um passo do desfazer)."""
        lista = mod_marcadores.normalizar_niveis(lista)
        for m in lista:
            if m.tem_destino and m.pagina >= self.num_paginas:
                raise ErroDocumento(tr("O marcador “{titulo}” aponta para uma página que não existe.").format(titulo=m.titulo))
        self._alterar(descricao, lambda: mod_marcadores.gravar(self.doc, lista), so_marcadores=True)

    def inserir_sumario(self, posicao: int = 0, titulo: str = tr("Sumário"), trocar: bool = False) -> int:
        """Põe páginas de sumário (com links) antes de `posicao`. Devolve quantas páginas entraram.

        Com `trocar`, as páginas de sumário que já existem saem antes (no mesmo passo do
        desfazer); `posicao` conta as páginas como estão agora, com o sumário antigo.
        """
        from leitor import sumario

        posicao = max(0, min(int(posicao), self.num_paginas))
        antigas = sumario.paginas(self.doc) if trocar else []
        if len(antigas) >= self.num_paginas:
            antigas = []  # o documento é só o sumário: não há o que tirar
        if not any(m.tem_destino and m.pagina not in antigas for m in self.marcadores()):
            raise ErroDocumento(tr("Ainda não há marcadores. Crie alguns ou gere o índice automaticamente."))

        def acao():
            onde = posicao
            if antigas:
                onde -= sum(1 for i in antigas if i < posicao)
                self._excluir_paginas(antigas)
            quantas = sumario.inserir(self.doc, self._marcadores_de(self.doc), onde, titulo)
            # o sumário também ganha um marcador, no lugar certo da ordem
            atuais = self._marcadores_de(self.doc)
            mod_marcadores.gravar(
                self.doc, mod_marcadores.inserir_grupo(atuais, [Marcador(titulo, 1, onde, (0.0, 0.0))])
            )
            return quantas

        return self._alterar(tr("Trocar sumário") if antigas else tr("Inserir sumário"), acao)

    def paginas_de_sumario(self) -> list[int]:
        """Páginas de sumário feitas pelo programa (0 = primeira)."""
        from leitor import sumario

        if self.doc is None:
            return []
        return sumario.paginas(self.doc)

    def e_pagina_de_sumario(self, indice: int) -> bool:
        from leitor import sumario

        try:
            return self.doc is not None and sumario.e_pagina_de_sumario(self.doc, indice)
        except Exception:  # noqa: BLE001 - na dúvida, não é
            log.exception("Falha ao conferir se a página %d é de sumário", indice + 1)
            return False

    def excluir_sumario(self) -> int:
        """Tira as páginas de sumário feitas pelo programa (e o marcador delas). Devolve quantas saíram."""
        paginas = self.paginas_de_sumario()
        if not paginas:
            raise ErroDocumento(tr("Este documento não tem página de sumário feita pelo programa."))
        if len(paginas) >= self.num_paginas:
            raise ErroDocumento(tr("O PDF precisa ficar com pelo menos uma página."))
        self._alterar(tr("Excluir sumário"), lambda: self._excluir_paginas(paginas))
        return len(paginas)

    def _copiar_paginas(self, indices: Sequence[int]) -> pymupdf.Document:
        novo = pymupdf.open()
        for de, ate in _blocos_consecutivos(indices):
            novo.insert_pdf(self.doc, from_page=de, to_page=ate)
        return novo

    def extrair(self, indices: Iterable[int], destino: str | Path) -> Path:
        """Grava as páginas escolhidas num PDF novo. O documento aberto não muda."""
        lista = self._validar(indices)
        destino = Path(destino)
        novo = self._copiar_paginas(lista)
        try:
            gravar_com_seguranca(novo.tobytes(garbage=3, deflate=True), destino)
        finally:
            novo.close()
        return destino

    def separar(self, grupos: Sequence[Sequence[int]], pasta: str | Path, nome_base: str) -> list[Path]:
        """Grava cada grupo de páginas num PDF próprio: '<nome_base> - parte 01.pdf' etc."""
        pasta = Path(pasta)
        grupos = [self._validar(g) for g in grupos]
        digitos = max(2, len(str(len(grupos))))
        arquivos = []
        for numero, grupo in enumerate(grupos, 1):
            destino = pasta / tr("{nome_base} - parte {n}.pdf").format(nome_base=nome_base, n=f"{numero:0{digitos}d}")
            novo = self._copiar_paginas(grupo)
            try:
                gravar_com_seguranca(novo.tobytes(garbage=3, deflate=True), destino)
            finally:
                novo.close()
            arquivos.append(destino)
        return arquivos

    @staticmethod
    def nomes_da_separacao(quantidade: int, pasta: str | Path, nome_base: str) -> list[Path]:
        digitos = max(2, len(str(quantidade)))
        return [Path(pasta) / tr("{nome_base} - parte {n}.pdf").format(nome_base=nome_base, n=f"{n:0{digitos}d}") for n in range(1, quantidade + 1)]

    # ---------------------------------------------------------- anotações
    def destacar(self, indice: int, retangulos: Sequence[pymupdf.Rect]) -> int:
        """Destaca (marca-texto amarelo) as áreas dadas, em coordenadas sem rotação."""
        return self.marcar(indice, retangulos, "destacar", "amarelo")

    def marcar(self, indice: int, retangulos: Sequence[pymupdf.Rect], estilo: str = "destacar",
               cor: str = "amarelo") -> int:
        """Destaca, sublinha ou tacha as áreas dadas (sem rotação), na cor escolhida."""
        if not retangulos:
            raise ErroDocumento(tr("Nada selecionado para marcar."))
        if estilo not in ESTILOS_MARCACAO:
            raise ErroDocumento(tr("Marcação desconhecida: {estilo}").format(estilo=estilo))
        clara, escura = CORES_MARCACAO.get(cor, CORES_MARCACAO["amarelo"])

        def acao():
            pagina = self.doc[indice]  # manter a página viva enquanto mexe na anotação
            if estilo == "destacar":
                anotacao = pagina.add_highlight_annot(list(retangulos))
            elif estilo == "sublinhar":
                anotacao = pagina.add_underline_annot(list(retangulos))
            else:
                anotacao = pagina.add_strikeout_annot(list(retangulos))
            # o marca-texto usa a cor clara; as linhas, a escura (a clara quase não aparece)
            anotacao.set_colors(stroke=clara if estilo == "destacar" else escura)
            anotacao.update()
            return anotacao.xref

        return self._alterar(ESTILOS_MARCACAO[estilo], acao)

    def adicionar_caixa_texto(self, indice: int, retangulo: pymupdf.Rect, texto: str) -> int:
        """Caixa de texto na página. O retângulo (sem rotação) diz onde ela começa e a largura;
        a altura cresce até caber o texto. Num clique (retângulo sem tamanho), a largura também."""
        texto = texto.strip()
        if not texto:
            raise ErroDocumento(tr("A caixa de texto ficou vazia."))

        def acao():
            pagina = self.doc[indice]
            na_tela = pymupdf.Rect(retangulo) * pagina.rotation_matrix  # a página como aparece
            na_tela.normalize()
            caixa = _caixa_para_texto(pagina, na_tela, texto) * pagina.derotation_matrix
            caixa.normalize()
            anotacao = pagina.add_freetext_annot(
                caixa, texto, fontsize=TAMANHO_CAIXA, fontname="helv", text_color=(0, 0, 0),
                fill_color=COR_CAIXA, border_width=0.6,
                rotate=pagina.rotation,
            )
            anotacao.update()
            return anotacao.xref

        return self._alterar(tr("Caixa de texto"), acao)

    def adicionar_nota(self, indice: int, ponto: pymupdf.Point, texto: str) -> int:
        """Põe um ícone de nota com o texto dado. O ponto é o centro do ícone (sem rotação)."""

        def acao():
            pagina = self.doc[indice]
            # O PyMuPDF põe o canto superior esquerdo do ícone (16x16) no ponto, contado
            # na página como aparece na tela (girada). Por isso a conta é feita na tela.
            centro_tela = pymupdf.Point(ponto) * pagina.rotation_matrix
            canto = pymupdf.Point(centro_tela.x - 8, centro_tela.y - 8) * pagina.derotation_matrix
            anotacao = pagina.add_text_annot(canto, texto, icon="Comment")
            anotacao.update()
            return anotacao.xref

        return self._alterar(tr("Adicionar nota"), acao)

    def editar_nota(self, indice: int, xref: int, texto: str) -> None:
        """Muda o texto de uma nota ou de uma caixa de texto (a caixa cresce se precisar)."""

        def acao():
            pagina = self.doc[indice]
            anotacao = self._anotacao(pagina, xref)
            caixa = anotacao.type[1] == "FreeText"
            if caixa:
                na_tela = pymupdf.Rect(anotacao.rect) * pagina.rotation_matrix
                na_tela.normalize()
                nova = _caixa_para_texto(pagina, na_tela, texto.strip()) * pagina.derotation_matrix
                nova.normalize()
                anotacao.set_rect(nova)
            anotacao.set_info(content=texto.strip() if caixa else texto)
            anotacao.update()

        self._alterar(tr("Editar texto"), acao)

    def excluir_anotacao(self, indice: int, xref: int) -> None:
        def acao():
            pagina = self.doc[indice]
            pagina.delete_annot(self._anotacao(pagina, xref))

        self._alterar(tr("Excluir anotação"), acao)

    @staticmethod
    def _anotacao(pagina: pymupdf.Page, xref: int):
        for anotacao in pagina.annots():
            if anotacao.xref == xref:
                return anotacao
        raise ErroDocumento(tr("Anotação não encontrada."))

    def anotacoes(self, indice: int) -> list[dict]:
        """Lista as anotações da página: xref, tipo, retângulo (sem rotação) e texto."""
        lista = []
        pagina = self.doc[indice]
        for anotacao in pagina.annots():
            lista.append(
                {
                    "xref": anotacao.xref,
                    "tipo": anotacao.type[1],
                    "rect": pymupdf.Rect(anotacao.rect),
                    "texto": anotacao.info.get("content", "") or "",
                }
            )
        return lista

    def resumo_anotacoes(self) -> list[dict]:
        """Todas as anotações, na ordem das páginas e de cima para baixo.

        Cada uma: pagina, xref, tipo (nome no PDF), nome (em português), cor (nome ou ""),
        texto (o texto marcado, ou o escrito na nota/caixa) e rect (sem rotação).
        """
        saida = []
        if self.doc is None:
            return saida
        for indice in range(self.doc.page_count):
            if self.doc.xref_get_key(self.doc.page_xref(indice), "Annots")[0] == "null":
                continue  # sem anotações: nem abre a página
            pagina = self.doc[indice]
            da_pagina = []
            for anotacao in pagina.annots():
                tipo = anotacao.type[1]
                if tipo in ("Popup", "Widget", "Link"):
                    continue
                texto = anotacao.info.get("content", "") or ""
                try:
                    if tipo in _MARCAS_DE_TEXTO:
                        texto = _texto_marcado(pagina, anotacao) or texto
                    elif tipo == "Redact":  # o que a tarja vai apagar
                        texto = pagina.get_textbox(anotacao.rect).strip() or texto
                except Exception:  # noqa: BLE001 - sem o texto, a anotação ainda aparece
                    log.exception("Falha ao ler o texto marcado (página %d)", indice + 1)
                na_tela = pymupdf.Rect(anotacao.rect) * pagina.rotation_matrix
                na_tela.normalize()
                da_pagina.append((na_tela.y0, na_tela.x0, {
                    "pagina": indice, "xref": anotacao.xref, "tipo": tipo,
                    "nome": NOMES_ANOTACAO.get(tipo, tipo),
                    "cor": _nome_da_cor((anotacao.colors or {}).get("stroke")) if tipo in _MARCAS_DE_TEXTO else "",
                    "texto": " ".join(texto.split()), "rect": pymupdf.Rect(anotacao.rect),
                }))
            saida.extend(item for _y, _x, item in sorted(da_pagina, key=lambda t: (round(t[0]), t[1])))
        return saida

    def links(self, indice: int) -> list:
        """Links da página (veja leitor/links.py): onde ficam e para onde levam."""
        from leitor import links as mod_links

        try:
            return mod_links.ler(self.doc, indice)
        except Exception:  # noqa: BLE001 - um link estragado não pode atrapalhar a leitura
            log.exception("Falha ao ler os links da página %d", indice + 1)
            return []

    # -------------------------------------------------------- texto e busca
    def palavras(self, indice: int) -> list[tuple]:
        """Palavras da página na ordem de leitura: (x0, y0, x1, y1, palavra, bloco, linha, n)."""
        palavras = self.doc[indice].get_text("words")
        return sorted(palavras, key=lambda p: (p[5], p[6], p[7]))

    def buscar(self, termo: str) -> list[tuple[int, pymupdf.Rect]]:
        """Procura o termo (sem diferenciar maiúsculas) em todas as páginas."""
        termo = termo.strip()
        if not termo:
            return []
        resultados = []
        for i in range(self.num_paginas):
            for retangulo in self.doc[i].search_for(termo):
                resultados.append((i, pymupdf.Rect(retangulo)))
        return resultados

    # ------------------------------------------------------------------ OCR
    def copia_para_ocr(self, indices: Iterable[int]) -> tuple[bytes, list[int]]:
        """Cópia só das páginas pedidas, para ler em segundo plano.

        A cópia não tem senha (fica só na memória). Devolve os bytes do PDF e a
        lista de páginas copiadas, na ordem em que estão na cópia.
        """
        lista = self._validar(indices)
        novo = self._copiar_paginas(lista)
        try:
            return novo.tobytes(), lista
        finally:
            novo.close()

    def copia_para_busca(self) -> bytes:
        """Cópia do documento inteiro, para preparar a busca em segundo plano.

        Sem senha, é a gravação direta do PDF (rápida). Com senha, as páginas são
        copiadas para um PDF novo sem senha, que fica só na memória.
        """
        if self.doc is None:
            raise ErroDocumento(tr("Nenhum documento aberto."))
        if self._senha or self.doc.is_encrypted or self.doc.needs_pass:
            return self.copia_para_ocr(range(self.num_paginas))[0]
        return self.doc.tobytes()

    def xref_pagina(self, indice: int) -> int:
        """Número interno da página no PDF: não muda quando as páginas mudam de ordem."""
        return self.doc.page_xref(indice)

    def tem_texto(self, indice: int) -> bool:
        """A página já tem texto de verdade (não é só imagem)?"""
        return len(self.doc[indice].get_text("text").strip()) >= 20

    def tornar_pesquisavel(self, resultados: dict) -> int:
        """Põe o texto reconhecido como camada invisível nas páginas dadas.

        `resultados` é {índice da página: ResultadoPagina}. É uma operação só
        (um Ctrl+Z desfaz tudo). Devolve quantas palavras foram inseridas.
        """
        from leitor.ocr.camada_texto import inserir_camada  # o OCR é uma parte opcional

        paginas = self._validar(resultados.keys())

        def acao():
            total = 0
            for i in paginas:
                total += inserir_camada(self.doc[i], resultados[i])
            return total

        return self._alterar(
            self._plural(len(paginas), tr("Tornar página pesquisável"), tr("Tornar {n} páginas pesquisáveis")), acao
        )

    # ------------------------------------------------------------- formulário
    @property
    def tem_formulario(self) -> bool:
        from leitor import formulario

        return self.doc is not None and formulario.tem_campos(self.doc)

    def campos(self, indice: int) -> list:
        """Os campos de formulário da página (veja leitor/formulario.py)."""
        from leitor import formulario

        return formulario.campos(self.doc[indice])

    def preencher_campo(self, indice: int, xref: int, valor: object) -> bool:
        """Põe o valor no campo (Ctrl+Z desfaz). Devolve False se nada mudou."""
        from leitor import formulario

        pagina = self.doc[indice]
        campo = next((c for c in formulario.campos(pagina) if c.xref == xref), None)
        if campo is None:
            raise ErroDocumento(tr("Campo não encontrado."))
        if campo.tipo in (formulario.MARCAR, formulario.OPCAO):
            if bool(valor) == campo.valor:
                return False
        elif ("" if valor is None else str(valor)) == campo.valor:
            return False
        rotulo = campo.rotulo if len(campo.rotulo) <= 40 else campo.rotulo[:40].rstrip() + "…"

        def acao():
            try:
                return formulario.preencher(self.doc[indice], xref, valor)
            except formulario.ErroFormulario as erro:
                raise ErroDocumento(str(erro)) from erro

        return self._alterar(tr("Preencher “{rotulo}”").format(rotulo=rotulo) if rotulo else tr("Preencher campo"), acao)

    def limpar_formulario(self) -> int:
        from leitor import formulario

        def acao():
            try:
                return formulario.limpar(self.doc)
            except formulario.ErroFormulario as erro:
                raise ErroDocumento(str(erro)) from erro

        return self._alterar(tr("Limpar o formulário"), acao)

    def fixar_formulario(self) -> int:
        from leitor import formulario

        def acao():
            try:
                return formulario.fixar(self.doc)
            except formulario.ErroFormulario as erro:
                raise ErroDocumento(str(erro)) from erro

        return self._alterar(tr("Fixar as respostas do formulário"), acao)

    # ----------------------------------------------------------------- salvar
    def salvar(self, caminho: str | Path | None = None, senha: object = MANTER_SENHA) -> Path:
        """Salva no arquivo atual ou no caminho dado.

        PDF com senha continua com a mesma senha. `senha` troca a senha (texto) ou tira a
        senha (None); a proteção é AES-256, a mais forte do formato PDF.
        """
        destino = Path(caminho) if caminho else self.caminho
        if destino is None:
            raise ErroDocumento(tr("Escolha onde salvar o arquivo."))
        nova_senha = self._senha if senha is MANTER_SENHA else senha
        if nova_senha is not None and (not isinstance(nova_senha, str) or not nova_senha):
            raise ErroDocumento(tr("A senha não pode ficar vazia."))
        try:
            dados = self.doc.tobytes(**_opcoes_de_gravacao(nova_senha))
        except Exception as erro:
            log.exception("Falha ao gerar o PDF para salvar")
            raise ErroDocumento(tr("Não consegui preparar o arquivo para salvar:\n{erro}").format(erro=erro)) from erro
        gravar_com_seguranca(dados, destino)
        # Reabre a partir do que foi gravado: a memória fica igual ao arquivo salvo.
        self._senha = nova_senha
        self._restaurar(dados)
        self.caminho = destino
        self._id_salvo = self._id
        self._mudou()
        return destino

    # --------------------------------------------------------------- segurança
    def analise_de_seguranca(self):
        """O que o arquivo leva de arriscado (veja leitor/seguranca.py)."""
        from leitor import seguranca

        if self.doc is None:
            return seguranca.Analise()
        return seguranca.analisar(self.doc)

    def copia_limpa(self, opcoes) -> tuple[bytes, list[str]]:
        """Bytes de uma cópia limpa para enviar (o documento aberto não muda) e o que foi tirado."""
        from leitor import seguranca

        if self.doc is None:
            raise ErroDocumento(tr("Nenhum documento aberto."))
        try:
            copia = pymupdf.open(stream=self.doc.tobytes(garbage=1), filetype="pdf")
            feito = seguranca.limpar(copia, opcoes)
            opcoes_gravacao = _opcoes_de_gravacao(self._senha)
            opcoes_gravacao.update(garbage=4, clean=True)
            dados = copia.tobytes(**opcoes_gravacao)
        except Exception as erro:
            log.exception("Falha ao fazer a cópia limpa")
            raise ErroDocumento(tr("Não consegui fazer a cópia limpa:\n{erro}").format(erro=erro)) from erro
        if self._senha:
            feito.append(tr("a cópia continua com a mesma senha deste documento"))
        return dados, feito

    def copia_menor(self, nivel: str) -> tuple[bytes, int, int]:
        """Bytes de uma cópia menor (o documento aberto não muda), o tamanho de antes e o de depois."""
        from leitor import exportar

        if self.doc is None:
            raise ErroDocumento(tr("Nenhum documento aberto."))
        if nivel not in exportar.NIVEIS:
            raise ErroDocumento(tr("Nível desconhecido: {nivel}").format(nivel=nivel))
        try:
            if self.caminho is not None and not self.modificado and Path(self.caminho).exists():
                antes = Path(self.caminho).stat().st_size
            else:
                antes = len(self.doc.tobytes(**_opcoes_de_gravacao(self._senha)))
            copia = pymupdf.open(stream=self.doc.tobytes(garbage=1), filetype="pdf")
            exportar.diminuir(copia, nivel)
            opcoes = _opcoes_de_gravacao(self._senha)
            opcoes.update(garbage=4, clean=True, deflate_images=True, deflate_fonts=True, use_objstms=1)
            dados = copia.tobytes(**opcoes)
        except Exception as erro:
            log.exception("Falha ao diminuir o PDF")
            raise ErroDocumento(tr("Não consegui diminuir o arquivo:\n{erro}").format(erro=erro)) from erro
        return dados, antes, len(dados)

    def tarjas_pendentes(self) -> int:
        from leitor import seguranca

        return seguranca.tarjas_pendentes(self.doc) if self.doc is not None else 0

    def tarjar(self, ocorrencias: Sequence[tuple[int, Sequence[pymupdf.Rect]]]) -> int:
        """Marca tarjas (ainda não aplicadas): uma lista de (página, retângulos sem rotação)."""
        from leitor import seguranca

        ocorrencias = [(i, list(r)) for i, r in ocorrencias if r]
        if not ocorrencias:
            raise ErroDocumento(tr("Nada escolhido para tarjar."))

        def acao():
            total = 0
            for indice, retangulos in ocorrencias:
                total += seguranca.marcar_tarja(self.doc[indice], retangulos)
            return total

        return self._alterar(self._plural(len(ocorrencias), tr("Marcar tarja"), tr("Marcar {n} tarjas")), acao)

    def aplicar_tarjas(self) -> int:
        """Aplica as tarjas: o que está debaixo delas some de verdade (Ctrl+Z desfaz até salvar)."""
        from leitor import seguranca

        if not self.tarjas_pendentes():
            raise ErroDocumento(tr("Não há tarjas marcadas para aplicar."))
        return self._alterar(tr("Aplicar tarjas"), lambda: seguranca.aplicar_tarjas(self.doc))
