# Inicia o servidor (se ainda nao estiver ligado) e abre o programa no navegador.
# Texto sem acentos de proposito: o PowerShell 5.1 le mal arquivos sem BOM.
param([switch]$SemNavegador)

$porta = if ($env:ASSISTENCIA_PORTA) { $env:ASSISTENCIA_PORTA } else { '8088' }
$dados = if ($env:ASSISTENCIA_DADOS) { $env:ASSISTENCIA_DADOS } else { Join-Path $env:USERPROFILE 'AssistenciaOS' }
$url = "http://127.0.0.1:$porta"
$log = Join-Path $dados 'servidor.log'

function Test-Servidor {
    try {
        $r = Invoke-WebRequest "$url/api/estado" -UseBasicParsing -TimeoutSec 3
        return $r.Content -match '"autorizado"'
    } catch { return $false }
}

function Show-Aviso($texto) {
    Add-Type -AssemblyName System.Windows.Forms
    [void][System.Windows.Forms.MessageBox]::Show($texto, 'Assistencia OS')
}

# Esta pasta pode aparecer em outro PC pelo OneDrive. Um segundo servidor dividiria as OS
# entre dois computadores, entao fora do PC servidor so abre o endereco dele.
$marca = Join-Path $PSScriptRoot 'PC-SERVIDOR.txt'
if (Test-Path $marca) {
    $servidor = (Get-Content $marca -TotalCount 1).Trim()
    if ($servidor -and $servidor -ne $env:COMPUTERNAME) {
        if (-not $SemNavegador) { Start-Process "http://${servidor}:$porta" }
        exit 0
    }
}

if (-not (Test-Servidor)) {
    $python = $null
    try { $python = (& python -c "import sys; print(sys.executable)") } catch { }
    if (-not $python) { Show-Aviso 'Python nao encontrado neste computador.'; exit 1 }
    $pythonw = Join-Path (Split-Path $python) 'pythonw.exe'
    if (-not (Test-Path $pythonw)) { $pythonw = $python }
    $programa = Join-Path $PSScriptRoot 'servidor.py'
    if (-not (Test-Path $programa)) { Show-Aviso "Falta o arquivo $programa."; exit 1 }
    $inicio = Get-Date
    $processo = Start-Process $pythonw -ArgumentList ('"{0}"' -f $programa) -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru

    $limite = $inicio.AddSeconds(60)
    while (-not (Test-Servidor)) {
        # encerrou sozinho: ou deu erro, ou outra partida simultanea chegou antes e ja vai responder
        if ($processo.HasExited -and $limite -gt (Get-Date).AddSeconds(5)) { $limite = (Get-Date).AddSeconds(5) }
        if ((Get-Date) -gt $limite) {
            $motivo = ''
            if ((Test-Path $log) -and (Get-Item $log).LastWriteTime -ge $inicio.AddSeconds(-1)) {
                $linha = Get-Content $log -Tail 30 -Encoding UTF8 | Where-Object { $_ -match ' ERROR ' } | Select-Object -Last 1
                if ($linha) { $motivo = "`n`n" + ($linha -replace '^.* ERROR ', '') }
            }
            Show-Aviso "O servidor nao iniciou.$motivo`n`nDetalhes em: $log"
            exit 1
        }
        Start-Sleep -Milliseconds 400
    }
}

if (-not $SemNavegador) { Start-Process $url }
exit 0
