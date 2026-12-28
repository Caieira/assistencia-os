@echo off
chcp 65001 >nul
echo Feche o programa em todos os computadores antes de continuar.
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -like '*servidor.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
python "%~dp0servidor.py" --recuperar
pause
