# Coloca no ar a versao que esta na pasta "nova-versao". So no PC servidor.
# Os dados das OS nao sao tocados aqui: o servidor novo faz uma copia do banco antes de atualiza-lo.
# Texto sem acentos de proposito: o PowerShell 5.1 le mal arquivos sem BOM.
param([switch]$SemNavegador)
$ErrorActionPreference = 'Stop'
$pasta = $PSScriptRoot
$nova = Join-Path $pasta 'nova-versao'
$lista = Join-Path $nova 'conferir.txt'
$powershell = Join-Path $PSHOME 'powershell.exe'

function Stop-Aqui($texto) { Write-Host $texto -ForegroundColor Yellow; exit 1 }

$marca = Join-Path $pasta 'PC-SERVIDOR.txt'
if (Test-Path $marca) {
    $servidor = (Get-Content $marca -TotalCount 1).Trim()
    if ($servidor -and $servidor -ne $env:COMPUTERNAME) { Stop-Aqui "Rode este arquivo no computador $servidor, que e o servidor." }
}
if (-not (Test-Path $lista)) { Stop-Aqui 'Nao ha versao nova para instalar. O programa ja esta atualizado.' }

# conferir.txt: codigo e nome de cada arquivo. Arquivo faltando ou pela metade (OneDrive) = nao mexe em nada.
$arquivos = @(Get-Content $lista | Where-Object { $_ } | ForEach-Object { $c, $n = $_ -split ' ', 2; [pscustomobject]@{ Codigo = $c; Nome = $n } })
foreach ($a in $arquivos) {
    $f = Join-Path $nova $a.Nome
    if (-not (Test-Path $f) -or (Get-FileHash $f -Algorithm SHA256).Hash -ne $a.Codigo) {
        Stop-Aqui "O arquivo $($a.Nome) da versao nova esta faltando ou incompleto. Nada foi alterado."
    }
}

function Stop-Servidor {
    $programa = Join-Path $pasta 'servidor.py'
    $achados = @(Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -and $_.CommandLine.Contains($programa) })
    foreach ($p in $achados) {
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
        Wait-Process -Id $p.ProcessId -Timeout 15 -ErrorAction SilentlyContinue
    }
}
function Start-Servidor {
    & $powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $pasta 'iniciar.ps1') -SemNavegador
    return $LASTEXITCODE -eq 0
}
function Copy-Arquivos($de, $para) {
    foreach ($a in $arquivos) {
        $origem = Join-Path $de $a.Nome
        if (-not (Test-Path $origem)) { continue }
        $destino = Join-Path $para $a.Nome
        New-Item -ItemType Directory -Force (Split-Path $destino) | Out-Null
        Copy-Item -LiteralPath $origem -Destination $destino -Force
    }
}

Write-Host '1/3 Guardando a versao atual do programa...'
$anterior = Join-Path $pasta ('versao-anterior-{0:yyyy-MM-dd-HHmmss}' -f (Get-Date))
Copy-Arquivos $pasta $anterior

Write-Host '2/3 Trocando os arquivos...'
Stop-Servidor
$ligou = $false
try {
    Copy-Arquivos $nova $pasta
    Write-Host '3/3 Ligando o programa...'
    $ligou = Start-Servidor
} catch { Write-Host "    $_" -ForegroundColor Yellow }

if (-not $ligou) {
    Write-Host 'A versao nova nao ligou. Voltando para a anterior...' -ForegroundColor Yellow
    Stop-Servidor
    Copy-Arquivos $anterior $pasta
    if (Start-Servidor) { Stop-Aqui 'A versao anterior esta no ar de novo. Nenhuma OS foi perdida.' }
    Stop-Aqui "O programa nao ligou. Nenhuma OS foi apagada. A versao anterior esta em $anterior"
}

try { Remove-Item -LiteralPath $nova -Recurse -Force } catch { }
if (-not $SemNavegador) { & $powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $pasta 'iniciar.ps1') }
Write-Host ''
Write-Host 'Pronto. Agora aperte F5 no programa em TODOS os computadores e celulares.' -ForegroundColor Green
exit 0
