"""Ponto de partida: cria a aplicação, a janela e trata erros inesperados."""

from __future__ import annotations

import logging
import os
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QSettings, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from leitor import IDENTIFICADOR, IDENTIFICADOR_ANTIGO, NOME, __version__, registro
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger("leitor")


def _preparar_qt() -> None:
    """Faz o Qt usar só os próprios plugins (os do PySide6).

    O Anaconda deixa um arquivo qt.conf na pasta do python.exe que aponta para o
    Qt 5 dele. Sem este ajuste, o Qt 6 do programa pode tentar carregar esses
    plugins antigos e não abrir a janela.
    """
    if sys.platform != "win32":
        return
    import PySide6

    pasta = Path(PySide6.__file__).resolve().parent
    for plugins in (pasta / "plugins", pasta / "Qt" / "plugins"):
        if (plugins / "platforms").is_dir():
            os.environ["QT_PLUGIN_PATH"] = str(plugins)
            os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(plugins / "platforms")
            QCoreApplication.setLibraryPaths([str(plugins)])
            log.info("Plugins do Qt: %s", plugins)
            return


def _identificar_no_windows() -> None:
    """Faz a barra de tarefas do Windows mostrar o ícone do programa (e não o do Python)."""
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(IDENTIFICADOR)
        except Exception:
            pass


MARCA_MIGRACAO = "geral/preferencias_do_nome_antigo"


def migrar_preferencias(novas: QSettings | None = None, antigas: QSettings | None = None) -> int:
    """Até a versão 0.5 o programa se chamava Super PDFReader: na primeira vez com o nome novo, traz as
    preferências do nome antigo (onde parou em cada arquivo, cores, voz...). Devolve quantas trouxe.

    Só uma vez, e sem passar por cima do que já foi gravado no nome novo."""
    novas = novas if novas is not None else QSettings(IDENTIFICADOR, IDENTIFICADOR)
    if novas.value(MARCA_MIGRACAO, False, type=bool):
        return 0
    antigas = antigas if antigas is not None else QSettings(IDENTIFICADOR_ANTIGO, IDENTIFICADOR_ANTIGO)
    antigas.setFallbacksEnabled(False)
    trazidas = 0
    for chave in antigas.allKeys():
        if not novas.contains(chave):
            novas.setValue(chave, antigas.value(chave))
            trazidas += 1
    novas.setValue(MARCA_MIGRACAO, True)
    novas.sync()
    if trazidas:
        log.info("Preferências trazidas do nome antigo: %d", trazidas)
    return trazidas


def _erro_inesperado(tipo, valor, rastro) -> None:
    log.error("Erro inesperado:\n%s", "".join(traceback.format_exception(tipo, valor, rastro)))
    try:
        QMessageBox.critical(
            None,
            NOME,
            tr("Aconteceu um erro inesperado. O programa vai tentar continuar.\n\n{valor}\n\nOs detalhes ficaram em {arquivo}.").format(valor=valor, arquivo=registro.ARQUIVO_LOG),
        )
    except Exception:
        pass


def arquivos_pedidos(argumentos: list[str]) -> list[str]:
    """Os arquivos que vieram na linha de comando (duplo clique num PDF, "Abrir com").

    Fica só o que é arquivo de verdade: pelo pacote da loja o Windows pode repetir os parâmetros do
    aplicativo ("-B -m leitor") antes do caminho, e "leitor" não é um PDF."""
    arquivos = []
    for argumento in argumentos:
        if argumento.startswith("-"):
            continue
        if os.path.isfile(argumento):
            arquivos.append(argumento)
        else:
            log.info("Argumento ignorado (não é um arquivo): %s", argumento)
    return arquivos


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    registro.configurar()
    log.info("Iniciando %s %s (Python %s em %s)", NOME, __version__, sys.version.split()[0], sys.base_prefix)
    _identificar_no_windows()
    _preparar_qt()

    app = QApplication(argv)
    app.setApplicationName(NOME)
    app.setOrganizationName(IDENTIFICADOR)
    from leitor import idioma

    idioma.iniciar(app)  # antes de carregar as janelas: os textos delas saem no idioma escolhido
    diagnostico = "--diagnostico" in argv
    arquivos = arquivos_pedidos(argv[1:])

    try:
        from leitor import instancia
    except ImportError:  # sem o módulo de rede local do Qt: cada "abrir" abre uma janela
        log.exception("Janela única indisponível")
        instancia = None

    if instancia is not None and not diagnostico and instancia.enviar_para_janela_aberta(arquivos):
        log.info("O programa já estava aberto: %d arquivo(s) enviado(s) para a janela aberta", len(arquivos))
        return 0

    from leitor.icone import icone
    from leitor.janela import Janela

    try:
        migrar_preferencias()
    except Exception:  # noqa: BLE001 - sem as preferências antigas, o programa abre com as de fábrica
        log.exception("Não foi possível trazer as preferências do nome antigo")

    app.setWindowIcon(icone())
    sys.excepthook = _erro_inesperado
    janela = Janela()
    janela.show()
    if instancia is not None and not diagnostico:
        janela.canal = instancia.Canal(janela.receber_arquivos, parent=janela)
    if diagnostico:
        log.info("Diagnóstico: janela aberta")
        print("JANELA ABERTA OK", flush=True)
        QTimer.singleShot(2500, app.quit)
    if arquivos:
        QTimer.singleShot(0, lambda: janela.receber_arquivos(arquivos))
    return app.exec()
