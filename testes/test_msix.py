"""Pacote da Microsoft Store: o manifesto, os ícones e onde o programa grava quando roda pela loja."""

import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image

from leitor import locais

RAIZ = Path(__file__).resolve().parent.parent
MSIX = RAIZ / "empacotar" / "msix"
NS = {
    "m": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
    "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
    "uap10": "http://schemas.microsoft.com/appx/manifest/uap/windows10/10",
}


def _manifesto():
    texto = (MSIX / "AppxManifest.xml").read_text(encoding="utf-8").replace("{VERSAO}", "0.13.0.0")
    return ET.fromstring(texto)


def test_identidade_reservada_na_loja():
    identidade = _manifesto().find("m:Identity", NS)
    assert identidade.get("Name") == "PersonaApps.LoosePDF"
    assert identidade.get("Publisher") == "CN=790B3B65-9800-4954-8A35-CAE01EBACE53"
    assert identidade.get("ProcessorArchitecture") == "x64"
    assert _manifesto().find("m:Properties/m:DisplayName", NS).text == "LoosePDF"


def test_dois_aplicativos_com_o_python_do_pacote():
    apps = _manifesto().findall("m:Applications/m:Application", NS)
    assert [a.get("Id") for a in apps] == ["LoosePDF", "Compilador"]
    parametros = [a.get(f"{{{NS['uap10']}}}Parameters") for a in apps]
    assert parametros == ["-B -m leitor", "-B -m leitor.abrir_compilador"]
    for a in apps:
        assert a.get("Executable") == "python\\pythonw.exe"
    # os módulos chamados existem
    assert (RAIZ / "leitor" / "__main__.py").is_file()
    assert (RAIZ / "leitor" / "abrir_compilador.py").is_file()


def test_abrir_com_pdf():
    tipos = _manifesto().findall(".//uap:FileTypeAssociation/uap:SupportedFileTypes/uap:FileType", NS)
    assert [t.text for t in tipos] == [".pdf"]


def test_icones_do_manifesto_existem_no_tamanho_certo():
    raiz = _manifesto()
    caminhos = {raiz.find("m:Properties/m:Logo", NS).text}
    for v in raiz.iter(f"{{{NS['uap']}}}VisualElements"):
        caminhos |= {v.get("Square150x150Logo"), v.get("Square44x44Logo")}
    for t in raiz.iter(f"{{{NS['uap']}}}DefaultTile"):
        caminhos.add(t.get("Wide310x150Logo"))
    esperado = {"StoreLogo.png": (50, 50), "Square150x150Logo.png": (150, 150), "Square44x44Logo.png": (44, 44),
                "Wide310x150Logo.png": (310, 150)}
    for caminho in caminhos:
        arquivo = MSIX / caminho.replace("\\", "/")
        assert arquivo.is_file(), caminho
        assert Image.open(arquivo).size == esperado[arquivo.name]


def test_fora_do_pacote_da_loja_os_registros_ficam_na_pasta_do_programa():
    assert locais.pacote_msix() is False  # aqui (testes) nunca é o pacote da loja
    assert locais.pasta_de_logs() == RAIZ / "logs"
    assert locais.pasta_de_dados().name == "LoosePDF"


def test_no_pacote_da_loja_os_registros_vao_para_a_pasta_de_dados(monkeypatch):
    monkeypatch.setattr(locais, "pacote_msix", lambda: True)
    assert locais.pasta_de_logs() == locais.pasta_de_dados() / "logs"
