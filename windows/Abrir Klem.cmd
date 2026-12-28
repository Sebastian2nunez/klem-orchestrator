@echo off
rem Doble clic: arranca Klem si no esta corriendo y abre la app en el navegador
call "%~dp0bin\klem.cmd" iniciar && call "%~dp0bin\klem.cmd" abrir
if errorlevel 1 pause
