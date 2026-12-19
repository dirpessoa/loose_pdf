"""Segurança: análise de riscos, cópia limpa, senha e tarjas."""
import sys
from pathlib import Path

import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from leitor import seguranca  # noqa: E402
from leitor.documento import Documento, ErroDocumento  # noqa: E402

TEXTO = "Contrato de Maria Souza, CPF 123.456.789-09, e-mail maria@exemplo.com.br"


def _pdf_arriscado(caminho: Path) -> Path:
    doc = pymupdf.open()
    for _ in range(2):
        doc.new_page(width=595, height=842)
    doc[0].insert_text((60, 100), TEXTO, fontsize=11)
    doc[0].insert_text((60, 140), "Texto escondido", fontsize=11, render_mode=3)  # invisível
    doc[1].insert_text((60, 100), "Segunda página, CPF 987.654.321-00", fontsize=11)
    doc.set_metadata({"author": "Fulano de Tal", "title": "Documento interno", "creator": "Programa X"})
    doc.embfile_add("planilha.xlsx", b"dados secretos")
    doc.xref_set_key(doc.pdf_catalog(), "OpenAction", "<</S/JavaScript/JS(app.alert\\(1\\))>>")
    doc[0].insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(60, 200, 200, 220), "uri": "https://exemplo.com"})
    doc[0].insert_link({"kind": pymupdf.LINK_LAUNCH, "from": pymupdf.Rect(60, 230, 200, 250), "file": "calc.exe"})
    doc[0].insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(60, 260, 200, 280), "page": 1})
    pagina = doc[0]  # a página precisa ficar viva enquanto mexe nas anotações
    nota = pagina.add_text_annot((300, 300), "minha anotação pessoal")
    nota.update()
    destaque = pagina.add_highlight_annot(pagina.search_for("Maria Souza")[0])
    destaque.update()
    doc.save(caminho)
    return caminho


def test_analise_acha_o_que_e_arriscado(tmp_path):
    analise = seguranca.analisar(pymupdf.open(_pdf_arriscado(tmp_path / "a.pdf")))
    assert {"javascript", "abrir_sozinho", "programa"} <= set(analise.achados)
    assert analise.anexos == 1 and analise.tem_risco
    limpo = pymupdf.open()
    limpo.new_page().insert_text((50, 50), "nada de mais")
    assert not seguranca.analisar(limpo).tem_risco


def test_copia_limpa_tira_o_escondido_e_mantem_o_documento_aberto(tmp_path):
    d = Documento()
    d.abrir(_pdf_arriscado(tmp_path / "a.pdf"))
    opcoes = seguranca.OpcoesLimpeza(anotacoes=True)
    dados, feito = d.copia_limpa(opcoes)
    copia = pymupdf.open(stream=dados, filetype="pdf")
    assert not seguranca.analisar(copia).tem_risco
    assert not copia.metadata.get("author") and not copia.metadata.get("title")
    assert copia.embfile_count() == 0
    tipos = [l["kind"] for l in copia[0].get_links()]
    assert tipos == [pymupdf.LINK_GOTO]  # só o link interno ficou
    assert list(copia[0].annots()) == []
    assert "Texto escondido" in copia[0].get_text()  # texto invisível só sai se pedir
    assert any("anotação" in f for f in feito) and any("autor" in f for f in feito)
    # o documento aberto não mudou
    assert d.analise_de_seguranca().tem_risco and len(d.resumo_anotacoes()) == 2 and not d.modificado


def test_copia_limpa_sem_apagar_anotacoes_e_tirando_texto_invisivel(tmp_path):
    d = Documento()
    d.abrir(_pdf_arriscado(tmp_path / "a.pdf"))
    dados, _ = d.copia_limpa(seguranca.OpcoesLimpeza(anotacoes=False, texto_invisivel=True))
    copia = pymupdf.open(stream=dados, filetype="pdf")
    assert len(list(copia[0].annots())) == 2
    assert "Texto escondido" not in copia[0].get_text() and "Maria Souza" in copia[0].get_text()


def test_salvar_com_senha_e_tirar_a_senha(tmp_path):
    d = Documento()
    d.abrir(_pdf_arriscado(tmp_path / "a.pdf"))
    protegido = d.salvar(tmp_path / "protegido.pdf", "Segredo#2026")
    teste = pymupdf.open(protegido)
    assert teste.needs_pass and not teste.authenticate("errada") and teste.authenticate("Segredo#2026")
    assert d.tem_senha
    # a cópia limpa de um PDF com senha continua com a senha
    dados, feito = d.copia_limpa(seguranca.OpcoesLimpeza())
    assert pymupdf.open(stream=dados, filetype="pdf").needs_pass and any("senha" in f for f in feito)
    aberto = d.salvar(tmp_path / "sem_senha.pdf", None)
    assert not pymupdf.open(aberto).needs_pass and not d.tem_senha
    with pytest.raises(ErroDocumento):
        d.salvar(tmp_path / "x.pdf", "")


def test_tarjas_apagam_de_verdade_e_desfazem(tmp_path):
    d = Documento()
    d.abrir(_pdf_arriscado(tmp_path / "a.pdf"))
    achados = seguranca.procurar(d.doc, seguranca.PADROES["CPF"], expressao=True)
    assert [(i, len(r)) for i, r in achados] == [(0, 1), (1, 1)]
    assert d.tarjar(achados) == 2 and d.tarjas_pendentes() == 2
    assert "123.456.789-09" in d.doc[0].get_text()  # marcada, mas ainda não aplicada
    assert d.aplicar_tarjas() == 2
    assert d.tarjas_pendentes() == 0
    assert "123.456.789-09" not in d.doc[0].get_text() and "987.654.321-00" not in d.doc[1].get_text()
    assert "Maria Souza" in d.doc[0].get_text()  # o resto do texto fica
    # o destaque em "Maria Souza" não encosta na tarja: fica
    assert any(a["tipo"] == "Highlight" for a in d.resumo_anotacoes())
    assert d.desfazer() == "Aplicar tarjas" and "123.456.789-09" in d.doc[0].get_text()
    # texto comum (sem expressão) e e-mail
    assert len(seguranca.procurar(d.doc, "maria souza")) == 1
    assert len(seguranca.procurar(d.doc, seguranca.PADROES["E-mail"], expressao=True)) == 1
    with pytest.raises(ErroDocumento):
        d.tarjar([])
