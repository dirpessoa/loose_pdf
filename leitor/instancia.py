"""Uma janela só: abrir um PDF com o programa já aberto manda o arquivo para ela (numa aba nova).

Funciona por um canal local do Qt (no Windows, um "pipe" com nome), que só o
mesmo usuário do computador consegue usar. A mensagem é só uma lista de
caminhos de arquivo; a janela que recebe confere que cada um existe e é um PDF
antes de abrir (do mesmo jeito que ao arrastar um arquivo para a janela).
"""
from __future__ import annotations

import getpass
import hashlib
import json
import logging
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from leitor import IDENTIFICADOR

log = logging.getLogger(__name__)

MAX_MENSAGEM = 256 * 1024  # bytes: muito mais que qualquer lista de caminhos


def nome_do_canal() -> str:
    try:
        usuario = getpass.getuser()
    except Exception:  # noqa: BLE001
        usuario = "usuario"
    return f"{IDENTIFICADOR}-" + hashlib.sha256(usuario.encode("utf-8")).hexdigest()[:16]


def caminhos_validos(lista) -> list[str]:
    """Só caminhos de arquivos PDF que existem (o resto é ignorado)."""
    saida = []
    if not isinstance(lista, list):
        return saida
    for item in lista[:100]:
        if not isinstance(item, str) or len(item) > 4000:
            continue
        caminho = Path(item)
        try:
            if caminho.suffix.lower() == ".pdf" and caminho.is_file():
                saida.append(str(caminho.resolve()))
        except OSError:
            continue
    return saida


def enviar_para_janela_aberta(arquivos: list[str], nome: str | None = None, espera_ms: int = 800) -> bool:
    """Se o programa já está aberto, manda os arquivos para ele e devolve True."""
    import sys

    if sys.platform == "win32":
        try:  # deixa a janela aberta vir para a frente (quem pediu foi a pessoa, com um clique)
            import ctypes

            ctypes.windll.user32.AllowSetForegroundWindow(-1)
        except Exception:  # noqa: BLE001
            pass
    socket = QLocalSocket()
    socket.connectToServer(nome or nome_do_canal())
    if not socket.waitForConnected(espera_ms):
        return False
    absolutos = []
    for arquivo in arquivos:
        try:
            absolutos.append(str(Path(arquivo).resolve()))
        except OSError:
            continue
    socket.write(json.dumps(absolutos).encode("utf-8") + b"\n")
    socket.waitForBytesWritten(2000)
    recebido = socket.waitForReadyRead(5000) and bytes(socket.readAll()).startswith(b"OK")
    socket.disconnectFromServer()
    return bool(recebido)


class Canal(QObject):
    """Escuta os pedidos de outros "abrir" (um duplo clique num PDF, o atalho de novo...)."""

    def __init__(self, ao_receber: Callable[[list[str]], None], nome: str | None = None, parent=None) -> None:
        super().__init__(parent)
        self._ao_receber = ao_receber
        self.servidor = QLocalServer(self)
        self.servidor.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)  # só este usuário
        self.servidor.newConnection.connect(self._nova_conexao)
        nome = nome or nome_do_canal()
        if not self.servidor.listen(nome):
            QLocalServer.removeServer(nome)  # sobra de um programa que fechou de repente (Linux/macOS)
            if not self.servidor.listen(nome):
                log.warning("Não consegui abrir o canal da janela única: %s", self.servidor.errorString())

    def _nova_conexao(self) -> None:
        while self.servidor.hasPendingConnections():
            socket = self.servidor.nextPendingConnection()
            dados = bytearray()

            def ler(socket=socket, dados=dados) -> None:
                dados.extend(bytes(socket.readAll()))
                if len(dados) > MAX_MENSAGEM:
                    socket.abort()
                    return
                if b"\n" not in dados:
                    return
                try:
                    lista = json.loads(bytes(dados).split(b"\n", 1)[0].decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    lista = []
                socket.write(b"OK\n")
                socket.flush()
                socket.disconnectFromServer()
                self._ao_receber(caminhos_validos(lista))

            socket.readyRead.connect(ler)
            socket.disconnected.connect(socket.deleteLater)
            if socket.bytesAvailable():
                ler()
