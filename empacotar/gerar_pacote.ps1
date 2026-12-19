# Monta o pacote do Loose PDF para compartilhar: um ZIP com o programa, o Python oficial e as
# bibliotecas, tudo já conferido. Quem recebe não precisa de internet nem de Python instalado.
# Rode pelo gerar_pacote.bat (na pasta do programa), num computador onde o Loose PDF já está
# instalado: o pip do ambiente do programa é que baixa as bibliotecas para o pacote.
#
# Segurança:
# - O Python vem do python.org e é conferido duas vezes: pela impressão digital (SHA-256) publicada
#   na página da versão e pela assinatura digital da Python Software Foundation nos arquivos.
# - As bibliotecas são conferidas pelo hash de cada arquivo (requirements.txt), como no instalador.
# - A DLL de sistema que vai junto (Visual C++) precisa ter a assinatura digital da Microsoft.
# - O pacote é montado fora do Google Drive e leva só uma lista fixa de arquivos: nada de logs,
#   testes ou arquivos pessoais.
# - Ao final, os testes do programa rodam com o próprio pacote, antes de criar o ZIP.
#
# Com -SoMontar (usado pelo gerar_msix.ps1): monta e testa a pasta, mas não cria o ZIP; a pasta fica
# em %LOCALAPPDATA%\LoosePDF\pacote\montagem, para o pacote da Microsoft Store.
param([switch]$SoMontar)

$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'
$ProgressPreference = 'SilentlyContinue'   # sem a barra de progresso, o download fica bem mais rápido
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

# Python oficial: versão 3.14.10, lançada em 25/10/2026. A impressão digital abaixo é a publicada em
# https://www.python.org/downloads/release/python-31410/ (Windows embeddable package, 64-bit).
$PythonVersao = '3.14.10'
$PythonCurto  = '314'
$PythonSha256 = '90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159'
$PythonUrl    = "https://www.python.org/ftp/python/$PythonVersao/python-$PythonVersao-embed-amd64.zip"

$Projeto    = Split-Path -Parent (Split-Path -Parent $PSCommandPath)
$Base       = Join-Path $env:LOCALAPPDATA 'LoosePDF'
$Trabalho   = Join-Path $Base 'pacote'          # fora do Google Drive
$Downloads  = Join-Path $Trabalho 'downloads'
$Montagem   = Join-Path $Trabalho 'montagem'
$VenvPy     = Join-Path $Base 'venv\Scripts\python.exe'
$Requisitos = Join-Path $Projeto 'requirements.txt'
$Saida      = Join-Path $Projeto 'pacotes'

# Só estes arquivos e pastas do programa entram no pacote.
$PastasDoPrograma = @('leitor', 'modelos')
$ArquivosDoPrograma = @('abrir.pyw', 'abrir.bat', 'compilar.pyw', 'compilar.bat', 'loose_pdf.ico', 'LEIA-ME.md', 'LICENSE',
                        'instalar.bat', 'instalar.ps1', 'desinstalar.bat', 'desinstalar.ps1', 'diagnostico.bat')
$ArquivosDoPacote = @('COMO INSTALAR.txt', 'LICENCAS.txt')   # da pasta empacotar
# Partes do Qt que o programa não usa (ferramentas de programador, telas em QML, código-fonte)
$SobrasDoQt = @('qml', 'metatypes', 'include', 'typesystems', 'glue', 'doc', 'lib', 'scripts')

function Etapa($numero, $texto) {
    Write-Host ''
    Write-Host "[$numero/6] $texto" -ForegroundColor Cyan
}

function Falhar($texto) {
    Write-Host ''
    Write-Host $texto -ForegroundColor Red
    Write-Host 'O pacote não foi criado.' -ForegroundColor Red
    exit 1
}

function Hash([string]$arquivo) {
    return (Get-FileHash -LiteralPath $arquivo -Algorithm SHA256).Hash.ToLowerInvariant()
}

# Confere a assinatura digital do Windows (Authenticode): válida e de um dos donos esperados.
function Conferir-Assinatura([string]$arquivo, [string[]]$donos) {
    $assinatura = Get-AuthenticodeSignature -LiteralPath $arquivo
    $quem = ''
    if ($assinatura.SignerCertificate) { $quem = $assinatura.SignerCertificate.Subject }
    $donoCerto = @($donos | Where-Object { $quem -match ('(^|, )(CN|O)=' + [regex]::Escape($_) + '(,|$)') }).Count -gt 0
    if ($assinatura.Status -ne 'Valid' -or -not $donoCerto) {
        Falhar "A assinatura digital de $(Split-Path -Leaf $arquivo) não confere (situação: $($assinatura.Status); assinado por: $quem). Parei."
    }
}

$Versao = '0'
$linhaVersao = Get-Content (Join-Path $Projeto 'leitor\__init__.py') -ErrorAction SilentlyContinue |
    Where-Object { $_ -match '__version__' } | Select-Object -First 1
if ($linhaVersao -match '"([^"]+)"') { $Versao = $Matches[1] }
$Nome         = "Loose PDF $Versao"
$Pasta        = Join-Path $Montagem $Nome
$PyPasta      = Join-Path $Pasta 'python'
$PyPacote     = Join-Path $PyPasta 'python.exe'
$SitePackages = Join-Path $PyPasta 'Lib\site-packages'

Write-Host '==============================================='
Write-Host "  Montando o pacote: $Nome"
Write-Host '==============================================='
if (-not (Test-Path -LiteralPath $VenvPy)) {
    Falhar 'Rode o instalar.bat antes: o gerar_pacote usa o pip do ambiente do programa para baixar as bibliotecas.'
}

# ---------------------------------------------------------------- 1. Python oficial
Etapa 1 "Python oficial $PythonVersao (python.org)"
New-Item -ItemType Directory -Force -Path $Downloads | Out-Null
$zipPython = Join-Path $Downloads "python-$PythonVersao-embed-amd64.zip"
if ((Test-Path -LiteralPath $zipPython) -and ((Hash $zipPython) -ne $PythonSha256)) {
    Remove-Item -LiteralPath $zipPython -Force
}
if (-not (Test-Path -LiteralPath $zipPython)) {
    Write-Host "Baixando $PythonUrl"
    try {
        Invoke-WebRequest -Uri $PythonUrl -OutFile $zipPython -UseBasicParsing -ErrorAction Stop
    } catch {
        Falhar "Não consegui baixar o Python ($($_.Exception.Message))."
    }
}
$hashPython = Hash $zipPython
if ($hashPython -ne $PythonSha256) {
    Remove-Item -LiteralPath $zipPython -Force -ErrorAction SilentlyContinue
    Falhar "A impressão digital do Python baixado não confere com a publicada no python.org (veio $hashPython). Nada foi usado."
}
Write-Host 'Impressão digital (SHA-256) confere com a publicada no python.org.' -ForegroundColor Green

if (Test-Path -LiteralPath $Montagem) { Remove-Item -LiteralPath $Montagem -Recurse -Force }
New-Item -ItemType Directory -Force -Path $PyPasta | Out-Null
Expand-Archive -LiteralPath $zipPython -DestinationPath $PyPasta -Force
if (-not (Test-Path -LiteralPath $PyPacote)) { Falhar 'Não consegui extrair o Python.' }
foreach ($arquivo in 'python.exe', 'pythonw.exe', "python$PythonCurto.dll") {
    Conferir-Assinatura (Join-Path $PyPasta $arquivo) @('Python Software Foundation')
}
Write-Host 'Assinatura digital da Python Software Foundation confere.' -ForegroundColor Green
# Onde o Python procura módulos: a biblioteca padrão, a própria pasta, as bibliotecas do programa
# e a pasta do programa (..). Sem "import site": não lê nada de fora do pacote (nem variáveis de
# ambiente, nem o registro, nem bibliotecas de outro Python instalado no computador).
Set-Content -LiteralPath (Join-Path $PyPasta "python$PythonCurto._pth") -Encoding ASCII `
    -Value @("python$PythonCurto.zip", '.', 'Lib\site-packages', '..')

# ---------------------------------------------------------------- 2. bibliotecas
Etapa 2 'Bibliotecas (cada arquivo conferido pelo hash; cerca de 150 MB, menos se já estiverem na memória do pip)'
New-Item -ItemType Directory -Force -Path $SitePackages | Out-Null
& $VenvPy -m pip install --disable-pip-version-check --no-warn-script-location --no-compile `
    --require-hashes --only-binary=:all: --platform win_amd64 --python-version 3.14 --implementation cp `
    --target $SitePackages -r $Requisitos | Out-Host
if ($LASTEXITCODE -ne 0) { Falhar 'A instalação das bibliotecas no pacote falhou. Veja as mensagens acima.' }

# Atalhos de linha de comando que o pip cria apontam para o Python deste computador: não servem no
# pacote. "share" é o manual de uma ferramenta do sympy.
foreach ($sobra in 'bin', 'share') {
    Remove-Item -LiteralPath (Join-Path $SitePackages $sobra) -Recurse -Force -ErrorAction SilentlyContinue
}
$Qt = Join-Path $SitePackages 'PySide6'
Get-ChildItem -LiteralPath $Qt -File -ErrorAction SilentlyContinue |
    Where-Object { $_.Extension -in '.exe', '.lib', '.pyi' } | Remove-Item -Force
foreach ($sobra in $SobrasDoQt) {
    Remove-Item -LiteralPath (Join-Path $Qt $sobra) -Recurse -Force -ErrorAction SilentlyContinue
}
# Bibliotecas do Visual C++ (Microsoft) ao lado do python.exe: o OCR (onnxruntime) precisa delas, e um
# computador novo pode não ter. Vêm dentro do PySide6 (já conferido pelo hash) e só vão se a assinatura
# digital for válida: da Microsoft ou da The Qt Company, que assina de novo as que distribui.
$Shiboken = Join-Path $SitePackages 'shiboken6'
Get-ChildItem -LiteralPath $Shiboken -Filter '*.dll' -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -match '^(msvcp140|concrt140|vcruntime140|vcomp140)' } | ForEach-Object {
        $alvo = Join-Path $PyPasta $_.Name
        if (-not (Test-Path -LiteralPath $alvo)) {
            Conferir-Assinatura $_.FullName @('Microsoft Corporation', 'The QT Company Oy')
            Copy-Item -LiteralPath $_.FullName -Destination $alvo
        }
    }
Write-Host 'Bibliotecas prontas.' -ForegroundColor Green

# ---------------------------------------------------------------- 3. programa
Etapa 3 'Arquivos do programa'
# Atenção: o PowerShell não diferencia maiúsculas nos nomes de variáveis ($Pasta e $pasta são a mesma).
foreach ($subpasta in $PastasDoPrograma) {
    # docling: a IA de páginas difíceis ainda não está pronta para os outros
    robocopy (Join-Path $Projeto $subpasta) (Join-Path $Pasta $subpasta) /E /XD __pycache__ docling /XF *.pyc `
        /R:2 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Host
    if ($LASTEXITCODE -ge 8) { Falhar "Não consegui copiar a pasta $subpasta (código $LASTEXITCODE)." }
}
if (-not (Test-Path -LiteralPath (Join-Path $Pasta 'leitor\__init__.py'))) {
    Falhar "A pasta do programa não chegou ao pacote ($Pasta)."
}
foreach ($arquivo in $ArquivosDoPrograma) {
    Copy-Item -LiteralPath (Join-Path $Projeto $arquivo) -Destination $Pasta -ErrorAction Stop
}
foreach ($arquivo in $ArquivosDoPacote) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $arquivo) -Destination $Pasta -ErrorAction Stop
}
# A marca do pacote: com ela (e a pasta python), o instalar.bat sabe que não precisa baixar nada.
$hoje = Get-Date -Format 'dd/MM/yyyy'
Set-Content -LiteralPath (Join-Path $Pasta 'pacote.txt') -Encoding UTF8 -Value @(
    "Loose PDF $Versao - pacote montado em $hoje, com o Python $PythonVersao (python.org)"
)
Write-Host 'Programa copiado.' -ForegroundColor Green

# ---------------------------------------------------------------- 4. testes com o próprio pacote
Etapa 4 'Testando o pacote (a janela do programa abre e fecha sozinha)'
Push-Location $Pasta
& $PyPacote -X faulthandler -B -m leitor --diagnostico 2>&1 | Out-Host
$okJanela = ($LASTEXITCODE -eq 0)
& $PyPacote -B -m leitor.ocr.verificar 2>&1 | Out-Host
$okOcr = ($LASTEXITCODE -eq 0)
& $PyPacote -B -m leitor.busca.verificar 2>&1 | Out-Host
$okBusca = ($LASTEXITCODE -eq 0)
Pop-Location
# os testes gravam registros na pasta logs do pacote: não vão para o ZIP
Remove-Item -LiteralPath (Join-Path $Pasta 'logs') -Recurse -Force -ErrorAction SilentlyContinue
if (-not $okJanela) { Falhar 'O programa não abriu com o Python do pacote. Mande as mensagens acima.' }
if (-not $okOcr)    { Falhar 'O OCR não passou no teste com o pacote. Mande as mensagens acima.' }
if (-not $okBusca)  { Falhar 'A busca inteligente não passou no teste com o pacote. Mande as mensagens acima.' }
Write-Host 'Janela, OCR e busca funcionam com o pacote.' -ForegroundColor Green

# ---------------------------------------------------------------- 5. abrir mais rápido
Etapa 5 'Preparando o programa para abrir mais rápido'
# O programa roda sem gravar arquivos .pyc (opção -B). Sem eles prontos, cada abertura recompilaria
# as bibliotecas. "unchecked-hash": valem mesmo que o ZIP mude a data dos arquivos.
# O sympy e o mpmath ficam de fora: vêm com o onnxruntime, mas o programa não usa.
& $PyPacote -m compileall -q -j 0 --invalidation-mode unchecked-hash -x '[\\/](sympy|mpmath)[\\/]' `
    $SitePackages (Join-Path $Pasta 'leitor') 2>&1 | Out-Null
Write-Host 'Pronto.' -ForegroundColor Green

if ($SoMontar) {
    Write-Host ''
    Write-Host "Pasta montada: $Pasta" -ForegroundColor Green
    exit 0
}

# ---------------------------------------------------------------- 6. ZIP
Etapa 6 'Criando o ZIP'
New-Item -ItemType Directory -Force -Path $Saida | Out-Null
$Zip = Join-Path $Saida "$Nome.zip"
if (Test-Path -LiteralPath $Zip) { Remove-Item -LiteralPath $Zip -Force }
$tar = Join-Path $env:SystemRoot 'System32\tar.exe'
if (Test-Path -LiteralPath $tar) {
    & $tar -a -c -f $Zip -C $Montagem $Nome
    if ($LASTEXITCODE -ne 0) { Falhar 'Não consegui criar o ZIP.' }
} else {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::CreateFromDirectory($Pasta, $Zip, [IO.Compression.CompressionLevel]::Optimal, $true)
}
$hashZip = Hash $Zip
Set-Content -LiteralPath "$Zip.sha256.txt" -Encoding ASCII -Value "$hashZip  $Nome.zip"
$tamanho = [math]::Round((Get-Item -LiteralPath $Zip).Length / 1MB)
Remove-Item -LiteralPath $Montagem -Recurse -Force -ErrorAction SilentlyContinue

Write-Host ''
Write-Host "Pacote pronto: $Zip ($tamanho MB)" -ForegroundColor Green
Write-Host "Impressão digital (SHA-256) do ZIP: $hashZip" -ForegroundColor Green
Write-Host 'Para compartilhar, mande o ZIP. As instruções para quem recebe estão no "COMO INSTALAR.txt" dentro dele.'
Start-Process explorer.exe -ArgumentList "/select,`"$Zip`""
exit 0
