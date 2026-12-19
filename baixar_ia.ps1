# Baixa o modelo de IA que converte páginas difíceis em texto organizado:
# Granite-Docling 258M (IBM Research, licença Apache 2.0), no formato ONNX publicado pela equipe do
# Hugging Face (onnx-community/granite-docling-258M-ONNX).
#
# Versão dos arquivos: a de 4 bits ("q4"), que guarda os pesos compactados mas faz as contas com
# precisão normal. A de 8 bits ("quantized"), usada no primeiro download, compacta também as contas
# durante o uso e, neste modelo pequeno, fazia a IA se perder (repetir trechos sem parar).
# Por enquanto vem também a versão completa do "olho" (vision_encoder, 374 MB), para comparar as duas
# nas fórmulas e nas páginas; depois da comparação, fica só uma.
#
# Segurança:
# - baixa só de https://huggingface.co, de uma versão fixa do repositório ($RevisaoFixa, abaixo);
# - confere cada arquivo pela impressão digital (SHA-256) anotada aqui embaixo, que é a mesma que o
#   programa confere antes de usar; se não bater, o arquivo é apagado e nada é usado;
# - um arquivo de modelo (.onnx) é só dados: não executa nada.

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ProgressPreference = 'SilentlyContinue'  # a barra de progresso do PowerShell deixa o download muito lento
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$Repo    = 'onnx-community/granite-docling-258M-ONNX'
# Versão fixa do repositório e impressão digital esperada de cada arquivo. Vazias: usa a versão publicada
# agora e só a impressão digital informada pelo Hugging Face (foi assim no primeiro download).
$RevisaoFixa = 'e8602580df77443fc3421cf3bae0601da601e5c6'
$Esperados = @{
    'added_tokens.json'                     = '882e49757a3bea90e00df1d2dc8c18b2b526ff77380db20439feeb1f053a63cd'
    'chat_template.jinja'                   = 'a4b0bf4348b014acca131da664d05b61e39d5dc8af980f1913846a57ccc6d289'
    'config.json'                           = '74ea7ab2bb6f22521171c747abbc1562b4c7d28a98a3b6708f36db2ac31caef2'
    'generation_config.json'                = 'bf47a1f276dec7f6fa0a926e7aeeb5dc22087359d46777410b0bb24282bb4325'
    'merges.txt'                            = 'b6fe424e334903f7fb84d3a106d9730455f4744b9fe3c21ee136d97a00e72502'
    'preprocessor_config.json'              = '6cb6e36d6fcb88ca1502c4a26750715dc3e7dedddc9a8f17b27d8d167d1457e7'
    'processor_config.json'                 = 'e7bff42da73ae9eec9042ef20e066e11f1ee20f025358ff79131e3c0fb549b46'
    'special_tokens_map.json'               = '3e1c6950fd5624d1e6d60eea7110882c9743e37fa643364e17094466331e1cb5'
    'tokenizer.json'                        = '1cbe567c74f76ff6713446ed1cfb9bd50bbd164ae99e59e79d81b5efabe01113'
    'tokenizer_config.json'                 = 'e584ead05a3639a2e026b77b39f94175f5fb5be63ad8a30f90fea8fa1bc852a5'
    'vocab.json'                            = 'e2bad0ce74e6ddfece426ef99e18067f4a6c3d4e65bb6dd9cfd638450cca0142'
    'embed_tokens_quantized.onnx'           = 'b9832aee6f125d71ff52fd4a31d305ecd44d721a746a18856663514600ac5d74'
    'embed_tokens_quantized.onnx_data'      = 'f384533f15a3caf44f8fc541984776e6d06c24c2251752e13c8aa7b34907b810'
    'decoder_model_merged_q4.onnx'          = '4ca90fd8908efecac1d3216aa948ac5e240a58bcf5d46381c7eb4f2322cfa58d'
    'decoder_model_merged_q4.onnx_data'     = '0caa784708a67cd181c188bfc4e7290d7a968533127a8b176ae65275f93d4240'
    'vision_encoder_q4.onnx'                = 'f3ad36f51326cd9b4a2abf66643691f2d1e6339a8d1425401de151c329907b4b'
    'vision_encoder_q4.onnx_data'           = '610782e8b0c3d01b6d69191d2b55a5f7c5d108c89eba746206f2988f2df1063d'
    'vision_encoder.onnx'                   = '6e36ea30b1d36caf50ef040c98529796477be614e2b6b89a70afefb5b4a5d394'
    'vision_encoder.onnx_data'              = 'f7ffa6adbcd3ba15c3419b65497a096dd6e2bd4e7a6dc739a196e603a6400318'
}
$Projeto = $PSScriptRoot
$Destino = Join-Path $Projeto 'modelos\docling'
$Partes  = @('vision_encoder', 'embed_tokens', 'decoder_model_merged')
$Sufixos = @('_quantized', '_int8', '_uint8')  # 8 bits: funciona bem no processador e na placa de vídeo
$LimiteMB = 1000  # o modelo de 8 bits tem cerca de 350 MB: bem mais que isso indica um problema

function Listar([string]$uri) {
    # O PowerShell do Windows (5.1) entrega a lista inteira como um objeto só; o PowerShell 7 entrega item
    # por item. O "foreach" desfaz a diferença: sai sempre um item por vez, e só itens com um caminho.
    $resposta = Invoke-RestMethod -Uri $uri
    foreach ($item in $resposta) {
        if ($item.path -is [string] -and $item.type -is [string]) { $item }
    }
}

function Sha1-Git([string]$arquivo) {
    # impressão digital que o Git (e o Hugging Face) usam para os arquivos pequenos
    $bytes = [IO.File]::ReadAllBytes($arquivo)
    $cabecalho = [Text.Encoding]::ASCII.GetBytes("blob $($bytes.Length)`0")
    $sha1 = [Security.Cryptography.SHA1]::Create()
    [void]$sha1.TransformBlock($cabecalho, 0, $cabecalho.Length, $null, 0)
    [void]$sha1.TransformFinalBlock($bytes, 0, $bytes.Length)
    return ([BitConverter]::ToString($sha1.Hash) -replace '-', '').ToLower()
}

function Sha256([string]$arquivo) {
    return (Get-FileHash -LiteralPath $arquivo -Algorithm SHA256).Hash.ToLower()
}

function Confere($item, [string]$arquivo) {
    $nome = Split-Path $item.path -Leaf
    if ($Esperados.ContainsKey($nome) -and (Sha256 $arquivo) -ne $Esperados[$nome]) { return $false }
    if ($item.lfs) { return (Sha256 $arquivo) -eq $item.lfs.oid.ToLower() }
    return (Sha1-Git $arquivo) -eq $item.oid.ToLower()
}

function Escolher($lista, [string]$parte) {
    foreach ($sufixo in $Sufixos) {
        $grafo = @($lista | Where-Object { $_.type -eq 'file' -and $_.path -eq "onnx/$parte$sufixo.onnx" })
        if ($grafo.Count -gt 0) {
            $dados = @($lista | Where-Object { $_.type -eq 'file' -and $_.path -eq "onnx/$parte$sufixo.onnx_data" })
            return @($grafo + $dados)
        }
    }
    throw "O repositório não tem a versão de 8 bits de '$parte'."
}

Write-Host '==============================================='
Write-Host '  Loose PDF - baixar o modelo de IA'
Write-Host '  (Granite-Docling: converte páginas difíceis)'
Write-Host '==============================================='
Write-Host ''
try {
    if ($RevisaoFixa) {
        $Revisao = $RevisaoFixa
    } else {
        $info = Invoke-RestMethod -Uri "https://huggingface.co/api/models/$Repo"
        $Revisao = [string]$info.sha
    }
    if ($Revisao -notmatch '^[0-9a-f]{40}$') { throw 'O Hugging Face não informou a versão do repositório.' }
    $Api  = "https://huggingface.co/api/models/$Repo/tree/$Revisao"
    $Base = "https://huggingface.co/$Repo/resolve/$Revisao"
    $raiz = @(Listar $Api)
    $onnx = @(Listar "$Api/onnx")
} catch {
    Write-Host "Não consegui falar com o Hugging Face: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host 'Confira a internet e rode de novo.' -ForegroundColor Red
    exit 1
}

$pequenos = @($raiz | Where-Object { $_.type -eq 'file' -and $_.path -match '\.(json|jinja|txt)$' -and $_.size -lt 20MB })
if ($Esperados.Count -gt 0) {
    # versão fixa: baixa exatamente os arquivos conferidos (nem mais, nem menos)
    $escolhidos = @(@($raiz) + @($onnx) | Where-Object {
        $_.type -eq 'file' -and $Esperados.ContainsKey((Split-Path $_.path -Leaf)) })
    $faltam = @($Esperados.Keys | Where-Object { $n = $_; -not ($escolhidos | Where-Object { (Split-Path $_.path -Leaf) -eq $n }) })
    if ($faltam.Count -gt 0) {
        Write-Host "O repositório não tem mais estes arquivos: $($faltam -join ', '). Me avise." -ForegroundColor Red
        exit 1
    }
    foreach ($item in $escolhidos) {
        $oid = if ($item.lfs) { $item.lfs.oid.ToLower() } else { $null }
        if ($oid -and $oid -ne $Esperados[(Split-Path $item.path -Leaf)]) {
            Write-Host "O arquivo $($item.path) do repositório não é o que foi conferido. Nada foi baixado." -ForegroundColor Red
            exit 1
        }
    }
} else {
    $escolhidos = @($pequenos)
    foreach ($parte in $Partes) { $escolhidos += Escolher $onnx $parte }
}
$total = ($escolhidos | ForEach-Object { if ($_.lfs) { $_.lfs.size } else { $_.size } } | Measure-Object -Sum).Sum
Write-Host ("Versão do repositório: {0}" -f $Revisao)
Write-Host ("{0} arquivos, {1:N0} MB no total." -f $escolhidos.Count, ($total / 1MB))
Write-Host ''
if ($escolhidos.Count -gt 40 -or ($total / 1MB) -gt $LimiteMB -or @($escolhidos | Where-Object { $_.path -isnot [string] }).Count) {
    Write-Host ("Isso é bem mais do que o esperado (até 650 MB). Por segurança, nada foi baixado. Me avise.") -ForegroundColor Red
    exit 1
}

New-Item -ItemType Directory -Force -Path $Destino | Out-Null
foreach ($item in $escolhidos) {
    $nome = Split-Path $item.path -Leaf
    $final = Join-Path $Destino $nome
    $tamanho = if ($item.lfs) { $item.lfs.size } else { $item.size }
    if ((Test-Path -LiteralPath $final) -and (Confere $item $final)) {
        Write-Host "Já baixado e conferido: $nome"
        continue
    }
    $temporario = "$final.baixando"
    Write-Host ("Baixando {0} ({1:N1} MB)..." -f $nome, ($tamanho / 1MB))
    try {
        Invoke-WebRequest -Uri "$Base/$($item.path)" -OutFile $temporario -UseBasicParsing
    } catch {
        if (Test-Path -LiteralPath $temporario) { Remove-Item -LiteralPath $temporario -Force }
        Write-Host "Falhou: $($_.Exception.Message)" -ForegroundColor Red
        Write-Host 'Rode de novo: o que já foi baixado e conferido não é baixado outra vez.' -ForegroundColor Red
        exit 1
    }
    if (-not (Confere $item $temporario)) {
        Remove-Item -LiteralPath $temporario -Force
        Write-Host "O arquivo $nome não confere com a impressão digital publicada. Ele foi apagado." -ForegroundColor Red
        Write-Host 'Rode de novo; se o erro voltar, me avise.' -ForegroundColor Red
        exit 1
    }
    Move-Item -LiteralPath $temporario -Destination $final -Force
    Write-Host '   conferido.'
}

# Versão fixa: as outras versões do modelo que estiverem na pasta (como a de 8 bits do primeiro
# download) não são mais usadas. Saem, para não ocupar espaço.
if ($Esperados.Count -gt 0) {
    Get-ChildItem -LiteralPath $Destino -File | Where-Object {
        ($_.Name -like '*.onnx' -or $_.Name -like '*.onnx_data') -and -not $Esperados.ContainsKey($_.Name)
    } | ForEach-Object {
        Write-Host "Apagando a versão que não é mais usada: $($_.Name)"
        Remove-Item -LiteralPath $_.FullName -Force
    }
}

# anota de onde veio cada arquivo (e a impressão digital SHA-256 de todos)
$linhas = @(
    'Modelo de IA que converte páginas difíceis (Granite-Docling 258M)',
    '',
    'Modelo original: ibm-granite/granite-docling-258M (IBM Research), licença Apache 2.0.',
    "Formato ONNX: https://huggingface.co/$Repo",
    "Versão do repositório (commit): $Revisao",
    ('Baixado em: {0:dd/MM/yyyy HH:mm}' -f (Get-Date)),
    '',
    'SHA-256 dos arquivos:'
)
foreach ($item in $escolhidos) {
    $nome = Split-Path $item.path -Leaf
    $linhas += ('{0}  {1}' -f (Sha256 (Join-Path $Destino $nome)), $nome)
}
$linhas += ''
$linhas += 'Arquivos do repositório (pasta onnx), para referência:'
foreach ($item in $onnx) {
    if ($item.type -ne 'file') { continue }
    $hash = if ($item.lfs) { $item.lfs.oid } else { 'git:' + $item.oid }
    $tamanho = if ($item.lfs) { $item.lfs.size } else { $item.size }
    $linhas += ('{0}  {1,12}  {2}' -f $hash, $tamanho, $item.path)
}
Set-Content -LiteralPath (Join-Path $Destino 'ORIGEM.txt') -Value $linhas -Encoding UTF8

Write-Host ''
Write-Host 'Pronto: o modelo de IA foi baixado e conferido (pasta modelos\docling).' -ForegroundColor Green
Write-Host 'Pode avisar o Claude.' -ForegroundColor Green
exit 0
