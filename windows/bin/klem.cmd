@echo off
rem Comando "klem" en Windows (windows\instalar.cmd agrega esta carpeta a tu PATH)
"%~dp0..\..\.venv\Scripts\python.exe" -X utf8 "%~dp0..\..\terminal\klem.py" %*
