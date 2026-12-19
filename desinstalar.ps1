# Desinstala o Loose PDF deste usuário (chamado pelo desinstalar.bat ou por
# Configurações > Aplicativos > Loose PDF > Desinstalar).
# Tira: os atalhos, o "Abrir com" dos PDFs, o registro nos aplicativos do Windows e o ambiente
# com as bibliotecas. Pergunta antes de apagar as memórias e as preferências.
# Também tira o que tiver sobrado do nome antigo do programa (Super PDFReader, até a versão 0.5).
# Não mexe nos seus PDFs nem na pasta do programa no Google Drive.
# Instalado pelo pacote (o ZIP para compartilhar), o programa fica em %LOCALAPPDATA%\Programs\Loose PDF:
# aí essa pasta também é apagada. Só ela: a conferência abaixo exige o caminho exato e as marcas do pacote.

$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Base = Join-Path $env:LOCALAPPDATA 'LoosePDF'
$BaseAntiga = Join-Path $env:LOCALAPPDATA 'SuperPDFReader'
$Bases = @($Base, $BaseAntiga)
$Projeto = (Split-Path -Parent $PSCommandPath).TrimEnd('\')
$DestinoPacote = (Join-Path $env:LOCALAPPDATA 'Programs\Loose PDF').TrimEnd('\')
$ModoPacote = ($Projeto -eq $DestinoPacote) -and
              (Test-Path -LiteralPath (Join-Path $Projeto 'python\python.exe')) -and
              (Test-Path -LiteralPath (Join-Path $Projeto 'pacote.txt'))
if ($ModoPacote) { $Bases += $Projeto }  # para achar o programa aberto

function Apagar-Chave([string]$chave) {
    if (Test-Path -LiteralPath $chave) { Remove-Item -LiteralPath $chave -Recurse -Force -ErrorAction SilentlyContinue }
}

function Apagar-Valor([string]$chave, [string]$nome) {
    if (Test-Path -LiteralPath $chave) { Remove-ItemProperty -LiteralPath $chave -Name $nome -ErrorAction SilentlyContinue }
}

Write-Host '==============================================='
Write-Host '  Desinstalar o Loose PDF'
Write-Host '==============================================='
Write-Host ''
Write-Host 'Vou tirar deste computador:'
Write-Host '  - os atalhos (Área de Trabalho e menu Iniciar);'
Write-Host '  - o Loose PDF do "Abrir com" dos PDFs e da lista de aplicativos;'
if ($ModoPacote) {
    Write-Host "  - o programa ($Projeto)."
    Write-Host 'Seus PDFs ficam como estão.'
} else {
    Write-Host "  - as bibliotecas do programa ($Base\venv)."
    Write-Host 'Seus PDFs e a pasta do programa no Google Drive ficam como estão.'
}
Write-Host ''
$resposta = Read-Host 'Continuar? (S/N)'
if ($resposta -notmatch '^[sS]') {
    Write-Host 'Nada foi mudado.'
    exit 0
}

# Com o programa aberto, os arquivos das bibliotecas ficam presos: pede para fechar antes.
$abertos = @(Get-Process -Name pythonw, python -ErrorAction SilentlyContinue |
    Where-Object { $p = $_.Path; $p -and @($Bases | Where-Object { $p.StartsWith($_, [StringComparison]::OrdinalIgnoreCase) }).Count })
if ($abertos.Count -gt 0) {
    Write-Host ''
    Write-Host 'O Loose PDF está aberto. Feche a janela dele (salve o que precisar) e tecle Enter.' -ForegroundColor Yellow
    Read-Host | Out-Null
}

foreach ($pasta in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
    foreach ($nome in 'Loose PDF.lnk', 'Loose PDF - Compilador.lnk', 'Super PDFReader.lnk') {
        $atalho = Join-Path $pasta $nome
        if (Test-Path -LiteralPath $atalho) { Remove-Item -LiteralPath $atalho -Force -ErrorAction SilentlyContinue }
    }
}
Write-Host 'Atalhos apagados.'

# Só o que o instalador criou (o "Abrir com" de outros programas continua como está).
foreach ($par in @(@('LoosePDF', 'Loose PDF'), @('SuperPDFReader', 'Super PDFReader'))) {
    $interno = $par[0]
    $nome = $par[1]
    Apagar-Chave "HKCU:\Software\Classes\$interno.PDF"
    Apagar-Valor 'HKCU:\Software\Classes\.pdf\OpenWithProgids' "$interno.PDF"
    Apagar-Valor 'HKCU:\Software\RegisteredApplications' $nome
    Apagar-Chave "HKCU:\Software\$interno\Capabilities"
    Apagar-Chave "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$interno"
}
foreach ($pasta in $Bases) {
    $icone = Join-Path $pasta 'loose_pdf.ico'
    if (Test-Path -LiteralPath $icone) { Remove-Item -LiteralPath $icone -Force -ErrorAction SilentlyContinue }
}
Write-Host 'O programa saiu do "Abrir com" e da lista de aplicativos.'

foreach ($pasta in $Bases) {
    $venv = Join-Path $pasta 'venv'
    if (Test-Path -LiteralPath $venv) {
        Remove-Item -LiteralPath $venv -Recurse -Force -ErrorAction SilentlyContinue
        if (Test-Path -LiteralPath $venv) {
            Write-Host "Parte das bibliotecas não saiu (algum arquivo em uso). Apague depois a pasta $venv." -ForegroundColor Yellow
        } else {
            Write-Host 'Bibliotecas apagadas.'
        }
    }
}

Write-Host ''
$resposta = Read-Host 'Apagar também as memórias do OCR e da busca e as preferências (onde você parou, cores, voz...)? (S/N)'
if ($resposta -match '^[sS]') {
    foreach ($pasta in $Bases) {
        foreach ($nome in 'ocr_cache', 'busca_cache', 'voz.ps1', 'voz_teste.ps1') {
            $item = Join-Path $pasta $nome
            if (Test-Path -LiteralPath $item) { Remove-Item -LiteralPath $item -Recurse -Force -ErrorAction SilentlyContinue }
        }
        if ((Test-Path -LiteralPath $pasta) -and -not (Get-ChildItem -LiteralPath $pasta -Force)) {
            Remove-Item -LiteralPath $pasta -Force -ErrorAction SilentlyContinue
        }
    }
    Apagar-Chave 'HKCU:\Software\LoosePDF'
    Apagar-Chave 'HKCU:\Software\SuperPDFReader'
    Write-Host 'Memórias e preferências apagadas.'
}

if ($ModoPacote) {
    # Sai da pasta antes de apagar (uma janela "dentro" da pasta impede apagar)
    Set-Location -LiteralPath $env:TEMP
    Remove-Item -LiteralPath $Projeto -Recurse -Force -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $Projeto) {
        Write-Host "Parte do programa não saiu (algum arquivo em uso). Apague depois a pasta $Projeto." -ForegroundColor Yellow
    } else {
        Write-Host 'Pasta do programa apagada.'
    }
}

Write-Host ''
Write-Host 'Pronto: o Loose PDF foi desinstalado.' -ForegroundColor Green
if ($ModoPacote) {
    Write-Host 'Para instalar de novo, use o ZIP do pacote.'
} else {
    Write-Host 'Para instalar de novo, rode o instalar.bat. Se não for usar mais, pode apagar a pasta do programa.'
}
exit 0
