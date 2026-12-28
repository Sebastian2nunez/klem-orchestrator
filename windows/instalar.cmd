@echo off
rem Instala (o actualiza) Klem Orchestrator en Windows. Doble clic, o:  windows\instalar.cmd [--autoarranque] [--modelos CARPETA]
rem No pide administrador y no toca nada fuera de tu usuario.
setlocal
cd /d "%~dp0.."
set "PY="
if exist ".venv\Scripts\python.exe" goto listo
for %%V in (3.12 3.11 3.13 3.10) do if not defined PY (py -%%V -c "import venv" >nul 2>nul && set "PY=py -%%V")
if not defined PY (python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "PY=python")
if not defined PY (
  echo No encuentro Python 3.10 o mas nuevo. Instalalo con:   winget install Python.Python.3.12
  echo Despues abre otra terminal y vuelve a correr esto.
  goto fallo
)
echo [1/4] Entorno de Python en .venv
%PY% -m venv .venv || goto fallo
:listo
echo [2/4] Dependencias
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check --upgrade pip
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements.txt || goto fallo
".venv\Scripts\python.exe" -X utf8 windows\instalar.py %* || goto fallo
if not defined KLEM_SIN_PAUSA pause
exit /b 0
:fallo
echo.
echo La instalacion no termino. Copia lo de arriba si necesitas ayuda.
if not defined KLEM_SIN_PAUSA pause
exit /b 1
