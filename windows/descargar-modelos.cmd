@echo off
rem Baja los modelos de modelos-descarga.json:  windows\descargar-modelos.cmd [llm imagen 3d escalador] [--estado] [--probar]
"%~dp0..\.venv\Scripts\python.exe" -X utf8 "%~dp0..\linux\descargar-modelos.py" %*
