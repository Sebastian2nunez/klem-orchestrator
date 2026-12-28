@echo off
rem Compila llama.cpp con CUDA en este PC:  windows\compilar-llama.cmd [URL_DEL_REPO] [CARPETA]
"%~dp0..\.venv\Scripts\python.exe" -X utf8 "%~dp0compilar_llama.py" %*
