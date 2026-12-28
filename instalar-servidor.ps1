# Rodar uma vez, somente no PC que vai guardar os dados (o servidor):
#  1. libera a porta do programa no firewall, so para a rede da loja (o Windows pede permissao);
#  2. liga o servidor quando o usuario entra no Windows;
#  3. cria o icone na area de trabalho.
# Texto sem acentos de proposito: o PowerShell 5.1 le mal arquivos sem BOM.
$ErrorActionPreference = 'Stop'
$porta = 8088
$regra = 'Assistencia OS'
$marca = Join-Path $PSScriptRoot 'PC-SERVIDOR.txt'

if (Test-Path $marca) {
    $outro = (Get-Content $marca -TotalCount 1).Trim()
    if ($outro -and $outro -ne $env:COMPUTERNAME) {
        Write-Host "O servidor da loja ja e o computador $outro. Neste aqui nao precisa instalar nada:" -ForegroundColor Yellow
        Write-Host "abra http://${outro}:$porta no navegador."
        Write-Host "(Para trocar de servidor de proposito, apague antes o arquivo $marca.)"
        exit 1
    }
}

$python = $null
try { $python = (& python -c "import sys; print(sys.executable)") } catch { }
if (-not $python) { Write-Host 'Python nao encontrado neste computador.' -ForegroundColor Red; exit 1 }
$pythonw = Join-Path (Split-Path $python) 'pythonw.exe'
if (-not (Test-Path $pythonw)) { $pythonw = $python }

Write-Host '1/3 Firewall: confirme com "Sim" na janela do Windows...'
# Se alguem cancelou a pergunta do Windows sobre o Python, ficou uma regra de bloqueio que vence
# a liberacao. So as deste pythonw.exe sao desativadas.
$comando = @"
`$ErrorActionPreference = 'Stop'
try {
    Get-NetFirewallRule -DisplayName '$regra' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName '$regra' -Direction Inbound -Action Allow -Protocol TCP -LocalPort $porta -RemoteAddress LocalSubnet -Profile Any | Out-Null
    Get-NetFirewallApplicationFilter -Program '$($pythonw.Replace("'", "''"))' -ErrorAction SilentlyContinue |
        Get-NetFirewallRule | Where-Object { `$_.Direction -eq 'Inbound' -and `$_.Action -eq 'Block' } | Disable-NetFirewallRule
    exit 0
} catch { exit 1 }
"@
$codificado = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($comando))
$liberado = $false
try {
    $p = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -WindowStyle Hidden -ArgumentList '-NoProfile', '-EncodedCommand', $codificado
    $liberado = $p.ExitCode -eq 0
} catch { }
if ($liberado) { Write-Host '    Liberado.' -ForegroundColor Green }
else { Write-Host '    NAO liberado: os outros PCs nao vao conseguir abrir. Rode este instalador de novo.' -ForegroundColor Yellow }

Write-Host '2/3 Ligar junto com o Windows...'
Set-Content -Path $marca -Value $env:COMPUTERNAME -Encoding ASCII
# se a pasta estiver no OneDrive, mantem os arquivos sempre neste computador
& "$env:SystemRoot\System32\attrib.exe" +P -U (Join-Path $PSScriptRoot '*') /S /D | Out-Null
$iniciar = Join-Path $PSScriptRoot 'iniciar.ps1'
$base = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}"' -f $iniciar
$powershell = Join-Path $PSHOME 'powershell.exe'
$shell = New-Object -ComObject WScript.Shell
function New-Atalho($pasta, $argumentos) {
    $a = $shell.CreateShortcut((Join-Path $pasta 'Assistencia OS.lnk'))
    $a.TargetPath = $powershell
    $a.Arguments = $argumentos
    $a.WorkingDirectory = $PSScriptRoot
    $a.WindowStyle = 7
    $a.Save()
}
New-Atalho ([Environment]::GetFolderPath('Startup')) "$base -SemNavegador"

Write-Host '3/3 Icone na area de trabalho...'
New-Atalho ([Environment]::GetFolderPath('Desktop')) $base

& $powershell -NoProfile -ExecutionPolicy Bypass -File $iniciar
$ligou = $LASTEXITCODE -eq 0
Write-Host ''
if (-not $ligou) { Write-Host 'O servidor NAO iniciou. Nada foi perdido; avise quem cuida do programa.' -ForegroundColor Red; exit 1 }
if (-not $liberado) { Write-Host 'Funcionando so neste PC. Falta liberar o firewall para os outros.' -ForegroundColor Yellow; exit 1 }
Write-Host 'Pronto. No programa, abra Configuracoes para ver o endereco e o codigo de acesso dos outros PCs.' -ForegroundColor Green
