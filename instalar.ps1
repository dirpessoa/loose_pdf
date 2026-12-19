# Instalador do Loose PDF (chamado pelo instalar.bat). Até a versão 0.5 o programa se chamava
# Super PDFReader: o instalador leva as bibliotecas e as memórias para o nome novo e tira os atalhos
# e registros do nome antigo.
# - Acha um Python 3.12 ou mais novo (prefere o oficial do python.org).
# - Cria um ambiente isolado FORA do Google Drive, em %LOCALAPPDATA%\LoosePDF\venv,
#   para o Drive não precisar sincronizar milhares de arquivos.
# - Instala as bibliotecas conferindo a assinatura (hash) de cada arquivo.
# - Testa a janela, o OCR (no processador e na placa de vídeo) e a busca inteligente.
# - Cria os atalhos (Área de Trabalho e menu Iniciar), põe o programa no "Abrir com" dos PDFs
#   e na lista de aplicativos do Windows (para desinstalar). Tudo só para este usuário:
#   não precisa de administrador.
#
# Modo pacote (o ZIP para compartilhar, feito pelo gerar_pacote.bat): o Python e as bibliotecas
# já vêm dentro da pasta "python" do pacote. Aí o instalador não procura Python nem baixa nada:
# copia o programa para %LOCALAPPDATA%\Programs\Loose PDF, testa e cria os atalhos.

$ErrorActionPreference = 'Continue'
# Mensagens do Python com acentos aparecem certas na tela
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'
$Projeto    = Split-Path -Parent $PSCommandPath
$Base       = Join-Path $env:LOCALAPPDATA 'LoosePDF'
$BaseAntiga = Join-Path $env:LOCALAPPDATA 'SuperPDFReader'  # nome até a versão 0.5
$Venv       = Join-Path $Base 'venv'
$VenvPy     = Join-Path $Venv 'Scripts\python.exe'
$VenvPyw    = Join-Path $Venv 'Scripts\pythonw.exe'
$Requisitos = Join-Path $Projeto 'requirements.txt'
# Python usado pelos testes, pelos atalhos e pelo "Abrir com" (no modo pacote, o que vem no pacote)
$PyExe      = $VenvPy
$PywExe     = $VenvPyw
$DestinoPacote = Join-Path $env:LOCALAPPDATA 'Programs\Loose PDF'
$ModoPacote = (Test-Path -LiteralPath (Join-Path $Projeto 'python\python.exe')) -and
              (Test-Path -LiteralPath (Join-Path $Projeto 'pacote.txt'))

function Etapa($numero, $texto) {
    Write-Host ''
    Write-Host "[$numero/4] $texto" -ForegroundColor Cyan
}

function Falhar($texto) {
    Write-Host ''
    Write-Host $texto -ForegroundColor Red
    exit 1
}

# Pergunta ao Python a versão, o executável e a pasta-base. Devolve $null se não servir.
function Ler-Python([string]$exe, [string[]]$extra) {
    try {
        $codigo = "import sys; print('%d.%d|%s|%s' % (sys.version_info[0], sys.version_info[1], sys.executable, sys.base_prefix))"
        $saida = & $exe @extra -c $codigo 2>$null
    } catch {
        return $null
    }
    if ($LASTEXITCODE -ne 0 -or -not $saida) { return $null }
    $partes = ([string]($saida | Select-Object -Last 1)).Trim().Split('|')
    if ($partes.Count -lt 3) { return $null }
    try { $versao = [version]$partes[0] } catch { return $null }
    if ($versao -lt [version]'3.12') { return $null }
    return [pscustomobject]@{
        Exe    = $partes[1]
        Versao = $partes[0]
        Conda  = (Test-Path (Join-Path $partes[2] 'conda-meta'))
    }
}

Write-Host '==============================================='
Write-Host '  Instalando o Loose PDF'
Write-Host '==============================================='

# O programa mudou de nome (Super PDFReader -> Loose PDF): a pasta com as bibliotecas e as memórias,
# fora do Google Drive, passa para o nome novo. É só uma troca de nome: nada é baixado de novo.
if ((Test-Path -LiteralPath $BaseAntiga) -and -not (Test-Path -LiteralPath $Base)) {
    Write-Host ''
    Write-Host 'O programa mudou de nome: levando as bibliotecas e as memórias para o nome novo...'
    $abertos = @(Get-Process -Name pythonw, python -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -and $_.Path.StartsWith($BaseAntiga, [StringComparison]::OrdinalIgnoreCase) })
    if ($abertos.Count -gt 0) {
        Write-Host 'O programa está aberto. Feche a janela dele (salve o que precisar) e tecle Enter.' -ForegroundColor Yellow
        Read-Host | Out-Null
    }
    try {
        Move-Item -LiteralPath $BaseAntiga -Destination $Base -ErrorAction Stop
        Write-Host "Pronto: agora fica em $Base."
    } catch {
        Falhar "Não consegui mudar o nome da pasta $BaseAntiga ($($_.Exception.Message)). Feche o programa (ou reinicie o computador) e rode o instalar.bat de novo."
    }
}

# Com o programa aberto, os arquivos ficam presos e não dá para trocar: pede para fechar antes.
function Esperar-Fechar([string]$pasta) {
    while ($true) {
        $abertos = @(Get-Process -Name pythonw, python -ErrorAction SilentlyContinue |
            Where-Object { $_.Path -and $_.Path.StartsWith($pasta, [StringComparison]::OrdinalIgnoreCase) })
        if ($abertos.Count -eq 0) { return }
        Write-Host 'O Loose PDF está aberto. Feche a janela dele (salve o que precisar) e tecle Enter.' -ForegroundColor Yellow
        Read-Host | Out-Null
    }
}

# Testa com o Python do pacote: abre a janela por alguns segundos (ela fecha sozinha).
function Testar-Pacote {
    Write-Host 'Testando: a janela do programa vai abrir e fechar sozinha...'
    Push-Location $Projeto
    & $PyExe -X faulthandler -B -m leitor --diagnostico 2>&1 | Out-Host
    $ok = ($LASTEXITCODE -eq 0)
    Pop-Location
    return $ok
}

if ($ModoPacote) {
    # ------------------------------------------------ 1 e 2. copiar o pacote
    Etapa 1 "Copiando o programa para $DestinoPacote"
    $versaoPacote = (Get-Content -LiteralPath (Join-Path $Projeto 'pacote.txt') -ErrorAction SilentlyContinue |
        Select-Object -First 1)
    if ($versaoPacote) { Write-Host $versaoPacote }
    $origem = $Projeto.TrimEnd('\')
    if ($origem.StartsWith($DestinoPacote.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
        # a cópia espelhada apagaria a própria pasta extraída no meio do caminho
        Falhar "O ZIP foi extraído dentro da pasta onde o programa é instalado. Extraia em outro lugar (por exemplo, em Downloads) e rode o instalar.bat de lá."
    }
    if ($origem -ne $DestinoPacote.TrimEnd('\')) {
        Esperar-Fechar $DestinoPacote
        New-Item -ItemType Directory -Force -Path $DestinoPacote | Out-Null
        # /MIR deixa a pasta igual ao pacote (sai o que era da versão anterior); a pasta logs fica.
        robocopy $origem $DestinoPacote /MIR /XD logs /R:2 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Host
        if ($LASTEXITCODE -ge 8) {
            Falhar "Não consegui copiar o programa para $DestinoPacote (código $LASTEXITCODE). Veja as mensagens acima."
        }
        $Projeto = $DestinoPacote
    } else {
        Write-Host 'O programa já está na pasta certa; vou só refazer os testes e os atalhos.'
    }
    # Arquivos vindos de um ZIP baixado da internet ganham uma marca que faz o Windows perguntar
    # a cada uso. A cópia instalada fica sem ela (o pacote já foi conferido ao ser montado).
    Get-ChildItem -LiteralPath $Projeto -Recurse -File -ErrorAction SilentlyContinue |
        Unblock-File -ErrorAction SilentlyContinue
    $PyExe  = Join-Path $Projeto 'python\python.exe'
    $PywExe = Join-Path $Projeto 'python\pythonw.exe'

    Etapa 2 'Testando o programa (o Python e as bibliotecas vieram no pacote; nada é baixado)'
    if (-not (Testar-Pacote)) {
        Falhar 'O programa não abriu. Rode o diagnostico.bat da pasta do programa e mande o arquivo logs\diagnostico.txt.'
    }
    Write-Host 'Teste OK: o programa abriu.' -ForegroundColor Green

    # Instalação antiga, feita com o Python do computador: as bibliotecas dela não servem mais.
    if (Test-Path -LiteralPath $Venv) {
        Write-Host ''
        Write-Host "Achei as bibliotecas de uma instalação anterior em $Venv (cerca de 500 MB)."
        $resposta = Read-Host 'O pacote não precisa delas. Apagar? (S/N)'
        if ($resposta -match '^[sS]') {
            Esperar-Fechar $Venv
            Remove-Item -LiteralPath $Venv -Recurse -Force -ErrorAction SilentlyContinue
            if (Test-Path -LiteralPath $Venv) {
                Write-Host "Parte não saiu (algum arquivo em uso). Apague depois a pasta $Venv." -ForegroundColor Yellow
            } else {
                Write-Host 'Bibliotecas antigas apagadas.'
            }
        }
    }
    Etapa 3 'Testando o OCR e a busca inteligente'
} else {
# ---------------------------------------------------------------- 1. Python
Etapa 1 'Procurando o Python 3.12 ou mais novo'
$candidatos = New-Object System.Collections.ArrayList
[void]$candidatos.Add(@('py', '-3'))
foreach ($v in '314', '313', '312') {
    [void]$candidatos.Add(@((Join-Path $env:LOCALAPPDATA "Programs\Python\Python$v\python.exe")))
    [void]$candidatos.Add(@((Join-Path $env:ProgramFiles "Python$v\python.exe")))
}
[void]$candidatos.Add(@('python'))
[void]$candidatos.Add(@((Join-Path $env:USERPROFILE 'anaconda3\python.exe')))
[void]$candidatos.Add(@((Join-Path $env:USERPROFILE 'miniconda3\python.exe')))

$oficial = $null
$conda = $null
foreach ($c in $candidatos) {
    $exe = $c[0]
    $extra = @()
    if ($c.Count -gt 1) { $extra = @($c[1..($c.Count - 1)]) }
    if ($exe.Contains('\') -and -not (Test-Path $exe)) { continue }
    $info = Ler-Python $exe $extra
    if ($null -eq $info) { continue }
    if ($info.Conda) {
        if ($null -eq $conda) { $conda = $info }
    } else {
        $oficial = $info
        break
    }
}

if (($null -eq $oficial) -and ($null -eq $conda)) {
    Write-Host 'Não encontrei o Python 3.12 ou mais novo.'
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        $resposta = Read-Host 'Posso instalar o Python 3.13 oficial (python.org) pelo winget? (S/N)'
        if ($resposta -match '^[sS]') {
            winget install -e --id Python.Python.3.13 --scope user --accept-package-agreements --accept-source-agreements | Out-Host
            $oficial = Ler-Python (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe') @()
        }
    }
    if ($null -eq $oficial) {
        Falhar 'Instale o Python pelo site https://www.python.org/downloads/ e rode o instalar.bat de novo.'
    }
}

$py = $oficial
if ($null -eq $py) { $py = $conda }

# Ambiente antigo com Python velho demais (menos de 3.12): começa do zero.
if ((Test-Path $VenvPy) -and ($null -eq (Ler-Python $VenvPy @()))) {
    Write-Host 'O ambiente antigo usa um Python antigo demais para o OCR; vou refazê-lo.'
    Remove-Item -Recurse -Force $Venv -ErrorAction SilentlyContinue
}

# Se o ambiente antigo foi feito com outro Python (por exemplo, o do Anaconda), começa do zero.
$cfg = Join-Path $Venv 'pyvenv.cfg'
if ((Test-Path $cfg) -and -not $py.Conda) {
    $antigo = (Get-Content $cfg | Where-Object { $_ -match '^home\s*=' }) -replace '^home\s*=\s*', ''
    if ($antigo -and -not ($py.Exe.ToLower().StartsWith($antigo.Trim().ToLower()))) {
        Write-Host 'O ambiente antigo foi feito com outro Python; vou refazê-lo.'
        Remove-Item -Recurse -Force $Venv -ErrorAction SilentlyContinue
    }
}
Write-Host "Usando o Python $($py.Versao): $($py.Exe)"
if ($py.Conda) {
    Write-Host 'É o Python do Anaconda. Vou usar um modo de instalação compatível com ele.' -ForegroundColor Yellow
}

# Cria o ambiente isolado e instala as bibliotecas com o Python escolhido.
function Montar-Ambiente($py) {
    Etapa 2 "Preparando o ambiente isolado em $Venv"
    if (Test-Path $VenvPy) {
        Write-Host 'O ambiente já existe; vou reaproveitar.'
    } else {
        New-Item -ItemType Directory -Force -Path $Base | Out-Null
        if ($py.Conda) {
            # Com o Python do Anaconda, o pip de dentro do ambiente não consegue baixar
            # (falta uma DLL de rede). O pip do próprio Anaconda faz a instalação.
            & $py.Exe -m venv --without-pip $Venv
        } else {
            & $py.Exe -m venv $Venv
        }
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path $VenvPy)) {
            Falhar 'Não consegui criar o ambiente isolado.'
        }
    }

    Etapa 3 'Baixando e conferindo as bibliotecas (cerca de 150 MB na primeira vez; depois, só o que falta)'
    # Desde a versão 0.3 o OCR usa o onnxruntime-directml (também roda na placa de vídeo).
    # Ele substitui o onnxruntime comum: os dois juntos se atrapalham, então o comum sai antes.
    $opcoes = @('-m', 'pip', 'install', '--disable-pip-version-check', '--require-hashes', '--only-binary=:all:')
    if ($py.Conda) {
        $destino = Join-Path $Venv 'Lib\site-packages'
        $antigos = @(Get-ChildItem -Path $destino -Filter 'onnxruntime-*.dist-info' -Directory -ErrorAction SilentlyContinue)
        if ($antigos.Count -gt 0) {
            Write-Host 'Trocando o onnxruntime comum pela versão que também usa a placa de vídeo...'
            Remove-Item -Recurse -Force (Join-Path $destino 'onnxruntime') -ErrorAction SilentlyContinue
            $antigos | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
            Get-ChildItem -Path $destino -Filter 'onnxruntime_directml-*.dist-info' -Directory -ErrorAction SilentlyContinue |
                Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        }
        & $py.Exe @opcoes --upgrade --target $destino -r $Requisitos
    } else {
        & $VenvPy -m pip show onnxruntime *> $null
        if ($LASTEXITCODE -eq 0) {
            Write-Host 'Trocando o onnxruntime comum pela versão que também usa a placa de vídeo...'
            # sai também o directml, se houver, para ele voltar inteiro logo abaixo
            & $VenvPy -m pip uninstall --disable-pip-version-check -y onnxruntime onnxruntime-directml | Out-Host
        }
        & $VenvPy @opcoes -r $Requisitos
    }
    if ($LASTEXITCODE -ne 0) {
        Falhar 'A instalação das bibliotecas falhou. Veja as mensagens acima.'
    }
}

# Abre o programa por alguns segundos (a janela fecha sozinha) para ver se tudo funciona.
function Testar-Programa {
    Write-Host 'Testando: a janela do programa vai abrir e fechar sozinha...'
    Push-Location $Projeto
    # Out-Host: mostra a saída sem misturá-la com o resultado da função
    & $PyExe -X faulthandler -B -m leitor --diagnostico 2>&1 | Out-Host
    $ok = ($LASTEXITCODE -eq 0)
    Pop-Location
    return $ok
}

# Instala o Python oficial (python.org) pelo winget, com a permissão da pessoa.
function Instalar-PythonOficial {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Write-Host 'O winget não está disponível neste computador.' -ForegroundColor Yellow
        return $null
    }
    $resposta = Read-Host 'Posso instalar o Python 3.13 oficial (python.org) pelo winget? (S/N)'
    if ($resposta -notmatch '^[sS]') { return $null }
    winget install -e --id Python.Python.3.13 --scope user --accept-package-agreements --accept-source-agreements | Out-Host
    return (Ler-Python (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe') @())
}

Montar-Ambiente $py
$funcionou = Testar-Programa

if (-not $funcionou -and $py.Conda) {
    Write-Host ''
    Write-Host 'O programa não abriu com o Python do Anaconda.' -ForegroundColor Yellow
    Write-Host 'O Anaconda traz arquivos próprios do Windows (DLLs) que entram em conflito com a parte visual.'
    Write-Host 'A solução é usar o Python oficial, só para este programa. O Anaconda continua igual.'
    $oficial = Instalar-PythonOficial
    if ($null -eq $oficial) {
        Falhar 'Sem o Python oficial não dá para seguir. Instale pelo site https://www.python.org/downloads/ e rode o instalar.bat de novo.'
    }
    Write-Host "Refazendo o ambiente com o Python oficial $($oficial.Versao)..."
    Remove-Item -Recurse -Force $Venv -ErrorAction SilentlyContinue
    $py = $oficial
    Montar-Ambiente $py
    $funcionou = Testar-Programa
}

if (-not $funcionou) {
    Falhar 'O programa ainda não abre. Rode o diagnostico.bat e me mande o arquivo logs\diagnostico.txt.'
}
Write-Host 'Teste OK: o programa abriu.' -ForegroundColor Green
}  # fim do modo normal (com o Python do computador)

# Testa o OCR: confere os modelos (impressão digital), lê uma página de teste no
# processador e, se houver, na placa de vídeo. A placa só fica ligada se ler igual
# e mais rápido (dá para mudar depois no menu OCR).
Write-Host ''
Write-Host 'Testando o OCR (leitura de texto em imagens) no processador e na placa de vídeo...'
Push-Location $Projeto
& $PyExe -B -m leitor.ocr.verificar --gravar 2>&1 | Out-Host
$ocrOk = ($LASTEXITCODE -eq 0)
Pop-Location
if ($ocrOk) {
    Write-Host 'Teste do OCR OK.' -ForegroundColor Green
} else {
    Write-Host 'O leitor funciona, mas o OCR não passou no teste.' -ForegroundColor Yellow
    Write-Host 'Rode o diagnostico.bat e me mande o arquivo logs\diagnostico.txt.' -ForegroundColor Yellow
}

# Testa a busca inteligente: confere o dicionário de sinônimos e o modelo de significado.
Write-Host ''
Write-Host 'Testando a busca inteligente (variações, sinônimos e significado)...'
Push-Location $Projeto
& $PyExe -B -m leitor.busca.verificar 2>&1 | Out-Host
$buscaOk = ($LASTEXITCODE -eq 0)
Pop-Location
if ($buscaOk) {
    Write-Host 'Teste da busca OK.' -ForegroundColor Green
} else {
    Write-Host 'O leitor funciona, mas a busca inteligente não passou no teste.' -ForegroundColor Yellow
    Write-Host 'Rode o diagnostico.bat e me mande o arquivo logs\diagnostico.txt.' -ForegroundColor Yellow
}

# ------------------------------------------------ 4. atalhos e Windows
Etapa 4 'Criando os atalhos e avisando o Windows que o programa abre PDFs'
$Abridor = Join-Path $Projeto 'abrir.pyw'
# O ícone vai também para a pasta do programa no computador (fora do Google Drive): o Windows desenha
# os ícones dos PDFs e dos atalhos logo ao entrar, às vezes antes de o Google Drive aparecer.
$IconeProjeto = Join-Path $Projeto 'loose_pdf.ico'
$Icone = Join-Path $Base 'loose_pdf.ico'
try {
    Copy-Item -LiteralPath $IconeProjeto -Destination $Icone -Force -ErrorAction Stop
} catch {
    Write-Host "Não consegui copiar o ícone para $Base ($($_.Exception.Message)); uso o da pasta do programa." -ForegroundColor Yellow
    $Icone = $IconeProjeto
}
$Versao  = '0'
$linhaVersao = Get-Content (Join-Path $Projeto 'leitor\__init__.py') -ErrorAction SilentlyContinue |
    Where-Object { $_ -match '__version__' } | Select-Object -First 1
if ($linhaVersao -match '"([^"]+)"') { $Versao = $Matches[1] }

function Criar-Atalho([string]$pasta, [string]$nome = 'Loose PDF', [string]$script = '',
                      [string]$descricao = 'Loose PDF - leitor e organizador de PDFs') {
    if (-not $script) { $script = $Abridor }
    $shell = New-Object -ComObject WScript.Shell
    $atalho = $shell.CreateShortcut((Join-Path $pasta "$nome.lnk"))
    $atalho.TargetPath = $PywExe
    $atalho.Arguments = '-B "' + $script + '"'
    $atalho.WorkingDirectory = $Projeto
    $atalho.IconLocation = $Icone
    $atalho.Description = $descricao
    $atalho.Save()
}

# Tira os atalhos e os registros do nome antigo (Super PDFReader), para não aparecer duplicado.
function Remover-NomeAntigo {
    $removeu = $false
    foreach ($pasta in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
        $atalho = Join-Path $pasta 'Super PDFReader.lnk'
        if (Test-Path -LiteralPath $atalho) {
            Remove-Item -LiteralPath $atalho -Force -ErrorAction SilentlyContinue
            $removeu = $true
        }
    }
    foreach ($chave in @('HKCU:\Software\Classes\SuperPDFReader.PDF', 'HKCU:\Software\SuperPDFReader\Capabilities',
                         'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\SuperPDFReader')) {
        if (Test-Path -LiteralPath $chave) {
            Remove-Item -LiteralPath $chave -Recurse -Force -ErrorAction SilentlyContinue
            $removeu = $true
        }
    }
    $valores = @(
        @('HKCU:\Software\Classes\.pdf\OpenWithProgids', 'SuperPDFReader.PDF'),
        @('HKCU:\Software\RegisteredApplications', 'Super PDFReader')
    )
    foreach ($par in $valores) {
        $chave = $par[0]
        $nome = $par[1]
        if ((Test-Path -LiteralPath $chave) -and ($null -ne (Get-ItemProperty -LiteralPath $chave -Name $nome -ErrorAction SilentlyContinue))) {
            Remove-ItemProperty -LiteralPath $chave -Name $nome -ErrorAction SilentlyContinue
            $removeu = $true
        }
    }
    return $removeu
}

# Cria a chave só se ela não existe (New-Item -Force numa chave que já existe apagaria o que há nela).
function Garantir-Chave([string]$chave) {
    if (-not (Test-Path -LiteralPath $chave)) { New-Item -Path $chave -Force | Out-Null }
}

function Definir-Valor([string]$chave, [string]$nome, $valor, [string]$tipo = 'String') {
    Garantir-Chave $chave
    New-ItemProperty -LiteralPath $chave -Name $nome -Value $valor -PropertyType $tipo -Force | Out-Null
}

# Qual programa abre os PDFs (o Windows guarda a escolha em UserChoice; versões novas, em UserChoiceLatest)
function Leitor-Padrao {
    foreach ($nome in 'UserChoiceLatest', 'UserChoice') {
        try {
            $escolha = Get-ItemProperty -LiteralPath "HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\$nome" -ErrorAction Stop
            if ($escolha.ProgId) { return [string]$escolha.ProgId }
        } catch { }
    }
    return $null
}

# Antes de tirar o nome antigo: ele era o leitor padrão de PDF? (aí o Windows pede para escolher de novo)
$eraPadrao = ((Leitor-Padrao) -eq 'SuperPDFReader.PDF')
try {
    if (Remover-NomeAntigo) { Write-Host 'Atalhos e registros do nome antigo (Super PDFReader) apagados.' }
} catch {
    Write-Host "Não consegui apagar tudo do nome antigo ($($_.Exception.Message))." -ForegroundColor Yellow
}

try {
    Criar-Atalho ([Environment]::GetFolderPath('Desktop'))
    Criar-Atalho ([Environment]::GetFolderPath('Programs'))
    # o Compilador (junta os PDFs de cada subpasta num .md): só no menu Iniciar
    $compilar = Join-Path $Projeto 'compilar.pyw'
    if (Test-Path -LiteralPath $compilar) {
        Criar-Atalho ([Environment]::GetFolderPath('Programs')) 'Loose PDF - Compilador' $compilar `
            'Junta os PDFs de cada subpasta num arquivo Markdown (.md)'
    }
    Write-Host 'Atalhos criados na Área de Trabalho e no menu Iniciar (e o do Compilador, no menu Iniciar).'
} catch {
    Write-Host "Não consegui criar os atalhos ($($_.Exception.Message)). Use o abrir.bat." -ForegroundColor Yellow
}

# "Abrir com" dos PDFs, "Aplicativos padrão" e "Aplicativos instalados", só para este usuário.
# O Windows não deixa um programa virar o leitor padrão sozinho: essa escolha é sempre sua.
$integrado = $false
try {
    $classes = 'HKCU:\Software\Classes'
    $progid = "$classes\LoosePDF.PDF"
    Garantir-Chave "$progid\shell\open\command"
    Set-Item -LiteralPath $progid -Value 'Documento PDF (Loose PDF)'
    Garantir-Chave "$progid\DefaultIcon"
    Set-Item -LiteralPath "$progid\DefaultIcon" -Value ($Icone + ',0')
    Definir-Valor "$progid\shell\open" 'FriendlyAppName' 'Loose PDF'
    Set-Item -LiteralPath "$progid\shell\open\command" -Value ('"' + $PywExe + '" -B "' + $Abridor + '" "%1"')
    Definir-Valor "$classes\.pdf\OpenWithProgids" 'LoosePDF.PDF' ''

    $capacidades = 'HKCU:\Software\LoosePDF\Capabilities'
    Definir-Valor $capacidades 'ApplicationName' 'Loose PDF'
    Definir-Valor $capacidades 'ApplicationDescription' 'Leitor e organizador de PDFs que funciona sem internet'
    Definir-Valor $capacidades 'ApplicationIcon' ($Icone + ',0')
    Definir-Valor "$capacidades\FileAssociations" '.pdf' 'LoosePDF.PDF'
    Definir-Valor 'HKCU:\Software\RegisteredApplications' 'Loose PDF' 'Software\LoosePDF\Capabilities'

    $desinstalar = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\LoosePDF'
    Definir-Valor $desinstalar 'DisplayName' 'Loose PDF'
    Definir-Valor $desinstalar 'DisplayVersion' $Versao
    Definir-Valor $desinstalar 'Publisher' 'Loose PDF (uso pessoal)'
    Definir-Valor $desinstalar 'DisplayIcon' $Icone
    Definir-Valor $desinstalar 'InstallLocation' $Projeto
    Definir-Valor $desinstalar 'UninstallString' ('"' + (Join-Path $Projeto 'desinstalar.bat') + '"')
    Definir-Valor $desinstalar 'NoModify' 1 'DWord'
    Definir-Valor $desinstalar 'NoRepair' 1 'DWord'
    if ($ModoPacote) {
        # tamanho mostrado em Configurações > Aplicativos (em KB)
        $bytes = (Get-ChildItem -LiteralPath $Projeto -Recurse -File -ErrorAction SilentlyContinue |
            Measure-Object -Property Length -Sum).Sum
        if ($bytes) { Definir-Valor $desinstalar 'EstimatedSize' ([int]($bytes / 1KB)) 'DWord' }
    }
    $integrado = $true
    Write-Host 'O programa agora aparece no "Abrir com" dos PDFs e em Configurações > Aplicativos.'
} catch {
    Write-Host "Não consegui registrar o programa no Windows ($($_.Exception.Message))." -ForegroundColor Yellow
    Write-Host 'Ele funciona do mesmo jeito pelos atalhos.' -ForegroundColor Yellow
}
# Avisa o Explorer de que as associações mudaram e refaz a memória de ícones do Windows,
# para os PDFs e os atalhos mostrarem o ícone novo sem precisar reiniciar.
function Atualizar-Icones {
    try {
        if (-not ('LoosePDF.Shell' -as [type])) {
            Add-Type -Namespace LoosePDF -Name Shell -ErrorAction Stop -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("shell32.dll")]
public static extern void SHChangeNotify(int eventId, int flags, System.IntPtr item1, System.IntPtr item2);
'@
        }
        [LoosePDF.Shell]::SHChangeNotify(0x08000000, 0, [System.IntPtr]::Zero, [System.IntPtr]::Zero)
    } catch { }
    $ie4 = Join-Path $env:SystemRoot 'System32\ie4uinit.exe'
    if (Test-Path -LiteralPath $ie4) {
        try { Start-Process -FilePath $ie4 -ArgumentList '-show' -WindowStyle Hidden -Wait -ErrorAction Stop } catch { }
    }
}

if ($integrado) {
    Atualizar-Icones
    Write-Host ''
    if ((Leitor-Padrao) -eq 'LoosePDF.PDF') {
        Write-Host 'O Loose PDF já é o seu leitor padrão de PDF. Os ícones dos PDFs foram atualizados.'
    } else {
        if ($eraPadrao) {
            Write-Host 'O Super PDFReader era o seu leitor padrão de PDF. Com o nome novo, o Windows pede para escolher de novo.' -ForegroundColor Yellow
        }
        $resposta = Read-Host 'Quer usar o Loose PDF como leitor padrão de PDF? Abro a tela do Windows para você escolher (S/N)'
        if ($resposta -match '^[sS]') {
            Write-Host 'Na tela que vai abrir, em ".pdf", escolha "Loose PDF".'
            Start-Process 'ms-settings:defaultapps?registeredAppUser=Loose%20PDF'
            Read-Host 'Depois de escolher, volte aqui e tecle Enter (aí os ícones dos PDFs são atualizados)' | Out-Null
            Atualizar-Icones
        }
    }
}

Write-Host ''
if ($ModoPacote) {
    Write-Host 'Pronto! Abra pelo atalho "Loose PDF" (Área de Trabalho ou menu Iniciar)' -ForegroundColor Green
    Write-Host 'ou com o botão direito num PDF > Abrir com.' -ForegroundColor Green
    Write-Host "O programa ficou em $Projeto." -ForegroundColor Green
    Write-Host 'A pasta que você extraiu do ZIP e o próprio ZIP já podem ser apagados.' -ForegroundColor Green
    Write-Host 'Para desinstalar: Configurações > Aplicativos > Loose PDF > Desinstalar.' -ForegroundColor Green
} else {
    Write-Host 'Pronto! Abra pelo atalho "Loose PDF" (Área de Trabalho ou menu Iniciar),' -ForegroundColor Green
    Write-Host 'pelo arquivo abrir.bat desta pasta ou com o botão direito num PDF > Abrir com.' -ForegroundColor Green
    Write-Host 'Para desinstalar: Configurações > Aplicativos, ou o desinstalar.bat desta pasta.' -ForegroundColor Green
}
exit 0
