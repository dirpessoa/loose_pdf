"""Compilador: uma subpasta = um .md com todos os PDFs dela (e das pastas de dentro)."""
import os
import sys
from pathlib import Path

import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from leitor import compilador as c  # noqa: E402


def _pdf(caminho: Path, textos: list[str], marcadores: bool = False, senha: str = "") -> Path:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    for t in textos:
        doc.new_page().insert_text((72, 72), t, fontsize=11)
    if marcadores:
        doc.set_toc([[1, "Capítulo um", 1], [2, "Seção interna", 1]])
    if senha:
        doc.save(caminho, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=senha, owner_pw=senha)
    else:
        doc.save(caminho)
    return caminho


@pytest.fixture
def arvore(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "appdata"))
    origem = tmp_path / "Corporativo Desktop"
    _pdf(origem / "Leia antes.pdf", ["Texto solto na raiz"])
    _pdf(origem / "ADM 1" / "Cadastro de clientes.pdf", ["Como cadastrar um cliente", "Segunda página"], marcadores=True)
    _pdf(origem / "ADM 1" / "Cadastros" / "Fornecedores.pdf", ["Como cadastrar um fornecedor"])
    _pdf(origem / "ADM 10" / "Relatórios.pdf", ["Relatório mensal"])
    _pdf(origem / "ADM 2" / "Contas.pdf", ["Contas a pagar"])
    _pdf(origem / "ADM 2" / "Protegido.pdf", ["segredo"], senha="1234")
    (origem / "Vazia").mkdir()
    _pdf(origem / ".oculta" / "x.pdf", ["não entra"])
    (origem / "ADM 2" / "notas.txt").write_text("não é PDF")
    destino = tmp_path / "Saída"
    destino.mkdir()
    return origem, destino


def _sem_ocr() -> c.OpcoesCompilacao:
    return c.OpcoesCompilacao(descrever_imagens=False, ler_escaneadas=False, transcrever_formulas=False)


def test_lista_os_grupos_em_ordem_natural(arvore):
    origem, destino = arvore
    grupos = c.listar_grupos(origem, destino)
    assert [g.nome for g in grupos] == ["Corporativo Desktop", "ADM 1", "ADM 2", "ADM 10"]
    assert grupos[0].raiz
    adm1 = grupos[1]
    assert [adm1.relativo(p) for p in adm1.pdfs] == ["Cadastro de clientes.pdf", "Cadastros/Fornecedores.pdf"]
    assert [p.name for p in grupos[2].pdfs] == ["Contas.pdf", "Protegido.pdf"]  # o .txt fica de fora


def test_destino_dentro_da_origem_fica_de_fora(arvore):
    origem, _ = arvore
    destino = origem / "ADM 1" / "markdown"
    _pdf(destino / "antigo.pdf", ["não entra"])
    grupos = c.listar_grupos(origem, destino)
    adm1 = next(g for g in grupos if g.nome == "ADM 1")
    assert all("markdown" not in adm1.relativo(p) for p in adm1.pdfs)
    _pdf(origem / "Saída MD" / "x.pdf", ["não entra"])
    assert "Saída MD" not in [g.nome for g in c.listar_grupos(origem, origem / "Saída MD")]


def _compilar(origem, destino, opcoes=None, niveis=1, separar=0, marcados=None, so=None, tirar=(), por_arquivo=False):
    """O caminho todo da janela: lista, verifica, compila o que está marcado (o padrão: o que mudou)."""
    opcoes = opcoes or _sem_ocr()
    opcoes.niveis, opcoes.separar, opcoes.por_arquivo = niveis, separar, por_arquivo
    grupos = c.listar_grupos(origem, destino, niveis=niveis, separar=separar, por_arquivo=por_arquivo)
    anotacao = c.Anotacao(destino)
    registro = c.Registro(destino, anotacao)
    c.importar_antigos(anotacao, grupos, origem, opcoes, registro=registro)
    situacoes = c.verificar(grupos, origem, destino, opcoes, anotacao=anotacao)
    if marcados is None:
        marcados = {i.rel for s in situacoes for i in s.todos if i.marcar_por_padrao} - set(tirar)
    resultados = {}
    for s in situacoes:
        if so and s.grupo.chave not in so:
            continue
        resultados[s.grupo.chave] = c.compilar_grupo(s, origem, destino, opcoes, anotacao, marcados, registro=registro)
    registro.gravar()
    anotacao.podar(origem)
    anotacao.gravar()
    return resultados


def _verificar(origem, destino, opcoes=None, niveis=1, separar=0, por_arquivo=False):
    opcoes = opcoes or _sem_ocr()
    grupos = c.listar_grupos(origem, destino, niveis=niveis, separar=separar, por_arquivo=por_arquivo)
    return {s.grupo.chave: s for s in c.verificar(grupos, origem, destino, opcoes)}


def _registro(destino) -> list[list[str]]:
    import csv

    with open(destino / c.NOME_REGISTRO, encoding="utf-8-sig", newline="") as arquivo:
        return list(csv.reader(arquivo, delimiter=";"))


def test_compila_um_md_por_subpasta(arvore):
    origem, destino = arvore
    r = _compilar(origem, destino, so={"ADM 1"})["ADM 1"]
    assert r.arquivos == ["ADM 1.md"] and r.pdfs_ok == 2 and r.convertidos == 2 and not r.problemas
    md = (destino / "ADM 1.md").read_text(encoding="utf-8")
    assert md.startswith("# ADM 1\n\n*Compilado de 2 PDFs da pasta ADM 1 em ")
    assert "- Cadastro de clientes.pdf\n- Cadastros/Fornecedores.pdf" in md
    assert "## Cadastro de clientes\n\n*Arquivo: Cadastro de clientes.pdf (2 páginas)*" in md
    assert "### Capítulo um" in md and "#### Seção interna" in md  # os marcadores descem um nível
    assert "Como cadastrar um cliente" in md and "Como cadastrar um fornecedor" in md
    assert md.index("Como cadastrar um cliente") < md.index("Como cadastrar um fornecedor")
    assert "Texto exportado do PDF" not in md


def test_pdf_com_senha_fica_de_fora_com_aviso(arvore):
    origem, destino = arvore
    r = _compilar(origem, destino, so={"ADM 2"})["ADM 2"]
    assert r.pdfs_ok == 1 and r.problemas == ["Protegido.pdf: protegido por senha (ficou de fora)"]
    assert "Contas a pagar" in (destino / "ADM 2.md").read_text(encoding="utf-8")
    # no registro e, na próxima verificação, continua como nova (nunca entrou)
    assert any(l[1] == "não compilado" and l[2] == "Protegido.pdf" for l in _registro(destino))
    item = _verificar(origem, destino)["ADM 2"].itens[1]
    assert item.estado == c.NOVA and not item.marcar_por_padrao  # o arquivo não mudou: não adianta tentar
    assert "não entrou da última vez: protegido por senha" in item.situacao()
    # o arquivo mudou (ex.: sem a senha agora): volta para a seleção padrão e entra
    _pdf(origem / "ADM 2" / "Protegido.pdf", ["aberto agora"])
    item = _verificar(origem, destino)["ADM 2"].itens[1]
    assert item.marcar_por_padrao and not item.falhou
    assert _compilar(origem, destino, so={"ADM 2"})["ADM 2"].convertidos == 1
    assert not c.Anotacao(destino).falhas


def _texto(n: int, palavra: str = "palavra") -> list[str]:
    """n palavras em linhas de 10, 40 linhas por página."""
    linhas = [" ".join([palavra] * 10) for _ in range(n // 10)]
    return ["\n".join(linhas[i:i + 40]) for i in range(0, len(linhas), 40)]


def test_divide_em_duas_partes_quase_iguais_e_limpa_as_partes_velhas(arvore):
    origem, destino = arvore
    for i in range(1, 7):
        _pdf(origem / "ADM 10" / f"IT {i}.pdf", _texto(300))
    limite = c.OpcoesCompilacao(descrever_imagens=False, ler_escaneadas=False, limite_palavras=1500)
    r = _compilar(origem, destino, limite, so={"ADM 10"})["ADM 10"]
    assert r.arquivos == ["ADM 10_parte1.md", "ADM 10_parte2.md"]
    p1 = (destino / "ADM 10_parte1.md").read_text(encoding="utf-8")
    p2 = (destino / "ADM 10_parte2.md").read_text(encoding="utf-8")
    # duas metades parecidas (7 PDFs: 4 + 3), nenhuma passa do limite
    assert abs(c.contar_palavras(p1) - c.contar_palavras(p2)) < 500
    assert max(c.contar_palavras(p1), c.contar_palavras(p2)) <= 1500
    assert p1.startswith("# ADM 10 - parte 1 de 2\n")
    assert '> **Continua:** o conteúdo continua em "ADM 10_parte2.md" (parte 2 de 2).' in p1
    assert p1.rstrip().endswith('> **Continua em "ADM 10_parte2.md"** (parte 2 de 2).')
    assert '> **Continuação:** este arquivo continua o conteúdo de "ADM 10_parte1.md" (parte 1 de 2).' in p2
    assert "Continua:" not in p2 and "Continua em" not in p2
    assert "dos 7 PDFs" in p1 and "dos 7 PDFs" in p2
    # sem limite: um arquivo só (sem converter nada), e as partes antigas saem
    sem = c.OpcoesCompilacao(descrever_imagens=False, ler_escaneadas=False, limite_palavras=0)
    r = _compilar(origem, destino, sem, so={"ADM 10"})["ADM 10"]
    assert r.arquivos == ["ADM 10.md"] and r.convertidos == 0
    assert not (destino / "ADM 10_parte1.md").exists() and not (destino / "ADM 10_parte2.md").exists()


def test_limite_em_mb_e_mais_de_duas_partes(arvore):
    origem, destino = arvore
    for i in range(1, 9):
        _pdf(origem / "ADM 10" / f"IT {i}.pdf", _texto(1000, "abcdefghij"))  # ~11 KB cada
    opcoes = c.OpcoesCompilacao(descrever_imagens=False, ler_escaneadas=False, limite_palavras=0,
                                limite_mb=0.03)  # ~31 KB: 9 PDFs não cabem em duas metades
    r = _compilar(origem, destino, opcoes, so={"ADM 10"})["ADM 10"]
    assert r.arquivos == [f"ADM 10_parte{i}.md" for i in range(1, 5)]
    tamanhos = [(destino / a).stat().st_size for a in r.arquivos]
    assert max(tamanhos) <= 0.03 * 1024 * 1024 and max(tamanhos) - min(tamanhos) < 15_000
    p3 = (destino / "ADM 10_parte3.md").read_text(encoding="utf-8")
    assert "ADM 10_parte2.md" in p3 and "ADM 10_parte4.md" in p3
    # mudar o limite grava de novo, sem converter
    adm10 = _verificar(origem, destino)["ADM 10"]
    assert not c.precisa_montar(adm10, set(), c.Anotacao(destino), origem, opcoes.limites())
    assert c.precisa_montar(adm10, set(), c.Anotacao(destino), origem, c.Limites(0, 1.0))
    # um .md inteiro que continua cabendo no limite novo não precisa ser gravado de novo
    _compilar(origem, destino, so={"ADM 1"})
    adm1 = _verificar(origem, destino)["ADM 1"]
    assert not c.precisa_montar(adm1, set(), c.Anotacao(destino), origem, c.Limites(0, 1.0))
    assert c.precisa_montar(adm1, set(), c.Anotacao(destino), origem, c.Limites(0, 0.0001))
    r = _compilar(origem, destino, c.OpcoesCompilacao(descrever_imagens=False, ler_escaneadas=False,
                                                      limite_palavras=0, limite_mb=1.0), so={"ADM 10"})["ADM 10"]
    assert r.arquivos == ["ADM 10.md"] and r.convertidos == 0


def test_pdf_grande_demais_e_cortado_entre_paragrafos():
    paragrafo = " ".join(["palavra"] * 50)
    corpo = "\n\n".join([paragrafo] * 60)  # 3.000 palavras
    limites = c.Limites(palavras=1000)
    pedacos = c.pedacos_da_secao("Manual enorme.pdf", 12, corpo, limites)
    assert len(pedacos) > 1 and all(p.pedacos == len(pedacos) for p in pedacos)
    assert all(p.palavras <= 240 for p in pedacos)  # até 1/5 de parte cada
    assert pedacos[0].texto.startswith("## Manual enorme\n\n*Arquivo: Manual enorme.pdf (12 páginas). Este PDF está "
                                       "dividido em")
    assert pedacos[1].texto.startswith(f"## Manual enorme (continuação, trecho 2 de {len(pedacos)})")
    assert "(Manual enorme: continua no trecho 2.)" in pedacos[0].texto
    partes = c.dividir_em_partes(pedacos, limites)
    textos = [c.montar("ADM", "ADM", parte, i, len(partes), 1) for i, parte in enumerate(partes, start=1)]
    # ~3.300 palavras com os títulos dos trechos: o mínimo são 4 partes, todas abaixo do limite
    assert len(partes) == 4 and all(c.contar_palavras(t) <= 1000 for t in textos)
    assert max(c.contar_palavras(t) for t in textos) - min(c.contar_palavras(t) for t in textos) < 300
    # nenhuma palavra perdida nem repetida, e nenhum parágrafo cortado no meio
    assert sum(t.count("palavra") for t in textos) == 3000
    assert all(t.count(paragrafo) * 50 == t.count("palavra") for t in textos)
    assert "- Manual enorme.pdf (continua na parte seguinte)" in textos[0]
    assert "- Manual enorme.pdf (começa na parte anterior; continua na parte seguinte)" in textos[1]
    # um parágrafo sozinho maior que meia parte: cortado entre palavras
    gigante = c.pedacos_da_secao("x.pdf", 1, " ".join(["w"] * 2500), limites)
    assert sum(p.texto.count("w") for p in gigante) - sum(p.texto.count("ww") for p in gigante) >= 2500
    assert all(p.palavras <= 240 for p in gigante)


def test_numero_de_partes_e_o_menor_que_cabe_no_limite():
    def pedacos(*palavras):
        return [c.Pedaco(f"{i}.pdf", "", n, n * 6) for i, n in enumerate(palavras)]

    def dividir(lista, limites):
        return [sum(p.palavras for p in parte) for parte in c.dividir_em_partes(lista, limites)]

    limite = c.Limites(palavras=1000)
    assert dividir(pedacos(300, 300), limite) == [600]  # cabe: uma parte só
    assert dividir(pedacos(*[300] * 7), limite) == [600, 900, 600]  # 2.100 palavras: 3 partes, não 4
    assert dividir(pedacos(*[100] * 32), limite) == [800] * 4  # 3,2 vezes o limite: 4 partes iguais
    assert dividir(pedacos(990, 20, 990), limite) == [990, 20, 990]  # não dá para juntar mais
    # pelo tamanho em MB (6 bytes por palavra aqui): 12.000 bytes com limite de ~5.243 bytes -> 3 partes
    assert len(dividir(pedacos(*[200] * 10), c.Limites(palavras=0, megabytes=0.005))) == 3
    # com os dois limites, vale o que for passado primeiro
    assert len(dividir(pedacos(*[200] * 10), c.Limites(palavras=1000, megabytes=0.005))) == 3
    assert len(dividir(pedacos(*[200] * 10), c.Limites(palavras=500, megabytes=1.0))) == 5


def test_blocos_nao_cortam_codigo_nem_formula():
    corpo = "a\n\n```\nx\n\ny\n```\n\n$$\n1\n\n2\n$$\n\nb"
    assert c._blocos(corpo) == ["a", "```\nx\n\ny\n```", "$$\n1\n\n2\n$$", "b"]


def test_verificacao_depois_de_compilar(arvore):
    origem, destino = arvore
    _compilar(origem, destino)
    situacoes = _verificar(origem, destino)
    assert all(i.estado == c.SEM_MUDANCA for s in situacoes.values() for i in s.itens if i.nome != "Protegido.pdf")
    anotacao = c.Anotacao(destino)
    assert not any(c.precisa_montar(s, set(), anotacao, origem) for s in situacoes.values())
    # de novo, sem marcar nada: nada é gravado
    r = _compilar(origem, destino, tirar={"ADM 2/Protegido.pdf"})
    assert all(x.pulado for x in r.values())
    # só a data mudou (ex.: o Drive sincronizou): o conteúdo é o mesmo, continua sem mudança
    pdf = origem / "ADM 10" / "Relatórios.pdf"
    os.utime(pdf, (pdf.stat().st_atime, pdf.stat().st_mtime + 100))
    assert _verificar(origem, destino)["ADM 10"].itens[0].estado == c.SEM_MUDANCA
    # o conteúdo mudou, mesmo nome
    _pdf(pdf, ["Relatório mensal, versão nova"])
    item = _verificar(origem, destino)["ADM 10"].itens[0]
    assert item.estado == c.MODIFICADA and item.marcar_por_padrao
    # outras opções: tudo precisa converter
    outras = c.OpcoesCompilacao(descrever_imagens=False, ler_escaneadas=False, titulos_automaticos=False)
    item = _verificar(origem, destino, outras)["ADM 1"].itens[0]
    assert item.estado == c.CONVERTER and "opções" in item.situacao()
    # o .md apagado: é montado de novo com as conversões guardadas, sem converter
    (destino / "ADM 1.md").unlink()
    r = _compilar(origem, destino, marcados=set(), so={"ADM 1"})["ADM 1"]
    assert r.convertidos == 0 and r.pdfs_ok == 2 and (destino / "ADM 1.md").is_file()


def test_revisao_nova_substitui_a_anterior_e_vai_para_o_registro(arvore):
    origem, destino = arvore
    it = _pdf(origem / "ADM 10" / "IT_509.00.801_REV04_Calib_Vidr.pdf", ["Calibração revisão 4"])
    _compilar(origem, destino)
    md = (destino / "ADM 10.md").read_text(encoding="utf-8")
    assert "Calibração revisão 4" in md
    linhas = _registro(destino)
    assert linhas[0] == c.Registro.COLUNAS
    assert ["compilado (novo)", "IT_509.00.801_REV04_Calib_Vidr.pdf", "REV04", "ADM 10", "ADM 10.md"] in \
        [l[1:6] for l in linhas]
    # a IT é revisada: o arquivo com REV04 sai, entra o com REV05
    it.unlink()
    _pdf(origem / "ADM 10" / "IT_509.00.801_REV05_Calib_Vidr.pdf", ["Calibração revisão 5"])
    s = _verificar(origem, destino)["ADM 10"]
    nova = next(i for i in s.itens if "REV05" in i.nome)
    assert nova.estado == c.REVISADA and nova.marcar_por_padrao and not s.removidos
    assert "REV04 → REV05" in nova.situacao()
    r = _compilar(origem, destino)["ADM 10"]
    assert r.convertidos == 1
    md = (destino / "ADM 10.md").read_text(encoding="utf-8")
    assert "Calibração revisão 5" in md and "Calibração revisão 4" not in md and "REV04" not in md
    ultima = _registro(destino)[-1]
    assert ultima[1:5] == ["compilado (revisão nova)", "IT_509.00.801_REV05_Calib_Vidr.pdf", "REV05", "ADM 10"]
    assert "REV04 → REV05" in ultima[6]
    assert all(i.estado == c.SEM_MUDANCA for i in _verificar(origem, destino)["ADM 10"].itens)


def test_alteracao_nao_escolhida_fica_para_depois(arvore):
    origem, destino = arvore
    it = _pdf(origem / "ADM 10" / "IT 12 Rev. 1.pdf", ["Primeira revisão"])
    _compilar(origem, destino)
    it.unlink()
    _pdf(origem / "ADM 10" / "IT 12 Rev. 2.pdf", ["Segunda revisão"])
    _pdf(origem / "ADM 10" / "IT 13 REV00.pdf", ["Documento novo"])
    # só a IT 13 é escolhida: o .md continua com a revisão 1 da IT 12
    r = _compilar(origem, destino, marcados={"ADM 10/IT 13 REV00.pdf"})["ADM 10"]
    assert r.convertidos == 1
    md = (destino / "ADM 10.md").read_text(encoding="utf-8")
    assert "Primeira revisão" in md and "Segunda revisão" not in md and "Documento novo" in md
    s = _verificar(origem, destino)["ADM 10"]
    estados = {i.nome: i.estado for i in s.itens}
    assert estados["IT 12 Rev. 2.pdf"] == c.REVISADA and estados["IT 13 REV00.pdf"] == c.SEM_MUDANCA


def test_revisao_anterior_que_ficou_na_pasta_e_avisada(arvore):
    origem, destino = arvore
    _pdf(origem / "ADM 10" / "IT 7 REV01.pdf", ["um"])
    _compilar(origem, destino)
    _pdf(origem / "ADM 10" / "IT 7 REV02.pdf", ["dois"])
    nova = next(i for i in _verificar(origem, destino)["ADM 10"].itens if i.nome == "IT 7 REV02.pdf")
    assert nova.estado == c.NOVA and "REV01" in nova.situacao() and "continua na pasta" in nova.situacao()


def test_pdf_apagado_sai_do_md_e_mudado_de_lugar_nao_e_convertido(arvore):
    origem, destino = arvore
    _compilar(origem, destino, niveis=2)
    # apagado
    (origem / "ADM 1" / "Cadastro de clientes.pdf").unlink()
    s = _verificar(origem, destino, niveis=2)
    assert [(i.nome, i.estado) for i in s["Cadastros"].removidos] == []
    # "ADM 1" (só os soltos) ficou sem PDFs: o .md dela vira sobra
    assert "ADM 1" not in s
    # mudado de pasta: mesmo conteúdo, conversão reaproveitada
    (origem / "ADM 1" / "Cadastros" / "Fornecedores.pdf").rename(origem / "ADM 1" / "Cadastros" / "Fornecedores 2026.pdf")
    item = _verificar(origem, destino, niveis=2)["Cadastros"].itens[0]
    assert item.estado == c.MOVIDA and not item.marcar_por_padrao
    r = _compilar(origem, destino, niveis=2)["Cadastros"]
    assert r.convertidos == 0 and r.pdfs_ok == 1
    md = (destino / "Cadastros.md").read_text(encoding="utf-8")
    assert "Fornecedores 2026.pdf" in md and "Como cadastrar um fornecedor" in md
    assert any(l[1].startswith("mudou de nome") for l in _registro(destino))


def test_pdf_apagado_e_retirado_ou_mantido(arvore):
    origem, destino = arvore
    _compilar(origem, destino)
    (origem / "ADM 1" / "Cadastros" / "Fornecedores.pdf").unlink()
    s = _verificar(origem, destino)["ADM 1"]
    assert [(i.rel, i.estado) for i in s.removidos] == [("ADM 1/Cadastros/Fornecedores.pdf", c.REMOVIDA)]
    # não escolhido: fica no .md por enquanto
    _compilar(origem, destino, marcados=set())
    assert "Como cadastrar um fornecedor" in (destino / "ADM 1.md").read_text(encoding="utf-8")
    # escolhido (o padrão): sai
    _compilar(origem, destino)
    assert "Como cadastrar um fornecedor" not in (destino / "ADM 1.md").read_text(encoding="utf-8")
    assert any(l[1].startswith("retirado do .md") and l[2] == "Fornecedores.pdf" for l in _registro(destino))
    assert not _verificar(origem, destino)["ADM 1"].removidos


def test_mudar_o_nivel_nao_converte_de_novo(arvore):
    origem, destino = arvore
    _compilar(origem, destino)
    r = _compilar(origem, destino, niveis=2)
    assert sum(x.convertidos for x in r.values()) == 0
    assert "Como cadastrar um fornecedor" in (destino / "Cadastros.md").read_text(encoding="utf-8")


def test_registro_aberto_no_excel_fica_para_depois(arvore, monkeypatch):
    origem, destino = arvore
    import builtins

    abrir = builtins.open

    def travado(arquivo, *args, **kwargs):
        if str(arquivo).endswith(c.NOME_REGISTRO):
            raise PermissionError("aberto no Excel")
        return abrir(arquivo, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", travado)
    _compilar(origem, destino, so={"ADM 10"})
    monkeypatch.setattr(builtins, "open", abrir)
    assert not (destino / c.NOME_REGISTRO).exists()
    assert c.Anotacao(destino).dados["registro_pendente"]
    _compilar(origem, destino, so={"ADM 10"})  # nada a fazer, mas o que ficou pendente entra agora
    assert any(l[2] == "Relatórios.pdf" for l in _registro(destino))
    assert not c.Anotacao(destino).dados["registro_pendente"]


def test_aproveita_os_md_da_versao_anterior(arvore):
    """Um .md compilado pela 0.8.x (anotação "c1", sem os PDFs) é aproveitado sem converter de novo."""
    import json

    origem, destino = arvore
    opcoes = _sem_ocr()
    _compilar(origem, destino, so={"ADM 1"})
    md = (destino / "ADM 1.md").read_text(encoding="utf-8")
    import shutil

    shutil.rmtree(destino / c.PASTA_INTERNA)
    adm1 = next(g for g in c.listar_grupos(origem, destino) if g.nome == "ADM 1")
    import hashlib

    # a impressão como a 0.8.0 calculava

    linhas = "".join(f"{adm1.relativo(p)}|{p.stat().st_size}|{int(p.stat().st_mtime)}\n" for p in adm1.pdfs)
    base = {"descrever_imagens": False, "ler_escaneadas": False, "transcrever_formulas": False,
            "titulos_automaticos": True, "limite_palavras": c.LIMITE_PALAVRAS}
    impressao = hashlib.sha256(f"c1|{json.dumps(base, sort_keys=True)}||{linhas}".encode()).hexdigest()
    assert impressao in c._impressoes_antigas(adm1, opcoes, "")
    (destino / c.NOME_ANOTACAO).write_text(json.dumps({"versao": "c1", "grupos": {
        "ADM 1": {"impressao": impressao, "arquivos": ["ADM 1.md"]},
        "ADM 2": {"impressao": "outra", "arquivos": ["ADM 2.md"]}}}), encoding="utf-8")
    (destino / c.NOME_REGISTRO).unlink()
    r = _compilar(origem, destino, so={"ADM 1"})["ADM 1"]
    assert r.pulado  # nada a converter nem a montar: o .md antigo vale
    assert (destino / "ADM 1.md").read_text(encoding="utf-8") == md
    assert all(i.estado == c.SEM_MUDANCA for i in _verificar(origem, destino)["ADM 1"].itens)
    assert sum(l[1].startswith("registrado") for l in _registro(destino)) == 2
    # o da "ADM 2" não bateu: fica guardado para uma próxima vez
    assert "ADM 2" in c.Anotacao(destino).dados["antiga_grupos"]


def test_secoes_do_md_antigo():
    md = c.montar("X", "X", [("a.pdf", c.secao("a.pdf", 1, "texto a\n\n---\n\nlinha"), 3),
                             ("b/c.pdf", c.secao("b/c.pdf", 2, ""), 0),
                             ("d_e.pdf", c.secao("d_e.pdf", 1, "### t\n\nfim"), 3)])
    secoes = c._secoes_do_md(md)
    assert secoes == {"a.pdf": (1, "texto a\n\n---\n\nlinha"), "b/c.pdf": (2, ""), "d_e.pdf": (1, "### t\n\nfim")}


def test_relatorio(arvore, tmp_path):
    import csv

    origem, destino = arvore
    _compilar(origem, destino)
    _pdf(origem / "ADM 10" / "IT 1 REV03.pdf", ["x"])
    grupos = c.listar_grupos(origem, destino)
    situacoes = c.verificar(grupos, origem, destino, _sem_ocr())
    c.relatorio(situacoes, tmp_path / "rel.csv")
    with open(tmp_path / "rel.csv", encoding="utf-8-sig", newline="") as arquivo:
        linhas = list(csv.reader(arquivo, delimiter=";"))
    assert linhas[0][0] == "PDF" and ["IT 1 REV03.pdf", "REV03", "ADM 10", "ADM 10.md", "sim"] in [l[:5] for l in linhas]


def test_revisao_no_nome():
    assert c.revisao("IT_509.00.801_REV04_Calib_Vidr_Disp.pdf") == "REV04"
    assert c.revisao("IT 12 Rev. 2.pdf") == "REV2" and c.revisao("POP revisão 3.pdf") == "REV3"
    assert c.revisao("PREVENCAO 2.pdf") == "" and c.revisao("Relatório.pdf") == ""
    assert c.nome_sem_revisao("IT_509_REV04_Calib.pdf") == c.nome_sem_revisao("IT_509_REV05_Calib.pdf")


def test_rebaixar_titulos_respeita_codigo_e_formulas():
    md = "# Título\n\n```\n# comentário\n```\n\n$$\n# x\n$$\n\n###### Fundo"
    assert c.rebaixar_titulos(md) == "## Título\n\n```\n# comentário\n```\n\n$$\n# x\n$$\n\n**Fundo**"


def test_nome_de_arquivo():
    assert c.nome_de_arquivo('Relatório: "final"?') == "Relatório_ _final__"
    assert c.nome_de_arquivo("CON") == "_CON"
    assert c.nome_de_arquivo("pasta. ") == "pasta"


def test_nomes_repetidos_viram_unicos(tmp_path):
    origem = tmp_path / "o"
    _pdf(origem / "a:b" / "1.pdf", ["x"])
    _pdf(origem / "a_b" / "2.pdf", ["y"])
    assert sorted(g.nome for g in c.listar_grupos(origem)) == ["a_b", "a_b (2)"]


def test_dois_niveis_um_md_por_pasta_do_segundo_nivel(arvore):
    origem, destino = arvore
    _pdf(origem / "ADM 2" / "Pagar" / "Boletos" / "Boleto.pdf", ["Boleto"])
    _pdf(origem / "ADM 10" / "Cadastros" / "Bancos.pdf", ["Bancos"])
    grupos = c.listar_grupos(origem, destino, niveis=2)
    resumo = [(g.nome, g.local, g.raiz, [g.relativo(p) for p in g.pdfs]) for g in grupos]
    assert resumo == [
        ("Corporativo Desktop", "Corporativo Desktop", True, ["Leia antes.pdf"]),
        ("ADM 1", "ADM 1", True, ["Cadastro de clientes.pdf"]),  # PDF solto em ADM 1
        ("ADM 1 - Cadastros", "ADM 1/Cadastros", False, ["Fornecedores.pdf"]),  # "Cadastros" se repete
        ("ADM 2", "ADM 2", True, ["Contas.pdf", "Protegido.pdf"]),
        ("Pagar", "ADM 2/Pagar", False, ["Boletos/Boleto.pdf"]),  # o que está abaixo do nível vem junto
        ("ADM 10", "ADM 10", True, ["Relatórios.pdf"]),
        ("ADM 10 - Cadastros", "ADM 10/Cadastros", False, ["Bancos.pdf"]),
    ]
    pagar = next(g for g in grupos if g.nome == "Pagar")
    assert pagar.descricao == "ADM 2/Pagar"
    assert grupos[1].descricao == "ADM 1 (só os PDFs soltos nela)"
    r = _compilar(origem, destino, niveis=2, so={"Pagar"})["Pagar"]
    assert r.arquivos == ["Pagar.md"]
    md = (destino / "Pagar.md").read_text(encoding="utf-8")
    assert md.startswith("# Pagar\n") and "ADM 2/Pagar" in md and "Boleto" in md


def test_nivel_alto_demais_vira_o_mais_fundo_que_existe(arvore):
    origem, destino = arvore
    # Nenhuma pasta no 5º nível: cada PDF vai para o .md da pasta onde está solto.
    grupos = c.listar_grupos(origem, destino, niveis=5)
    assert [(g.nome, [p.name for p in g.pdfs]) for g in grupos] == [
        ("Corporativo Desktop", ["Leia antes.pdf"]),
        ("ADM 1", ["Cadastro de clientes.pdf"]),
        ("Cadastros", ["Fornecedores.pdf"]),
        ("ADM 2", ["Contas.pdf", "Protegido.pdf"]),
        ("ADM 10", ["Relatórios.pdf"]),
    ]


def test_sobras_de_compilacao_anterior(arvore):
    origem, destino = arvore
    _compilar(origem, destino)
    # Agora com 2 níveis: "ADM 1" continua (PDF solto), mas "Cadastros" é novo; nada sobra ainda...
    grupos2 = c.listar_grupos(origem, destino, niveis=2)
    assert c.Anotacao(destino).sobras(grupos2, destino) == {}
    # ...e se uma pasta some da origem, o .md dela sobra.
    grupos_sem_adm10 = [g for g in grupos2 if not g.nome.startswith("ADM 10")]
    lida = c.Anotacao(destino)
    assert lida.sobras(grupos_sem_adm10, destino) == {"ADM 10": ["ADM 10.md"]}
    lida.esquecer("ADM 10")
    assert lida.sobras(grupos_sem_adm10, destino) == {}


def test_sobras_nunca_aponta_para_fora_do_destino(arvore, tmp_path):
    _, destino = arvore
    (tmp_path / "importante.md").write_text("não apagar")
    (destino / "foto.jpg").write_text("x")
    (destino / "Velho.md").write_text("x")
    anotacao = c.Anotacao(destino)
    anotacao.dados["grupos"]["mexido"] = {"arquivos": ["../importante.md", "foto.jpg", "..", 3, "Velho.md"]}
    assert anotacao.sobras([], destino) == {"mexido": ["Velho.md"]}


def test_separar_em_pastas_pelo_nivel_1(arvore):
    origem, destino = arvore
    _pdf(origem / "ADM 10" / "Cadastros" / "Bancos.pdf", ["Bancos"])
    grupos = c.listar_grupos(origem, destino, niveis=2, separar=1)
    assert [g.arquivo_md for g in grupos] == [
        "Corporativo Desktop.md",  # PDF solto na própria pasta escolhida: fica direto no destino
        "ADM 1/ADM 1.md",
        "ADM 1/Cadastros.md",  # "Cadastros" se repete, mas em pastas diferentes: não precisa do caminho
        "ADM 2/ADM 2.md",
        "ADM 10/ADM 10.md",
        "ADM 10/Cadastros.md",
    ]
    cadastros = grupos[2]
    r = _compilar(origem, destino, niveis=2, separar=1, so={"ADM 1/Cadastros"})["ADM 1/Cadastros"]
    assert r.arquivos == ["ADM 1/Cadastros.md"]
    assert "Como cadastrar um fornecedor" in (destino / "ADM 1" / "Cadastros.md").read_text(encoding="utf-8")


def test_separar_em_pastas_mais_fundas_e_nomes_repetidos(tmp_path):
    origem = tmp_path / "o"
    _pdf(origem / "A" / "X" / "Y" / "Z" / "1.pdf", ["um"])
    _pdf(origem / "A" / "X" / "W" / "Z" / "2.pdf", ["dois"])
    _pdf(origem / "A" / "X" / "solto.pdf", ["solto"])
    grupos = c.listar_grupos(origem, niveis=3, separar=1)
    assert [g.arquivo_md for g in grupos] == ["A/X.md", "A/W.md", "A/Y.md"]
    grupos = c.listar_grupos(origem, niveis=4, separar=2)
    # as duas "Z" ficam na mesma pasta (A/X): ganham o caminho que falta
    assert [g.arquivo_md for g in grupos] == ["A/X/X.md", "A/X/W - Z.md", "A/X/Y - Z.md"]
    # separar nunca passa do nível dos .md
    assert [g.arquivo_md for g in c.listar_grupos(origem, niveis=1, separar=5)] == ["A/A.md"]


def test_nomes_de_pasta_invalidos_no_windows_viram_nomes_validos(tmp_path):
    origem = tmp_path / "o"
    _pdf(origem / "CON" / "Sub: 1" / "a.pdf", ["x"])
    grupos = c.listar_grupos(origem, niveis=2, separar=1)
    assert [g.arquivo_md for g in grupos] == ["_CON/Sub_ 1.md"]


def test_mudar_a_separacao_deixa_sobras_e_apagar_limpa_as_pastas_vazias(arvore):
    origem, destino = arvore
    _compilar(origem, destino, separar=1)
    assert (destino / "ADM 1" / "ADM 1.md").is_file()
    # separar ou não: o .md não muda por dentro, nada é convertido de novo
    r = _compilar(origem, destino, separar=0)
    assert sum(x.convertidos for x in r.values()) == 0 and (destino / "ADM 1.md").is_file()
    juntos = c.listar_grupos(origem, destino, niveis=1, separar=0)
    anotacao = c.Anotacao(destino)
    sobras = anotacao.sobras(juntos, destino)
    assert sobras == {"ADM 1/ADM 1": ["ADM 1/ADM 1.md"], "ADM 2/ADM 2": ["ADM 2/ADM 2.md"],
                      "ADM 10/ADM 10": ["ADM 10/ADM 10.md"]}
    (destino / "ADM 2" / "minhas notas.txt").write_text("fica")  # pasta com outra coisa dentro não é apagada
    apagados, falhas = c.apagar_sobras(destino, sobras, anotacao)
    assert apagados == 3 and not falhas
    assert not (destino / "ADM 1").exists() and not (destino / "ADM 10").exists()
    assert (destino / "ADM 2" / "minhas notas.txt").exists() and not (destino / "ADM 2" / "ADM 2.md").exists()
    assert (destino / "ADM 1.md").is_file()
    assert c.Anotacao(destino).sobras(juntos, destino) == {}


def test_caminho_seguro():
    destino = Path("/tmp/destino")
    assert c.caminho_seguro(destino, "ADM 1/Cadastros.md") == destino / "ADM 1" / "Cadastros.md"
    for ruim in ["../fora.md", "ADM 1/../../fora.md", "/fora.md", "a\\b.md", "C:/x.md", "nota.txt", "CON.md",
                 "a//b.md", 3, None]:
        assert c.caminho_seguro(destino, ruim) is None, ruim


def test_csv_nao_vira_formula_no_excel(arvore):
    origem, destino = arvore
    _pdf(origem / "ADM 10" / "=HYPERLINK(1).pdf", ["x"])
    _compilar(origem, destino, so={"ADM 10"})
    assert any(l[2] == "'=HYPERLINK(1).pdf" for l in _registro(destino))


# ------------------------------------------------------------------------------ um .md para cada PDF
def test_um_md_para_cada_pdf_lista_todos_os_niveis(arvore):
    origem, destino = arvore
    grupos = c.listar_grupos(origem, destino, por_arquivo=True)
    assert [g.chave for g in grupos] == ["Leia antes", "Cadastro de clientes", "Fornecedores", "Contas", "Protegido",
                                          "Relatórios"]
    assert all(g.arquivo and len(g.pdfs) == 1 for g in grupos)
    assert [g.rotulo for g in grupos][:3] == ["Leia antes.pdf", "ADM 1/Cadastro de clientes.pdf",
                                              "ADM 1/Cadastros/Fornecedores.pdf"]
    # o nível não conta; separar repete as pastas até o nível pedido, mesmo além do "nível dos .md"
    grupos = c.listar_grupos(origem, destino, niveis=1, separar=2, por_arquivo=True)
    assert [g.arquivo_md for g in grupos] == ["Leia antes.md", "ADM 1/Cadastro de clientes.md",
                                              "ADM 1/Cadastros/Fornecedores.md", "ADM 2/Contas.md",
                                              "ADM 2/Protegido.md", "ADM 10/Relatórios.md"]


def test_um_md_para_cada_pdf_com_nomes_repetidos(tmp_path):
    origem = tmp_path / "origem"
    _pdf(origem / "A" / "Manual.pdf", ["a"])
    _pdf(origem / "B" / "Manual.pdf", ["b"])
    _pdf(origem / "B" / "Outro.pdf", ["c"])
    assert sorted(g.chave for g in c.listar_grupos(origem, por_arquivo=True)) == ["A - Manual", "B - Manual", "Outro"]
    # separados em pastas, cada um já fica sozinho na sua
    assert sorted(g.chave for g in c.listar_grupos(origem, separar=1, por_arquivo=True)) == \
        ["A/Manual", "B/Manual", "B/Outro"]


def test_compila_um_md_para_cada_pdf(arvore):
    origem, destino = arvore
    r = _compilar(origem, destino, por_arquivo=True)
    assert sorted(r) == ["Cadastro de clientes", "Contas", "Fornecedores", "Leia antes", "Protegido", "Relatórios"]
    md = (destino / "Fornecedores.md").read_text(encoding="utf-8")
    assert md.startswith("# Fornecedores\n\n*Compilado de 1 PDF da pasta ADM 1/Cadastros em ")
    assert "Como cadastrar um fornecedor" in md and "Como cadastrar um cliente" not in md
    assert r["Protegido"].problemas and not (destino / "Protegido.md").exists()
    # sem mudanças: nada a converter; mudar para "um por subpasta" também não converte de novo
    assert all(i.estado == c.SEM_MUDANCA for s in _verificar(origem, destino, por_arquivo=True).values()
               for i in s.itens if i.nome != "Protegido.pdf")
    r = _compilar(origem, destino)
    assert sum(x.convertidos for x in r.values()) == 0
    assert "Como cadastrar um fornecedor" in (destino / "ADM 1.md").read_text(encoding="utf-8")


def test_um_md_para_cada_pdf_revisao_nova_e_pdf_apagado(arvore):
    origem, destino = arvore
    it = _pdf(origem / "ADM 10" / "IT_509.00.801_REV04_Calib.pdf", ["Calibração revisão 4"])
    _compilar(origem, destino, por_arquivo=True)
    assert "Calibração revisão 4" in (destino / "IT_509.00.801_REV04_Calib.md").read_text(encoding="utf-8")
    it.unlink()
    _pdf(origem / "ADM 10" / "IT_509.00.801_REV05_Calib.pdf", ["Calibração revisão 5"])
    (origem / "ADM 2" / "Contas.pdf").unlink()
    s = _verificar(origem, destino, por_arquivo=True)
    nova = s["IT_509.00.801_REV05_Calib"].itens[0]
    assert nova.estado == c.REVISADA and nova.marcar_por_padrao
    # o PDF apagado não entra no .md de outro PDF da mesma pasta
    assert not any(x.removidos for x in s.values())
    r = _compilar(origem, destino, por_arquivo=True)
    assert r["IT_509.00.801_REV05_Calib"].convertidos == 1
    assert sum(x.convertidos for x in r.values()) == 1
    assert "Calibração revisão 5" in (destino / "IT_509.00.801_REV05_Calib.md").read_text(encoding="utf-8")
    # os .md dos PDFs que saíram ficam como sobras, para a janela oferecer apagar
    grupos = c.listar_grupos(origem, destino, por_arquivo=True)
    assert sorted(c.Anotacao(destino).sobras(grupos)) == ["Contas", "IT_509.00.801_REV04_Calib"]
