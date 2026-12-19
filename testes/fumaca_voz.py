"""Teste de fumaça da leitura em voz alta na janela, com uma voz de mentira.

Uso: python testes/fumaca_voz.py <pasta_de_saida>

Precisa de um PowerShell: o do Windows ou o PowerShell 7 ("pwsh", ou o caminho
na variável PWSH). A voz de verdade é trocada pela de mentira do test_voz.py,
que anota num arquivo o que "falou".

Confere: F9 lê a partir do alto da tela, marcando a frase na página; F9 pausa e
continua da mesma frase; mudar a velocidade recomeça a frase; Esc para; ler só
o texto escolhido; "ler a partir daqui" (botão direito); trocar de aba e mudar
as páginas param a leitura.
"""
from __future__ import annotations

import os
import shutil
import sys
import time
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

saida = Path(sys.argv[1] if len(sys.argv) > 1 else "fumaca_voz")
saida.mkdir(parents=True, exist_ok=True)
os.environ["LOCALAPPDATA"] = str(saida / "appdata")
os.environ["XDG_CACHE_HOME"] = str(saida / "appdata")
FALOU = saida / "falou.txt"
os.environ["VOZ_TESTE_LOG"] = str(FALOU)

from PySide6.QtCore import QPointF, QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docs_exemplo import criar_livro, criar_pagina_de_site  # noqa: E402
from leitor import registro, voz  # noqa: E402
from test_voz import _script_falso  # noqa: E402


def processar(app, vezes=10):
    for _ in range(vezes):
        app.processEvents()


def esperar(app, condicao, limite=30.0) -> None:
    inicio = time.time()
    while not condicao():
        app.processEvents()
        time.sleep(0.01)
        if time.time() - inicio > limite:
            raise TimeoutError("demorou demais")
    processar(app)


def falado() -> list[str]:
    return FALOU.read_text(encoding="utf-8-sig").splitlines() if FALOU.exists() else []


def principal() -> None:
    programa = voz.caminho_powershell() or os.environ.get("PWSH") or shutil.which("pwsh")
    if not programa:
        print("Sem PowerShell neste computador: teste pulado.")
        return
    voz.SCRIPT = _script_falso()
    voz.caminho_powershell = lambda: Path(programa)

    registro.configurar()
    for formato in (QSettings.Format.NativeFormat, QSettings.Format.IniFormat):
        QSettings.setPath(formato, QSettings.Scope.UserScope, str(saida / "config"))
    app = QApplication.instance() or QApplication([])

    from leitor.janela import Janela

    livro = criar_livro(saida / "livro.pdf")
    site = criar_pagina_de_site(saida / "site.pdf")
    janela = Janela()
    janela.resize(1300, 850)
    janela.show()
    janela.abrir(livro)
    processar(app)
    v = janela.visualizador
    comecos: list[int] = []
    janela.motor_voz.comecou.connect(comecos.append)

    # 1) F9: lê a partir do alto da tela (página 4) e marca a frase lida
    v.ir_para_pagina(3)
    processar(app)
    assert janela.a_ler_voz.isEnabled()
    janela.a_ler_voz.trigger()
    esperar(app, lambda: len(comecos) >= 3)
    assert janela.barra_leitura.isVisible() and janela._leitura.frases[0].pagina == 3
    assert janela.barra_leitura.voz.count() == 2  # as vozes "instaladas"
    marcada = [i for i in range(janela.documento.num_paginas) if v.realces(i)]
    print("lendo; frase marcada na página", [i + 1 for i in marcada], "|", janela.barra_leitura.estado.text())
    assert marcada and marcada[0] >= 3
    janela.grab().save(str(saida / "1_lendo.png"))

    # 2) F9 pausa (a voz para na hora) e continua da mesma frase
    janela.a_ler_voz.trigger()
    processar(app)
    parada = janela.motor_voz.atual
    assert not janela.motor_voz.lendo and janela.barra_leitura.botao_pausar.text() == "Continuar"
    antes = len(comecos)
    time.sleep(0.3)
    processar(app)
    assert len(comecos) == antes
    janela.a_ler_voz.trigger()
    esperar(app, lambda: len(comecos) > antes)
    assert comecos[antes] == parada
    print("pausou e continuou na frase", parada)

    # 3) velocidade: recomeça a frase atual mais rápido (e fica guardada)
    janela.barra_leitura.velocidade.setCurrentIndex(3)
    janela.barra_leitura.velocidade.activated.emit(3)
    esperar(app, lambda: any(linha.startswith("[2|") for linha in falado()))
    assert janela.config.value("voz/taxa", 0, type=int) == 2

    # 4) Esc para a leitura e tira a marca
    janela._esc()
    processar(app)
    assert janela._leitura is None and not janela.barra_leitura.isVisible()
    assert not any(v.realces(i) for i in range(janela.documento.num_paginas))

    # 5) ler só o texto escolhido
    indice = next(i for i in range(2, janela.documento.num_paginas)
                  if janela.documento.pagina(i).search_for("Multas por atraso"))
    caixa = janela.documento.pagina(indice).search_for("Multas por atraso")[0]
    e = v._escala_pagina(indice)
    v.atualizar_selecao(indice, QPointF(caixa.x0 * e + 1, caixa.y0 * e + 2),
                        QPointF(caixa.x1 * e - 1, caixa.y1 * e - 2))
    FALOU.unlink(missing_ok=True)
    janela.ler_em_voz_alta()
    esperar(app, lambda: janela._leitura is None)
    print("seleção lida:", falado())
    assert [linha.split("] ", 1)[1] for linha in falado()] == ["Multas por atraso"]

    # 6) "ler em voz alta a partir daqui" (botão direito) e a troca de aba para a leitura
    v.limpar_selecao()
    v.pedirLerEmVozAlta.emit(2, 0.0, None)
    esperar(app, lambda: len(comecos) > antes + 3)
    janela.abrir(site)
    processar(app)
    assert janela._leitura is None and not janela.motor_voz.lendo
    janela.fechar_documento()
    processar(app)

    # 7) mudar as páginas durante a leitura para a leitura
    janela.a_ler_voz.trigger()
    esperar(app, lambda: janela.motor_voz.atual is not None and janela.motor_voz.lendo)
    janela.excluir([0])
    processar(app)
    assert janela._leitura is None and not janela.barra_leitura.isVisible() and not janela.motor_voz.lendo
    janela.documento.desfazer()
    janela._apos_mudanca()
    janela.close()
    processar(app)
    print("OK, sem erros.")


if __name__ == "__main__":
    try:
        principal()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
