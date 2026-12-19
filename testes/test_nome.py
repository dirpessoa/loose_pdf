"""Troca de nome (Super PDFReader -> Loose PDF): as preferências vêm do nome antigo, uma vez só."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QByteArray, QSettings  # noqa: E402

from leitor import IDENTIFICADOR, NOME  # noqa: E402
from leitor.app import migrar_preferencias  # noqa: E402


def test_nome_novo():
    assert NOME == "Loose PDF" and IDENTIFICADOR == "LoosePDF"


def test_preferencias_vem_do_nome_antigo(tmp_path):
    antigas = QSettings(str(tmp_path / "antigas.ini"), QSettings.Format.IniFormat)
    novas = QSettings(str(tmp_path / "novas.ini"), QSettings.Format.IniFormat)
    antigas.setValue("voz/taxa", 2)
    antigas.setValue("marcacao/cor", "verde")
    antigas.setValue("janela/estado", QByteArray(b"\x00\x01binario"))
    antigas.setValue("recentes", ["a.pdf", "b.pdf"])
    antigas.sync()
    novas.setValue("ocr/usar_placa", False)  # já gravado no nome novo: não é trocado
    antigas.setValue("ocr/usar_placa", True)
    assert migrar_preferencias(novas, antigas) == 4
    assert novas.value("voz/taxa", type=int) == 2 and novas.value("marcacao/cor") == "verde"
    assert novas.value("janela/estado") == QByteArray(b"\x00\x01binario")
    assert novas.value("recentes") == ["a.pdf", "b.pdf"]
    assert novas.value("ocr/usar_placa", type=bool) is False
    # uma vez só: o que mudar depois no nome antigo não volta
    antigas.setValue("voz/taxa", 5)
    assert migrar_preferencias(novas, antigas) == 0 and novas.value("voz/taxa", type=int) == 2


def test_sem_nome_antigo(tmp_path):
    antigas = QSettings(str(tmp_path / "vazio.ini"), QSettings.Format.IniFormat)
    novas = QSettings(str(tmp_path / "novas.ini"), QSettings.Format.IniFormat)
    assert migrar_preferencias(novas, antigas) == 0
    assert novas.value("geral/preferencias_do_nome_antigo", type=bool) is True
