"""Teste de fumaça do Loose PDF - Compilador (sem tela: QT_QPA_PLATFORM=offscreen).

Uso: python testes/fumaca_compilador.py <pasta_de_saida>

Monta uma árvore de pastas com PDFs, escolhe as pastas na janela, compila (sem OCR, para ser rápido),
confere os .md, a lista e o registro. Depois revisa uma IT (REV01 -> REV02) e acrescenta um PDF: a
verificação mostra os dois marcados; desmarca um e compila (só a IT entra). Salva o relatório. Depois muda o nível das
subpastas para 2 e de volta para 1: o .md que deixou de fazer parte é oferecido para apagar. Por fim, separa
os .md em pastas pelo nível 1.
"""
from __future__ import annotations

import os
import shutil
import sys
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

saida = Path(sys.argv[1] if len(sys.argv) > 1 else "fumaca_compilador")
shutil.rmtree(saida, ignore_errors=True)
saida.mkdir(parents=True, exist_ok=True)
os.environ["LOCALAPPDATA"] = str(saida / "appdata")
os.environ["XDG_CACHE_HOME"] = str(saida / "appdata")
os.environ["XDG_CONFIG_HOME"] = str(saida / "config")  # QSettings(nome, nome) usa o formato nativo

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from test_compilador import _pdf  # noqa: E402


def esperar(app, janela, limite=120.0):
    import time

    fim = time.monotonic() + limite
    while janela.trabalho is not None and time.monotonic() < fim:
        app.processEvents()
        time.sleep(0.02)
    app.processEvents()
    assert janela.trabalho is None, "a compilação não terminou"


def compilador_anotacao(destino: Path) -> dict:
    from leitor import compilador

    return compilador.Anotacao(destino).dados["grupos"]


def principal() -> None:
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(saida / "config"))
    app = QApplication.instance() or QApplication([])
    from leitor import app_compilador
    from leitor.app_compilador import COLUNA_ARQUIVO, COLUNA_PDFS, COLUNA_SITUACAO, JanelaCompilador

    origem = saida / "Documentação" / "Corporativo Desktop"
    _pdf(origem / "ADM 1" / "Cadastro de clientes.pdf", ["Como cadastrar um cliente"], marcadores=True)
    _pdf(origem / "ADM 1" / "Cadastros" / "Fornecedores.pdf", ["Como cadastrar um fornecedor"])
    _pdf(origem / "ADM 2" / "Contas.pdf", ["Contas a pagar"])
    _pdf(origem / "ADM 2" / "Protegido.pdf", ["segredo"], senha="1234")
    _pdf(origem / "ADM 2" / "IT_100_REV01_Pagamentos.pdf", ["Pagamentos revisão um"])
    destino = saida / "Markdown"
    from PySide6.QtCore import Qt

    avisos = []
    app_compilador.QMessageBox.information = lambda *a, **k: avisos.append(a[2] if len(a) > 2 else "")

    def filhos(indice):
        pai = janela.lista.topLevelItem(indice)
        return {pai.child(j).text(0): pai.child(j) for j in range(pai.childCount())}

    janela = JanelaCompilador()
    janela.resize(900, 760)
    janela.show()
    app.processEvents()
    janela.origem.setText(str(origem))
    janela.destino.setText(str(destino))
    for caixa in (janela.descrever, janela.escaneadas, janela.formulas):
        caixa.setChecked(False)
    janela.atualizar_lista()
    assert janela.lista.topLevelItemCount() == 2
    assert [janela.lista.topLevelItem(i).text(0) for i in range(2)] == ["ADM 1", "ADM 2"]
    assert janela.lista.topLevelItem(0).text(COLUNA_PDFS) == "2"
    assert janela.lista.topLevelItem(0).text(COLUNA_ARQUIVO) == "ADM 1.md"
    janela.niveis.setValue(1)

    assert all(f.checkState(0) == Qt.CheckState.Checked for f in filhos(1).values())  # tudo novo: tudo marcado
    assert janela.botao_compilar.text() == "Compilar (5 PDFs)", janela.botao_compilar.text()

    janela.compilar()
    esperar(app, janela)
    md1 = (destino / "ADM 1.md").read_text(encoding="utf-8")
    md2 = (destino / "ADM 2.md").read_text(encoding="utf-8")
    assert "Como cadastrar um fornecedor" in md1 and "Contas a pagar" in md2 and "Pagamentos revisão um" in md2
    registro = janela.registro.toPlainText()
    assert "Protegido.pdf: protegido por senha" in registro, registro
    assert janela.andamento.value() == janela.andamento.maximum() == 5
    # depois de compilar, a lista é verificada de novo: tudo em dia; o protegido fica desmarcado (não mudou)
    assert janela.lista.topLevelItem(0).text(COLUNA_SITUACAO) == "em dia"
    assert janela.lista.topLevelItem(1).text(COLUNA_SITUACAO) == "1 alteração(ões) não marcada(s)"
    protegido = filhos(1)["Protegido.pdf"]
    assert protegido.checkState(0) == Qt.CheckState.Unchecked
    assert "não entrou da última vez: protegido por senha" in protegido.text(COLUNA_SITUACAO)
    assert filhos(0)["Cadastro de clientes.pdf"].checkState(0) == Qt.CheckState.Unchecked
    assert "sem mudança · compilada em" in filhos(0)["Cadastro de clientes.pdf"].text(COLUNA_SITUACAO)
    csv_registro = (destino / "Registro do Compilador.csv").read_text(encoding="utf-8-sig")
    assert csv_registro.count("compilado (novo)") == 4 and "não compilado;Protegido.pdf" in csv_registro
    janela.grab().save(str(saida / "1_compilado.png"))
    print("primeira compilação: ok")

    # a IT é revisada (REV01 -> REV02) e chega um PDF novo
    (origem / "ADM 2" / "IT_100_REV01_Pagamentos.pdf").unlink()
    _pdf(origem / "ADM 2" / "IT_100_REV02_Pagamentos.pdf", ["Pagamentos revisão dois"])
    _pdf(origem / "ADM 2" / "Novo.pdf", ["Contas a receber"])
    janela.atualizar_lista(anunciar=True)
    adm2 = filhos(1)
    it = adm2["IT_100_REV02_Pagamentos.pdf"]
    assert "REV01 → REV02" in it.text(COLUNA_SITUACAO) and it.checkState(0) == Qt.CheckState.Checked
    assert adm2["Novo.pdf"].checkState(0) == Qt.CheckState.Checked
    assert adm2["Contas.pdf"].checkState(0) == Qt.CheckState.Unchecked
    assert "2 nova(s), 1 revisada(s)" in janela.detalhe.text(), janela.detalhe.text()
    assert "Marcados para converter: 2." in janela.detalhe.text()
    assert "IT_100_REV02_Pagamentos.pdf: revisada: REV01 → REV02" in janela.registro.toPlainText()
    janela.so_alteradas.setChecked(True)
    assert janela.lista.topLevelItem(0).isHidden() and adm2["Contas.pdf"].isHidden() and not it.isHidden()
    janela.grab().save(str(saida / "2_verificacao.png"))
    janela.so_alteradas.setChecked(False)
    assert adm2["Protegido.pdf"].checkState(0) == Qt.CheckState.Unchecked
    # o PDF novo fica para depois: só a IT
    adm2["Novo.pdf"].setCheckState(0, Qt.CheckState.Unchecked)
    app.processEvents()
    assert janela.botao_compilar.text() == "Compilar (1 PDF)", janela.botao_compilar.text()
    janela.compilar()
    esperar(app, janela)
    md2 = (destino / "ADM 2.md").read_text(encoding="utf-8")
    assert "Pagamentos revisão dois" in md2 and "Pagamentos revisão um" not in md2 and "Contas a receber" not in md2
    assert "Contas a pagar" in md2  # veio da conversão guardada
    csv_registro = (destino / "Registro do Compilador.csv").read_text(encoding="utf-8-sig")
    assert "compilado (revisão nova);IT_100_REV02_Pagamentos.pdf;REV02" in csv_registro
    assert "Novo.pdf" not in csv_registro
    adm2 = filhos(1)
    assert "nova" in adm2["Novo.pdf"].text(COLUNA_SITUACAO) and "sem mudança" in adm2["IT_100_REV02_Pagamentos.pdf"].text(COLUNA_SITUACAO)
    # nada marcado: nada a compilar
    janela.botao_nada.click()
    assert janela.botao_compilar.text() == "Compilar"
    janela.compilar()
    assert janela.trabalho is None and avisos and "Nada a compilar" in avisos[-1]
    # o relatório
    relatorio = saida / "relatorio.csv"
    app_compilador.QFileDialog.getSaveFileName = lambda *a, **k: (str(relatorio), "")
    janela.botao_relatorio.click()
    texto = relatorio.read_text(encoding="utf-8-sig")
    assert "Novo.pdf;;ADM 2;ADM 2.md;sim;nova" in texto and "IT_100_REV02_Pagamentos.pdf;REV02;ADM 2;ADM 2.md;não" in texto
    janela.botao_alteradas.click()
    janela.compilar()  # inclui o Novo.pdf
    esperar(app, janela)
    assert "Contas a receber" in (destino / "ADM 2.md").read_text(encoding="utf-8")
    print("revisão, seleção, registro e relatório: ok")

    # limite de tamanho: um limite pequeno em MB divide ADM 2 em partes, sem converter nada
    janela.dividir_palavras.setChecked(False)
    janela.dividir_mb.setChecked(True)
    assert not janela.limite_palavras.isEnabled() and janela.limite_mb.isEnabled()
    janela.limite_mb.setValue(0.1)
    janela.atualizar_lista()
    assert janela.lista.topLevelItem(1).text(COLUNA_SITUACAO) == "1 alteração(ões) não marcada(s)", \
        janela.lista.topLevelItem(1).text(COLUNA_SITUACAO)  # 0,1 MB: o .md continua cabendo
    janela.limite_mb.setMinimum(0.0001)
    janela.limite_mb.setDecimals(4)
    janela.limite_mb.setValue(0.0002)  # ~200 bytes: menos que o texto dos PDFs de ADM 2
    app.processEvents()
    assert janela.lista.topLevelItem(1).text(COLUNA_SITUACAO) == "gravar o .md de novo (sem converter)"
    janela.compilar()
    esperar(app, janela)
    partes = sorted(p.name for p in destino.glob("ADM 2_parte*.md"))
    assert len(partes) >= 2 and not (destino / "ADM 2.md").exists(), partes
    assert "Continua em" in (destino / partes[0]).read_text(encoding="utf-8")
    assert janela.lista.topLevelItem(1).text(COLUNA_ARQUIVO) == f"ADM 2_parte1.md ... _parte{len(partes)}.md"
    assert janela.andamento.value() == janela.andamento.maximum()
    assert janela.config.value("compilador/dividir_mb", type=bool) is True
    janela.grab().save(str(saida / "2b_partes.png"))
    janela.dividir_mb.setChecked(False)
    janela.dividir_palavras.setChecked(True)
    janela.compilar()
    esperar(app, janela)
    assert (destino / "ADM 2.md").exists() and not list(destino.glob("ADM 2_parte*.md"))
    print("limite de tamanho e partes: ok")

    # dois níveis: "Cadastros" vira um .md com o nome dela; o PDF solto em ADM 1 fica em ADM 1.md
    janela.niveis.setValue(2)
    app.processEvents()
    linhas = [(janela.lista.topLevelItem(i).text(0), janela.lista.topLevelItem(i).text(COLUNA_ARQUIVO))
              for i in range(janela.lista.topLevelItemCount())]
    assert linhas == [("ADM 1 (só os PDFs soltos nela)", "ADM 1.md"), ("ADM 1 › Cadastros", "Cadastros.md"),
                      ("ADM 2 (só os PDFs soltos nela)", "ADM 2.md")], linhas
    assert "Cadastros.md" in janela.explica_niveis.text()
    perguntas = []

    def responder(*args, **kwargs):
        perguntas.append(args[2] if len(args) > 2 else "")
        return app_compilador.QMessageBox.StandardButton.Yes

    app_compilador.QMessageBox.question = responder
    janela.compilar()
    esperar(app, janela)
    assert not perguntas, perguntas  # nada sobrou: ADM 1 e ADM 2 continuam na lista
    assert "Como cadastrar um fornecedor" in (destino / "Cadastros.md").read_text(encoding="utf-8")
    assert "Como cadastrar um fornecedor" not in (destino / "ADM 1.md").read_text(encoding="utf-8")
    assert janela.config.value("compilador/niveis", type=int) == 2
    janela.grab().save(str(saida / "3_dois_niveis.png"))
    print("dois níveis: ok")

    # de volta a um nível: Cadastros.md sobra e é oferecido para apagar
    janela.niveis.setValue(1)
    janela.compilar()
    esperar(app, janela)
    assert len(perguntas) == 1 and "Cadastros.md" in perguntas[0], perguntas
    assert not (destino / "Cadastros.md").exists() and (destino / "ADM 1.md").exists()
    assert "Cadastros" not in compilador_anotacao(destino)
    print("limpeza das sobras: ok")

    # separar em pastas pelo nível 1 (com 2 níveis): Destino/ADM 1/Cadastros.md
    janela.niveis.setValue(2)
    assert janela.separar.maximum() == 2
    janela.separar.setValue(1)
    app.processEvents()
    arquivos = [janela.lista.topLevelItem(i).text(COLUNA_ARQUIVO) for i in range(janela.lista.topLevelItemCount())]
    assert arquivos == [os.path.join("ADM 1", "ADM 1.md"), os.path.join("ADM 1", "Cadastros.md"),
                        os.path.join("ADM 2", "ADM 2.md")], arquivos
    assert "caderno do NotebookLM" in janela.explica_separar.text()
    janela.compilar()
    esperar(app, janela)
    assert (destino / "ADM 1" / "Cadastros.md").is_file() and (destino / "ADM 2" / "ADM 2.md").is_file()
    assert len(perguntas) == 2 and os.path.join("ADM 1", "ADM 1.md") not in perguntas[1], perguntas
    assert "ADM 1.md" in perguntas[1] and "ADM 2.md" in perguntas[1]
    assert not (destino / "ADM 1.md").exists() and not (destino / "ADM 2.md").exists()
    assert janela.config.value("compilador/separar", type=int) == 1
    janela.grab().save(str(saida / "4_separado.png"))
    # o nível dos .md abaixo da separação: a separação acompanha
    janela.niveis.setValue(1)
    assert janela.separar.value() == 1 and janela.separar.maximum() == 1
    janela.separar.setValue(0)
    assert janela.separar.text() == "não"
    print("separar em pastas: ok")

    janela.close()
    print("FUMAÇA DO COMPILADOR: TUDO CERTO")


if __name__ == "__main__":
    try:
        principal()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
