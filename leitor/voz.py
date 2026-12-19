"""Ler em voz alta com as vozes do próprio Windows (SAPI), sem internet.

A fala roda num processo à parte: o PowerShell que vem com o Windows, usando a
biblioteca System.Speech (do mesmo jeito que o instalar.bat usa o PowerShell).
Segurança:
- o programa do PowerShell é fixo: fica aqui (SCRIPT), é gravado em
  %LOCALAPPDATA%\\LoosePDF\\voz.ps1 e conferido antes de cada uso;
- o powershell.exe é o do Windows, pelo caminho completo (nada vem do PATH);
- o texto do PDF entra só pela entrada padrão, em base64, uma frase por linha:
  nunca vira comando nem parte do comando;
- nada sai do computador.

O processo avisa "LENDO n" quando começa cada frase e "LIDO n" quando termina.
Pausar encerra o processo (a voz para na hora); continuar recomeça da frase
em que parou. Fora do Windows, a leitura em voz alta não está disponível.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
import sys
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QObject, QProcess, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QToolButton, QWidget

from leitor import IDENTIFICADOR
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

VELOCIDADES = [(tr("Bem devagar"), -4), (tr("Devagar"), -2), (tr("Normal"), 0), (tr("Rápido"), 2), (tr("Bem rápido"), 4)]
NA_FILA = 2  # frases enviadas antes da hora (para não haver pausa entre elas)

SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$voz = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voz.SetOutputToDefaultAudioDevice()
$saida = [Console]::Out
function Diga([string]$texto) { $saida.WriteLine($texto); $saida.Flush() }
function Texto([string]$b64) { [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64)) }
function B64([string]$texto) { [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($texto)) }
Diga 'PRONTO'
while ($null -ne ($linha = [Console]::In.ReadLine())) {
  $partes = $linha.Split([char]9)
  switch ($partes[0]) {
    'TAXA' { $voz.Rate = [Math]::Max(-10, [Math]::Min(10, [int]$partes[1])) }
    'VOZ' { try { $voz.SelectVoice((Texto $partes[1])) } catch { Diga 'SEMVOZ' } }
    'VOZES' {
      foreach ($v in $voz.GetInstalledVoices()) {
        if ($v.Enabled) { Diga ('VOZ ' + (B64 ($v.VoiceInfo.Name + '|' + $v.VoiceInfo.Culture.Name))) }
      }
      Diga 'FIMVOZES'
    }
    'FALE' { Diga ('LENDO ' + $partes[1]); $voz.Speak((Texto $partes[2])); Diga ('LIDO ' + $partes[1]) }
    'SAIR' { exit 0 }
  }
}
"""


def caminho_powershell() -> Optional[Path]:
    """O powershell.exe do próprio Windows (caminho completo; None fora do Windows)."""
    if sys.platform != "win32":
        return None
    raiz = os.environ.get("SystemRoot") or os.environ.get("windir") or r"C:\Windows"
    caminho = Path(raiz) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return caminho if caminho.is_file() else None


def disponivel() -> bool:
    return caminho_powershell() is not None


def _b64(texto: str) -> str:
    return base64.b64encode(texto.encode("utf-8")).decode("ascii")


def _arquivo_script(script: Optional[str] = None, nome: str = "voz.ps1") -> Path:
    """Grava o script (se precisar) na pasta do programa no computador e devolve o caminho."""
    script = SCRIPT if script is None else script
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / IDENTIFICADOR
    caminho = base / nome
    conteudo = "\ufeff".encode("utf-8") + script.encode("utf-8")  # com BOM: o PowerShell 5 lê como UTF-8
    try:
        if caminho.is_file() and hashlib.sha256(caminho.read_bytes()).digest() == hashlib.sha256(conteudo).digest():
            return caminho
        base.mkdir(parents=True, exist_ok=True)
        temporario = caminho.with_suffix(".tmp")
        temporario.write_bytes(conteudo)
        os.replace(temporario, caminho)
    except OSError as erro:
        raise RuntimeError(tr("Não consegui preparar a voz:\n{erro}").format(erro=erro)) from erro
    return caminho


def _comando(script: Optional[str] = None, nome: str = "voz.ps1") -> list[str]:
    return ["-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
            str(_arquivo_script(script, nome))]


class MotorVoz(QObject):
    """Fala uma lista de frases, uma por vez, avisando qual está sendo lida."""

    comecou = Signal(int)  # número da frase que começou a ser lida
    acabou = Signal()  # leu a última frase
    falhou = Signal(str)
    vozesProntas = Signal(list)  # [(nome, idioma)]

    def __init__(self, parent=None, programa: Optional[Path] = None, script: Optional[str] = None) -> None:
        """`programa` e `script` só mudam nos testes (outro PowerShell, uma voz de mentira)."""
        super().__init__(parent)
        self._programa = programa
        self._script = script
        self._processo: Optional[QProcess] = None
        self._encerrando: set[QProcess] = set()  # processos que receberam SAIR e ainda não terminaram
        self._buffer = b""
        self._frase: Callable[[int], Optional[str]] = lambda n: None
        self._enviadas = 0  # próxima frase a enviar
        self.atual: Optional[int] = None  # frase sendo lida
        self._lista_vozes: Optional[QProcess] = None
        self._vozes: list[tuple[str, str]] = []

    @property
    def lendo(self) -> bool:
        return self._processo is not None

    def _novo_processo(self) -> QProcess:
        programa = self._programa or caminho_powershell()
        if programa is None:
            raise RuntimeError(tr("A leitura em voz alta usa as vozes do Windows e só funciona no Windows."))
        processo = QProcess(self)
        processo.setProgram(str(programa))
        if self._script is None:
            processo.setArguments(_comando())
        else:
            processo.setArguments(_comando(self._script, "voz_teste.ps1"))
        processo.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        return processo

    def falar(self, frase: Callable[[int], Optional[str]], inicio: int = 0, taxa: int = 0,
              voz: str = "") -> None:
        """Começa a ler a partir da frase `inicio`. `frase(n)` devolve o texto da frase n (None = acabou)."""
        self.parar()
        self._frase = frase
        self._enviadas = inicio
        self.atual = inicio
        self._buffer = b""
        try:
            processo = self._novo_processo()
        except RuntimeError as erro:
            self.falhou.emit(str(erro))
            return
        processo.readyReadStandardOutput.connect(self._ler_saida)
        processo.finished.connect(self._terminou)
        processo.errorOccurred.connect(self._erro_processo)
        self._processo = processo
        processo.start()
        self._escrever(f"TAXA\t{int(taxa)}")
        if voz:
            self._escrever(f"VOZ\t{_b64(voz)}")
        for _ in range(NA_FILA + 1):
            self._enviar_proxima()

    def parar(self) -> None:
        """Para a voz na hora (a frase sendo lida continua em `atual`, para continuar depois)."""
        processo, self._processo = self._processo, None
        if processo is not None:
            self._matar(processo)

    @staticmethod
    def _matar(processo: QProcess) -> None:
        for sinal in (processo.readyReadStandardOutput, processo.finished, processo.errorOccurred):
            try:
                sinal.disconnect()
            except (RuntimeError, TypeError):
                pass
        if processo.state() != QProcess.ProcessState.NotRunning:
            processo.kill()
            processo.waitForFinished(2000)
        processo.deleteLater()

    def encerrar(self) -> None:
        """Ao fechar o programa: nenhum processo da voz fica para trás."""
        self.parar()
        for processo in list(self._encerrando):
            self._matar(processo)
        self._encerrando.clear()
        if self._lista_vozes is not None:
            self._matar(self._lista_vozes)
            self._lista_vozes = None

    def _escrever(self, linha: str) -> None:
        if self._processo is not None:
            self._processo.write((linha + "\n").encode("ascii"))

    def _enviar_proxima(self) -> None:
        texto = self._frase(self._enviadas)
        if texto is None:
            return
        self._escrever(f"FALE\t{self._enviadas}\t{_b64(texto)}")
        self._enviadas += 1

    def _linhas(self, processo: QProcess) -> list[str]:
        self._buffer += bytes(processo.readAllStandardOutput())
        *linhas, self._buffer = self._buffer.split(b"\n")
        return [linha.decode("ascii", "replace").strip() for linha in linhas]

    def _ler_saida(self) -> None:
        processo = self.sender()
        if processo is not self._processo:
            return
        for linha in self._linhas(processo):
            if linha.startswith("LENDO "):
                self.atual = int(linha.split()[1])
                self.comecou.emit(self.atual)
            elif linha.startswith("LIDO "):
                n = int(linha.split()[1])
                self._enviar_proxima()
                if self._frase(n + 1) is None:  # era a última
                    self._escrever("SAIR")
                    processo.closeWriteChannel()
                    self._processo = None
                    self._encerrando.add(processo)  # termina sozinho em seguida
                    self.atual = None
                    self.acabou.emit()
                    return
            elif linha == "SEMVOZ":
                log.warning("Voz escolhida não encontrada; usando a voz padrão do Windows")

    def _terminou(self, codigo: int, _estado) -> None:
        processo = self.sender()
        if processo is None:
            return
        if processo is not self._processo:
            self._encerrando.discard(processo)  # terminou de ler tudo
            processo.deleteLater()
            return
        self._processo = None
        erro = bytes(processo.readAllStandardError()).decode("utf-8", "replace").strip()
        processo.deleteLater()
        log.error("A voz parou (código %s): %s", codigo, erro[:2000])
        self.falhou.emit(tr("A leitura em voz alta parou de repente.") + (tr("\n\nDetalhe: {erro}").format(erro=erro[:400]) if erro else ""))

    def _erro_processo(self, erro) -> None:
        if self.sender() is not self._processo:
            return
        if erro == QProcess.ProcessError.FailedToStart:
            processo, self._processo = self._processo, None
            processo.deleteLater()
            self.falhou.emit(tr("Não consegui iniciar a voz do Windows (PowerShell)."))

    # ----------------------------------------------------------------- vozes
    def listar_vozes(self) -> None:
        """Pede a lista de vozes instaladas (a resposta vem em vozesProntas)."""
        if self._vozes:
            self.vozesProntas.emit(list(self._vozes))
            return
        if self._lista_vozes is not None:
            return
        try:
            processo = self._novo_processo()
        except RuntimeError:
            return
        saida: list[bytes] = []
        processo.readyReadStandardOutput.connect(lambda: saida.append(bytes(processo.readAllStandardOutput())))

        def pronto(*_args) -> None:
            if self._lista_vozes is not processo:
                return
            saida.append(bytes(processo.readAllStandardOutput()))
            vozes = []
            for linha in b"".join(saida).decode("ascii", "replace").splitlines():
                if linha.startswith("VOZ "):
                    try:
                        nome, _sep, idioma = base64.b64decode(linha[4:].strip()).decode("utf-8").partition("|")
                    except ValueError:
                        continue
                    vozes.append((nome, idioma))
            self._vozes = vozes
            self._lista_vozes = None
            processo.deleteLater()
            self.vozesProntas.emit(list(vozes))

        processo.finished.connect(pronto)
        self._lista_vozes = processo
        processo.start()
        processo.write(b"VOZES\nSAIR\n")


def voz_preferida(vozes: list[tuple[str, str]], escolhida: str = "") -> str:
    """A voz gravada nas preferências, se existe; senão a primeira em português."""
    nomes = [nome for nome, _ in vozes]
    if escolhida in nomes:
        return escolhida
    for nome, idioma in vozes:
        if idioma.lower().startswith("pt"):
            return nome
    return nomes[0] if nomes else ""


class BarraLeitura(QWidget):
    """Faixa que aparece durante a leitura em voz alta: pausar, parar, velocidade e voz."""

    pedirPausar = Signal()
    pedirParar = Signal()
    mudouVelocidade = Signal(int)
    mudouVoz = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("barraLeitura")
        self.estado = QLabel()
        self.botao_pausar = QPushButton(tr("Pausar"))
        self.botao_pausar.setToolTip(tr("Pausar ou continuar (F9)"))
        botao_parar = QPushButton(tr("Parar"))
        botao_parar.setToolTip(tr("Parar a leitura (Shift+F9)"))
        self.velocidade = QComboBox()
        for nome, _taxa in VELOCIDADES:
            self.velocidade.addItem(nome)
        self.velocidade.setCurrentIndex(2)
        self.voz = QComboBox()
        self.voz.setMinimumWidth(180)
        self.voz.setToolTip(tr("Vozes instaladas no Windows (Configurações > Hora e idioma > Fala)"))
        fechar = QToolButton(text="✕", autoRaise=True)
        fechar.setToolTip(tr("Parar a leitura"))
        linha = QHBoxLayout(self)
        linha.setContentsMargins(8, 4, 8, 4)
        linha.addWidget(QLabel("🔊"))
        linha.addWidget(self.estado, 1)
        linha.addWidget(self.botao_pausar)
        linha.addWidget(botao_parar)
        linha.addSpacing(12)
        linha.addWidget(QLabel(tr("Velocidade:")))
        linha.addWidget(self.velocidade)
        linha.addWidget(QLabel(tr("Voz:")))
        linha.addWidget(self.voz)
        linha.addWidget(fechar)
        self.botao_pausar.clicked.connect(self.pedirPausar.emit)
        botao_parar.clicked.connect(self.pedirParar.emit)
        fechar.clicked.connect(self.pedirParar.emit)
        self.velocidade.activated.connect(lambda i: self.mudouVelocidade.emit(VELOCIDADES[i][1]))
        self.voz.activated.connect(lambda i: self.mudouVoz.emit(self.voz.itemData(i) or ""))
        self.hide()

    def definir_velocidade(self, taxa: int) -> None:
        indice = next((i for i, (_n, t) in enumerate(VELOCIDADES) if t == taxa), 2)
        self.velocidade.setCurrentIndex(indice)

    def definir_vozes(self, vozes: list[tuple[str, str]], escolhida: str) -> None:
        self.voz.clear()
        for nome, idioma in vozes:
            curto = nome.replace("Microsoft ", "").replace(" Desktop", "")
            self.voz.addItem(f"{curto} ({idioma})" if idioma else curto, nome)
        indice = self.voz.findData(escolhida)
        if indice >= 0:
            self.voz.setCurrentIndex(indice)
        self.voz.setEnabled(bool(vozes))

    def mostrar_estado(self, texto: str, pausado: bool) -> None:
        self.estado.setText(texto)
        self.botao_pausar.setText(tr("Continuar") if pausado else tr("Pausar"))
