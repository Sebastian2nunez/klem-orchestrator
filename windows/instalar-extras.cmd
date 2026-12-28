@echo off
rem Partes opcionales: windows\instalar-extras.cmd PARTE [PARTE...]     (sin nada: muestra la lista)
"%~dp0..\.venv\Scripts\python.exe" -X utf8 "%~dp0instalar_extras.py" %*
