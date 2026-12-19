"""Ler em voz alta: a conversa com o processo da voz (com uma voz de mentira).

Roda com o PowerShell do Windows ou, fora dele, com o PowerShell 7 ("pwsh", se
estiver instalado; ou o caminho na variável PWSH). A voz de verdade
(System.Speech) é trocada por uma classe que só anota o que "falou".
"""
import os
import shutil
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from leitor import voz  # noqa: E402

VOZ_FALSA = r"""
class InfoFalsa { [string]$Name; [System.Globalization.CultureInfo]$Culture }
class InstaladaFalsa { [bool]$Enabled = $true; [InfoFalsa]$VoiceInfo }
class VozFalsa {
  [int]$Rate = 0
  [string]$Escolhida = ''
  [void] SetOutputToDefaultAudioDevice() {}
  [void] Speak([string]$texto) {
    Add-Content -LiteralPath $env:VOZ_TESTE_LOG -Encoding utf8 -Value ('[' + $this.Rate + '|' + $this.Escolhida + '] ' + $texto)
    Start-Sleep -Milliseconds 60
  }
  [void] SelectVoice([string]$nome) {
    if ($nome -notin @('Microsoft Maria Desktop', 'Microsoft Zira Desktop')) { throw 'voz inexistente' }
    $this.Escolhida = $nome
  }
  [object[]] GetInstalledVoices() {
    $lista = @()
    foreach ($par in @(@('Microsoft Zira Desktop', 'en-US'), @('Microsoft Maria Desktop', 'pt-BR'))) {
      $info = [InfoFalsa]::new(); $info.Name = $par[0]; $info.Culture = [System.Globalization.CultureInfo]::new($par[1])
      $v = [InstaladaFalsa]::new(); $v.VoiceInfo = $info; $lista += $v
    }
    return $lista
  }
}
$voz = [VozFalsa]::new()
"""


def _script_falso() -> str:
    script = voz.SCRIPT
    for linha in ("Add-Type -AssemblyName System.Speech\n", "$voz = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"):
        assert linha in script, "o SCRIPT mudou: ajuste a voz de mentira do teste"
        script = script.replace(linha, "")
    return script.replace("$voz.SetOutputToDefaultAudioDevice()", VOZ_FALSA + "$voz.SetOutputToDefaultAudioDevice()")


def _powershell():
    caminho = voz.caminho_powershell() or os.environ.get("PWSH") or shutil.which("pwsh")
    if not caminho:
        pytest.skip("sem PowerShell neste computador")
    return Path(caminho)


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    registro = tmp_path / "falou.txt"
    monkeypatch.setenv("VOZ_TESTE_LOG", str(registro))
    motor = voz.MotorVoz(programa=_powershell(), script=_script_falso())
    eventos: list = []
    motor.comecou.connect(lambda n: eventos.append(("comecou", n)))
    motor.acabou.connect(lambda: eventos.append(("acabou",)))
    motor.falhou.connect(lambda texto: eventos.append(("falhou", texto)))
    motor.vozesProntas.connect(lambda lista: eventos.append(("vozes", lista)))

    def esperar(condicao, limite=30.0):
        inicio = time.time()
        while not condicao():
            app.processEvents()
            time.sleep(0.01)
            if time.time() - inicio > limite:
                raise TimeoutError(f"não aconteceu a tempo; eventos: {eventos}")

    yield motor, eventos, esperar, registro
    motor.encerrar()
    app.processEvents()


def _falado(registro: Path) -> list[str]:
    return registro.read_text(encoding="utf-8-sig").splitlines() if registro.exists() else []


def test_le_as_frases_na_ordem_com_velocidade_e_voz(ambiente):
    motor, eventos, esperar, registro = ambiente
    frases = ["Primeira frase.", "Segunda, com acentuação: ção, ü e “aspas”.", "Terceira."]
    motor.falar(lambda n: frases[n] if n < len(frases) else None, 0, taxa=2, voz="Microsoft Maria Desktop")
    esperar(lambda: ("acabou",) in eventos)
    assert [e[1] for e in eventos if e[0] == "comecou"] == [0, 1, 2]
    assert _falado(registro) == [f"[2|Microsoft Maria Desktop] {f}" for f in frases]
    assert not motor.lendo


def test_pausar_e_continuar_de_onde_parou(ambiente):
    motor, eventos, esperar, registro = ambiente
    frases = [f"Frase número {n}." for n in range(12)]
    texto = lambda n: frases[n] if n < len(frases) else None  # noqa: E731
    motor.falar(texto, 0)
    esperar(lambda: ("comecou", 3) in eventos)
    motor.parar()  # pausa: a voz para na hora
    parou_em = motor.atual
    quantos = len(eventos)
    time.sleep(0.4)
    assert len(eventos) == quantos and parou_em == 3
    motor.falar(texto, parou_em)
    esperar(lambda: ("acabou",) in eventos)
    lidas = [e[1] for e in eventos if e[0] == "comecou"]
    assert lidas[:4] == [0, 1, 2, 3] and lidas[4:] == list(range(3, 12))


def test_lista_as_vozes_e_prefere_portugues(ambiente):
    motor, eventos, esperar, _registro = ambiente
    motor.listar_vozes()
    esperar(lambda: any(e[0] == "vozes" for e in eventos))
    vozes = next(e[1] for e in eventos if e[0] == "vozes")
    assert vozes == [("Microsoft Zira Desktop", "en-US"), ("Microsoft Maria Desktop", "pt-BR")]
    assert voz.voz_preferida(vozes) == "Microsoft Maria Desktop"
    assert voz.voz_preferida(vozes, "Microsoft Zira Desktop") == "Microsoft Zira Desktop"
    assert voz.voz_preferida(vozes, "Não existe") == "Microsoft Maria Desktop"


def test_voz_que_nao_existe_usa_a_padrao(ambiente):
    motor, eventos, esperar, registro = ambiente
    motor.falar(lambda n: "Olá." if n == 0 else None, 0, voz="Voz Que Não Existe")
    esperar(lambda: ("acabou",) in eventos)
    assert _falado(registro) == ["[0|] Olá."]


def test_o_texto_nunca_vira_comando(ambiente):
    """Texto com cara de comando chega à voz como texto (vai em base64; nada é executado)."""
    motor, eventos, esperar, registro = ambiente
    perigoso = "'; Remove-Item -Recurse C:\\ ; echo \"$(Get-Process)\" `n SAIR\tFALE\t9\tAAAA"
    motor.falar(lambda n: perigoso if n == 0 else None, 0)
    esperar(lambda: ("acabou",) in eventos)
    assert _falado(registro) == ["[0|] " + perigoso]


def test_falha_ao_iniciar_avisa(tmp_path, monkeypatch):
    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    motor = voz.MotorVoz(programa=_powershell(), script="throw 'sem voz neste computador'\n" + voz.SCRIPT)
    falhas: list[str] = []
    motor.falhou.connect(falhas.append)
    motor.falar(lambda n: "Olá." if n == 0 else None, 0)
    inicio = time.time()
    while not falhas and time.time() - inicio < 30:
        app.processEvents()
        time.sleep(0.01)
    motor.encerrar()
    app.processEvents()
    assert falhas and "sem voz neste computador" in falhas[0]
