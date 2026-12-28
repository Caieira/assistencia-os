@echo off
echo Antes de continuar, salve as OS que estiverem abertas em todos os computadores.
echo O programa fica fora do ar por alguns segundos. As OS gravadas nao mudam.
pause
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0atualizar.ps1"
pause
