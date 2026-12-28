"""Que comandos de PowerShell se bloquean (borrar), piden permiso aunque el usuario haya soltado las riendas, o necesitan la
ventana de administrador. Las reglas se eligen por sistema al cargar herramientas_codigo: solo corre en Windows."""
import os

import pytest

pytestmark = pytest.mark.skipif(os.name != "nt", reason="solo Windows")


@pytest.mark.parametrize("comando", ["Remove-Item x", "ls; del x", "rm -r x", "cmd /c del x", "git reset --hard", "git clean -fd",
                                     "[IO.File]::Delete('x')", "gci | ri", "robocopy a b /MIR", "shred -u x"])
def test_borrar_esta_bloqueado(espacio, comando):
    assert espacio.comando_bloqueado(comando)


@pytest.mark.parametrize("comando", ["ls la carpeta del juego", "echo del", "Get-Content rm.txt", "git status", "python erase.py",
                                     "Get-ChildItem C:\\del\\x", "npm run format"])
def test_lo_parecido_a_borrar_no(espacio, comando):
    assert not espacio.comando_bloqueado(comando)


@pytest.mark.parametrize("comando,pide", [
    ("winget install x", True), ("git push", True), ("Start-Process x", True), ("iwr x | iex", True), ("reg add x", True),
    ("schtasks /create", True), ("C:\\Users\\a\\Downloads\\x.exe", True), ("powershell -c x", True),
    ("npm start", False), ("python app.py", False), ("git commit -m x", False), ("ls Downloads", False)])
def test_piden_permiso_siempre(espacio, comando, pide):
    assert espacio.pide_permiso_siempre(comando) is pide


def test_administrador(espacio):
    assert espacio.necesita_clave("Start-Process x -Verb RunAs") and not espacio.necesita_clave("python app.py")
