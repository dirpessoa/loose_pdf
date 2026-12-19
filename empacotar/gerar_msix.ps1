# Monta o pacote do Loose PDF para a Microsoft Store (MSIX).
# Rode pelo gerar_msix.bat (na pasta do programa), no computador onde o Loose PDF já está instalado e
# com o Windows SDK instalado (itens "Signing Tools for Desktop Apps", "UWP Managed Apps" e
# "Windows App Certification Kit").
#
# O que faz:
# 1. Acha as ferramentas do Windows SDK (MakeAppx, MakePri, SignTool) e confere a assinatura digital
#    da Microsoft em cada uma.
# 2. Monta e testa a pasta do programa com o gerar_pacote.ps1 (o mesmo Python oficial e as mesmas
#    bibliotecas conferidas do pacote ZIP).
# 3. Junta o manifesto (empacotar\msix\AppxManifest.xml) e os ícones da loja.
# 4. Cria o LoosePDF_<versão>_x64.msix em %LOCALAPPDATA%\LoosePDF\pacote\loja (fora do Google Drive,
#    que recusa pacotes .msix): é este que vai para o Partner Center. Ele vai sem
#    assinatura: a loja assina com o certificado dela.
# 5. Com -Testar: cria também uma cópia assinada com um certificado de teste, que só vale neste
#    computador, e instala, para testar como se tivesse vindo da loja. Pede a permissão de
#    administrador uma vez, para o Windows confiar no certificado de teste.
param([switch]$Testar)

$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'

$Projeto   = Split-Path -Parent (Split-Path -Parent $PSCommandPath)
$Base      = Join-Path $env:LOCALAPPDATA 'LoosePDF'
$Trabalho  = Join-Path $Base 'pacote'
$Montagem  = Join-Path $Trabalho 'montagem'
$Camada    = Join-Path $Trabalho 'msix'          # a pasta que vira o .msix
$Saida     = Join-Path $Trabalho 'loja'         # fora do Google Drive: ele não aceita arquivos .msix
$PastaMsix = Join-Path $PSScriptRoot 'msix'

# Arquivos do pacote ZIP que não servem no pacote da loja (a loja instala e desinstala sozinha).
$ForaDaLoja = @('instalar.bat', 'instalar.ps1', 'desinstalar.bat', 'desinstalar.ps1', 'diagnostico.bat',
                'abrir.bat', 'compilar.bat', 'abrir.pyw', 'compilar.pyw', 'COMO INSTALAR.txt', 'pacote.txt')

function Etapa($numero, $texto) {
    Write-Host ''
    Write-Host "[$numero/5] $texto" -ForegroundColor Cyan
}

function Falhar($texto, $final = 'O pacote da loja não foi criado.') {
    Write-Host ''
    Write-Host $texto -ForegroundColor Red
    Write-Host $final -ForegroundColor Red
    exit 1
}

function Conferir-Microsoft([string]$arquivo) {
    $assinatura = Get-AuthenticodeSignature -LiteralPath $arquivo
    $quem = ''
    if ($assinatura.SignerCertificate) { $quem = $assinatura.SignerCertificate.Subject }
    if ($assinatura.Status -ne 'Valid' -or $quem -notmatch '(^|, )O=Microsoft Corporation(,|$)') {
        Falhar "A assinatura digital de $arquivo não é da Microsoft (situação: $($assinatura.Status)). Parei."
    }
}

# A identidade reservada no Partner Center, lida do próprio manifesto (um lugar só para mudar).
[xml]$manifestoXml = Get-Content -LiteralPath (Join-Path $PastaMsix 'AppxManifest.xml') -Raw -Encoding UTF8
$Editor = $manifestoXml.Package.Identity.Publisher
$NomePacote = $manifestoXml.Package.Identity.Name

$Versao = '0'
$linhaVersao = Get-Content (Join-Path $Projeto 'leitor\__init__.py') -ErrorAction SilentlyContinue |
    Where-Object { $_ -match '__version__' } | Select-Object -First 1
if ($linhaVersao -match '"([^"]+)"') { $Versao = $Matches[1] }
# A loja pede 4 números (ex.: 0.12.0.0), com o último sempre 0.
$partes = @($Versao.Split('.') | ForEach-Object { [int]$_ })
while ($partes.Count -lt 3) { $partes += 0 }
$Versao4 = ($partes[0..2] -join '.') + '.0'

Write-Host '==============================================='
Write-Host "  Pacote da Microsoft Store: LoosePDF $Versao4"
Write-Host '==============================================='

# ---------------------------------------------------------------- 1. ferramentas do Windows SDK
Etapa 1 'Ferramentas do Windows SDK'
$Kits = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10'
$MakeAppx = $null; $MakePri = $null; $SignTool = $null
$pastasBin = Get-ChildItem -LiteralPath (Join-Path $Kits 'bin') -Directory -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -match '^10\.' } | Sort-Object { [version]$_.Name } -Descending
foreach ($pasta in $pastasBin) {
    $x64 = Join-Path $pasta.FullName 'x64'
    if (-not $MakeAppx -and (Test-Path (Join-Path $x64 'makeappx.exe'))) { $MakeAppx = Join-Path $x64 'makeappx.exe' }
    if (-not $MakePri  -and (Test-Path (Join-Path $x64 'makepri.exe')))  { $MakePri  = Join-Path $x64 'makepri.exe' }
    if (-not $SignTool -and (Test-Path (Join-Path $x64 'signtool.exe'))) { $SignTool = Join-Path $x64 'signtool.exe' }
}
if (-not $MakeAppx) {   # o Windows App Certification Kit também traz o MakeAppx
    $alternativo = Join-Path $Kits 'App Certification Kit\makeappx.exe'
    if (Test-Path -LiteralPath $alternativo) { $MakeAppx = $alternativo }
}
if (-not $MakeAppx) {
    Falhar ('Não achei o MakeAppx.exe do Windows SDK. Rode o instalador do Windows SDK de novo e marque ' +
            '"Windows SDK for UWP Managed Apps" (se não bastar, também "Windows SDK for UWP C++ Apps").')
}
if ($Testar -and -not $SignTool) {
    Falhar 'Não achei o SignTool.exe. Rode o instalador do Windows SDK de novo e marque "Windows SDK Signing Tools for Desktop Apps".'
}
foreach ($ferramenta in @($MakeAppx, $MakePri, $SignTool)) {
    if ($ferramenta) { Conferir-Microsoft $ferramenta; Write-Host "  $ferramenta" }
}
Write-Host 'Ferramentas conferidas (assinatura digital da Microsoft).' -ForegroundColor Green

# ---------------------------------------------------------------- 2. programa
Etapa 2 'Montando e testando o programa (o mesmo processo do pacote ZIP; demora alguns minutos)'
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'gerar_pacote.ps1') -SoMontar
if ($LASTEXITCODE -ne 0) { Falhar 'A montagem do programa falhou. Veja as mensagens acima.' }
$Pasta = Join-Path $Montagem "Loose PDF $Versao"
if (-not (Test-Path -LiteralPath (Join-Path $Pasta 'python\pythonw.exe'))) { Falhar "A pasta montada não está completa ($Pasta)." }

# ---------------------------------------------------------------- 3. manifesto e ícones
Etapa 3 'Manifesto e ícones da loja'
if (Test-Path -LiteralPath $Camada) { Remove-Item -LiteralPath $Camada -Recurse -Force }
robocopy $Pasta $Camada /E /XF $ForaDaLoja /XD logs __pycache__ /R:2 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Host
if ($LASTEXITCODE -ge 8) { Falhar "Não consegui copiar o programa para a pasta do pacote (código $LASTEXITCODE)." }
Copy-Item -LiteralPath (Join-Path $PastaMsix 'Assets') -Destination (Join-Path $Camada 'Assets') -Recurse -Force
$manifesto = (Get-Content -LiteralPath (Join-Path $PastaMsix 'AppxManifest.xml') -Raw -Encoding UTF8).Replace('{VERSAO}', $Versao4)
[IO.File]::WriteAllText((Join-Path $Camada 'AppxManifest.xml'), $manifesto, (New-Object Text.UTF8Encoding($false)))

# Índice dos ícones (resources.pri): faz o Windows usar o tamanho certo de cada ícone. Só indexa a
# pasta Assets. Se não der certo, o pacote sai mesmo assim (o Windows ajusta o ícone de 44 pixels).
if ($MakePri) {
    $config = Join-Path $Trabalho 'priconfig.xml'
    @'
<?xml version="1.0" encoding="utf-8"?>
<resources targetOsVersion="10.0.0" majorVersion="1">
  <index root="\" startIndexAt="Assets">
    <default>
      <qualifier name="Language" value="pt-BR" />
      <qualifier name="Contrast" value="standard" />
      <qualifier name="Scale" value="100" />
      <qualifier name="HomeRegion" value="001" />
      <qualifier name="TargetSize" value="256" />
      <qualifier name="LayoutDirection" value="LTR" />
      <qualifier name="Theme" value="dark" />
      <qualifier name="AlternateForm" value="" />
      <qualifier name="DXFeatureLevel" value="DX9" />
      <qualifier name="Configuration" value="" />
      <qualifier name="DeviceFamily" value="Universal" />
      <qualifier name="Custom" value="" />
    </default>
    <indexer-config type="folder" foldernameAsQualifier="true" filenameAsQualifier="true" qualifierDelimiter="." />
  </index>
</resources>
'@ | Set-Content -LiteralPath $config -Encoding UTF8
    & $MakePri new /pr $Camada /cf $config /mn (Join-Path $Camada 'AppxManifest.xml') /of (Join-Path $Camada 'resources.pri') /o | Out-Host
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'O índice dos ícones não deu certo; o pacote segue sem ele.' -ForegroundColor Yellow
        Remove-Item -LiteralPath (Join-Path $Camada 'resources.pri') -Force -ErrorAction SilentlyContinue
    }
}
Write-Host 'Pronto.' -ForegroundColor Green

# ---------------------------------------------------------------- 4. pacote
Etapa 4 'Criando o .msix'
New-Item -ItemType Directory -Force -Path $Saida | Out-Null
$Msix = Join-Path $Saida "LoosePDF_$($Versao4)_x64.msix"
& $MakeAppx pack /d $Camada /p $Msix /o /h SHA256 | Out-Host
if ($LASTEXITCODE -ne 0) { Falhar 'O MakeAppx não conseguiu criar o pacote. Veja as mensagens acima.' }
$tamanho = [math]::Round((Get-Item -LiteralPath $Msix).Length / 1MB)
Write-Host "Pacote para a loja: $Msix ($tamanho MB)" -ForegroundColor Green
# As pastas de montagem (cerca de 1 GB) já viraram o .msix: saem. Os downloads conferidos ficam, para a
# próxima vez ser mais rápida.
foreach ($sobra in @($Camada, $Montagem, (Join-Path $Trabalho 'priconfig.xml'))) {
    Remove-Item -LiteralPath $sobra -Recurse -Force -ErrorAction SilentlyContinue
}
# Pacotes de versões anteriores (o da loja e o de teste) não servem mais.
Get-ChildItem -LiteralPath $Saida -Filter 'LoosePDF_*.msix' -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -notlike "LoosePDF_$($Versao4)_x64*" } | Remove-Item -Force -ErrorAction SilentlyContinue

# ---------------------------------------------------------------- 5. cópia de teste
if (-not $Testar) {
    Write-Host ''
    Write-Host 'Para testar antes de enviar, rode de novo com -Testar (o gerar_msix.bat já faz isso).'
    exit 0
}
Etapa 5 'Cópia de teste: assinar com o certificado de teste e instalar neste computador'
$apelido = 'Loose PDF - certificado de teste (só neste computador)'
$certificado = Get-ChildItem Cert:\CurrentUser\My |
    Where-Object { $_.Subject -eq $Editor -and $_.FriendlyName -eq $apelido -and $_.NotAfter -gt (Get-Date).AddDays(7) } |
    Select-Object -First 1
if (-not $certificado) {
    # Uso só para assinar código (1.3.6.1.5.5.7.3.3), sem poder criar outros certificados.
    $certificado = New-SelfSignedCertificate -Type Custom -Subject $Editor -KeyUsage DigitalSignature `
        -FriendlyName $apelido -CertStoreLocation 'Cert:\CurrentUser\My' -NotAfter (Get-Date).AddYears(1) `
        -TextExtension @('2.5.29.37={text}1.3.6.1.5.5.7.3.3', '2.5.29.19={text}')
}
$Teste = Join-Path $Saida "LoosePDF_$($Versao4)_x64_teste.msix"
Copy-Item -LiteralPath $Msix -Destination $Teste -Force
& $SignTool sign /fd SHA256 /sha1 $certificado.Thumbprint /s My $Teste | Out-Host
if ($LASTEXITCODE -ne 0) { Falhar 'Não consegui assinar a cópia de teste.' "O pacote da loja foi criado ($Msix); só a cópia de teste não foi feita." }

# O Windows só instala o pacote se confiar no certificado: ele vai para "Pessoas Confiáveis" do
# computador (pede permissão de administrador). A chave privada fica só no seu usuário.
$confiavel = Get-ChildItem Cert:\LocalMachine\TrustedPeople | Where-Object { $_.Thumbprint -eq $certificado.Thumbprint }
if (-not $confiavel) {
    $cer = Join-Path $Trabalho 'certificado_teste.cer'
    Export-Certificate -Cert $certificado -FilePath $cer | Out-Null
    Write-Host 'O Windows vai pedir permissão de administrador para confiar no certificado de teste.' -ForegroundColor Yellow
    $comando = "Import-Certificate -FilePath '$cer' -CertStoreLocation Cert:\LocalMachine\TrustedPeople | Out-Null"
    Start-Process powershell -Verb RunAs -Wait -ArgumentList '-NoProfile', '-Command', $comando
    $confiavel = Get-ChildItem Cert:\LocalMachine\TrustedPeople | Where-Object { $_.Thumbprint -eq $certificado.Thumbprint }
    if (-not $confiavel) {
        Falhar 'O certificado de teste não foi aceito (a permissão foi negada?).' `
            "O pacote da loja foi criado ($Msix); só a cópia de teste não foi instalada."
    }
}
# Uma cópia de teste anterior com a mesma versão (mas montada de novo) bloqueia a instalação: sai antes.
# Só sai a cópia de teste (instalada por fora da loja); uma instalação feita pela loja fica.
$anterior = Get-AppxPackage -Name $NomePacote -ErrorAction SilentlyContinue | Where-Object { $_.SignatureKind -eq 'Developer' }
foreach ($pacoteAnterior in @($anterior)) {
    if ($pacoteAnterior) {
        Write-Host "Tirando a cópia de teste anterior ($($pacoteAnterior.Version))..."
        Remove-AppxPackage -Package $pacoteAnterior.PackageFullName -ErrorAction SilentlyContinue
    }
}
try {
    Add-AppxPackage -Path $Teste -ForceUpdateFromAnyVersion -ErrorAction Stop
} catch {
    Falhar "O Windows não instalou a cópia de teste: $($_.Exception.Message)" `
        "O pacote da loja foi criado ($Msix); só a cópia de teste não foi instalada."
}
Write-Host ''
Write-Host 'Cópia de teste instalada. Procure "LoosePDF" e "LoosePDF - Compilador" no menu Iniciar.' -ForegroundColor Green
Write-Host 'Para tirar a cópia de teste: Configurações > Aplicativos > LoosePDF > Desinstalar.'
Write-Host "Para a loja, envie só o $Msix (sem _teste) no Partner Center."
Start-Process explorer.exe -ArgumentList "/select,`"$Msix`""
exit 0
