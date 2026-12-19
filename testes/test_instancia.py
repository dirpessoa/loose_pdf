"""Janela única: um segundo "abrir" manda os arquivos para a janela que já está aberta."""
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from leitor import instancia  # noqa: E402


def _app():
    from PySide6.QtCore import QCoreApplication

    return QCoreApplication.instance() or QCoreApplication([])


def test_so_aceita_pdfs_que_existem(tmp_path):
    pdf = tmp_path / "a.pdf"
    _salvar(pdf)
    (tmp_path / "b.txt").write_text("x")
    assert instancia.caminhos_validos([str(pdf), str(tmp_path / "b.txt"), str(tmp_path / "c.pdf"), 5, None]) == [
        str(pdf.resolve())]
    assert instancia.caminhos_validos("não é lista") == []


def _salvar(caminho: Path) -> None:
    doc = pymupdf.open()
    doc.new_page()
    doc.save(caminho)


def test_manda_os_arquivos_para_a_janela_aberta(tmp_path):
    app = _app()
    pdf = tmp_path / "relatório.pdf"
    _salvar(pdf)
    nome = "teste-" + uuid.uuid4().hex[:8]
    recebidos: list[list[str]] = []
    canal = instancia.Canal(recebidos.append, nome=nome)
    # o outro "abrir" é outro programa (outro processo), como num duplo clique num PDF
    codigo = (
        "import sys; sys.path.insert(0, sys.argv[1]);"
        "from PySide6.QtCore import QCoreApplication; app = QCoreApplication([]);"
        "from leitor import instancia;"
        "print(instancia.enviar_para_janela_aberta(sys.argv[3:], nome=sys.argv[2]))"
    )
    raiz = str(Path(__file__).resolve().parents[1])
    outro = subprocess.Popen([sys.executable, "-c", codigo, raiz, nome, str(pdf), "inexistente.pdf"],
                             stdout=subprocess.PIPE, text=True)
    inicio = time.time()
    while outro.poll() is None and time.time() - inicio < 20:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    assert outro.stdout.read().strip() == "True"
    assert recebidos == [[str(pdf.resolve())]]
    canal.servidor.close()


def test_sem_janela_aberta_devolve_falso():
    _app()
    assert instancia.enviar_para_janela_aberta([], nome="ninguem-" + uuid.uuid4().hex[:8], espera_ms=200) is False
