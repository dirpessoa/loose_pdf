"""Os guias (do leitor e do Compilador): em dia com os nomes da tela e completos em inglês."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from leitor import ajuda, idioma

RAIZ = Path(__file__).resolve().parent.parent

# nomes da janela do Compilador citados no guia: se mudarem na tela, o guia tem de mudar junto
NOMES_DA_TELA = [
    "Pasta com as subpastas de PDFs:", "Pasta onde gravar os .md:", "Como gerar os .md:",
    "Um .md por subpasta do nível:", "Separar em pastas pelo nível:", "Dividir o .md quando passar de",
    "Verificar alterações", "Marcar tudo", "Mostrar só o que mudou", "Salvar relatório...", "Situação", "Compilar",
]


def _textos_da_tela() -> set[str]:
    arvore = ast.parse((RAIZ / "leitor" / "app_compilador.py").read_text(encoding="utf-8"))
    return {n.args[0].value for n in ast.walk(arvore)
            if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "tr"
            and n.args and isinstance(n.args[0], ast.Constant)}


@pytest.fixture
def em_portugues():
    anterior = idioma.atual()
    idioma.definir("pt")
    yield
    idioma.definir(anterior)


def test_guia_do_compilador_usa_os_nomes_da_tela(em_portugues):
    tela = _textos_da_tela()
    guia = ajuda.html_do_guia_do_compilador().replace("&quot;", '"')
    for nome in NOMES_DA_TELA:
        assert nome in tela, f"a tela não tem mais {nome!r}"
        assert nome.rstrip(":") in guia, f"o guia não cita {nome!r}"
    assert "<a " not in guia  # sem links: o programa não abre páginas


@pytest.mark.parametrize("secoes", [ajuda.secoes, ajuda.secoes_do_compilador])
def test_guias_completos_em_ingles(secoes):
    anterior = idioma.atual()
    try:
        idioma.definir("pt")
        em_pt = [(t, list(i)) for t, i in secoes()]
        idioma.definir("en")
        em_en = [(t, list(i)) for t, i in secoes()]
    finally:
        idioma.definir(anterior)
    assert len(em_pt) == len(em_en)
    for (titulo_pt, itens_pt), (titulo_en, itens_en) in zip(em_pt, em_en):
        assert titulo_pt != titulo_en, f"título sem tradução: {titulo_pt!r}"
        for pt, en in zip(itens_pt, itens_en):
            assert pt != en, f"item sem tradução: {pt!r}"
