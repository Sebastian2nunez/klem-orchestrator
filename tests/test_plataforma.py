"""Lo que cambia entre Linux y Windows (orquestador/plataforma.py). Lo comun corre en los dos; lo de Windows, solo alla."""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

import plataforma as p

solo_windows = pytest.mark.skipif(not p.WINDOWS, reason="solo Windows")


def test_procesos_puertos_y_memoria():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        puerto = s.getsockname()[1]
        assert p.puerto_abierto(puerto)
        assert any(pid == os.getpid() for _, pid in p.quien_escucha(puerto)) or not p.WINDOWS      # en Linux necesita "ss"
    t = time.time()
    assert not p.puerto_abierto(puerto)
    assert time.time() - t < 0.2                 # el panel mira 8 puertos cada 2 s: cerrado tiene que contestar al tiro
    total, libre = p.memoria()
    assert 0 < libre <= total


def test_matar_arbol_cierra_a_los_nietos(tmp_path):
    """Un llama-server o ComfyUI que sobreviva a su padre deja la tarjeta ocupada."""
    marca = tmp_path / "nieto"
    nieto = f"import time, pathlib\nwhile True:\n pathlib.Path({str(marca)!r}).write_text(str(time.time())); time.sleep(0.05)"
    padre = f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {nieto!r}]); time.sleep(60)"
    pr = p.popen_hijo([sys.executable, "-c", padre], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    fin = time.time() + 15
    while not marca.exists() and time.time() < fin:
        time.sleep(0.05)
    assert marca.exists()
    p.matar_arbol(pr)
    time.sleep(0.4)
    antes = marca.read_text()
    time.sleep(0.4)
    assert marca.read_text() == antes and pr.poll() is not None


def test_comando_en_la_terminal_del_sistema(tmp_path):
    def correr(c):
        return subprocess.run(p.linea_de_comando(c), capture_output=True, text=True, encoding="utf-8", cwd=tmp_path, timeout=60)
    r = correr("echo 'ñandú'")
    assert r.returncode == 0 and "ñandú" in r.stdout
    assert correr("exit 3").returncode == 3
    assert correr("cd carpeta-que-no-existe").returncode != 0


@pytest.mark.skipif(os.name != "nt", reason="solo Windows")
@pytest.mark.parametrize("comando,codigo", [
    ("python -c \"import sys; sys.stderr.write('aviso')\" 2>&1", 0), ("python -c \"import sys; sys.exit(3)\" 2>&1", 3),
    ("python -c \"pass\"; Get-Item no-existe", 1), ("Get-Item .", 0)])
def test_codigo_de_salida_con_el_powershell_de_windows(tmp_path, comando, codigo):
    """El 5.1 marcaba como fallido lo que solo escribio en stderr: "varios intentos" habria botado una solucion buena."""
    args = ["powershell", *p.linea_de_comando(comando)[1:]]
    assert subprocess.run(args, capture_output=True, cwd=tmp_path, timeout=60).returncode == codigo


def test_reemplazar_y_cache(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(b"x" * 3_000_000)
    b.write_bytes(b"viejo")
    p.reemplazar(a, b)
    assert b.stat().st_size == 3_000_000 and not a.exists()
    en_ram, tam = p.estimar_en_ram(b)
    assert tam == 3_000_000 and 0 <= en_ram <= tam


def test_lo_afinado_en_windows_no_pisa_lo_de_linux(monkeypatch):
    monkeypatch.setattr(p, "WINDOWS", True)
    monkeypatch.setattr(p, "SECCION", "windows")
    m = {"id": "x", "cpuMoe": 30, "ubatch": 1024}
    vista = p.con_afinado(dict(m))
    vista["cpuMoe"] = 34
    vista.pop("ubatch")
    p.separar_afinado(m, vista)
    assert m["cpuMoe"] == 30 and m["ubatch"] == 1024 and m["windows"] == {"cpuMoe": 34, "ubatch": None}
    assert p.con_afinado(m) == {"id": "x", "cpuMoe": 34}


@solo_windows
def test_rutas_de_linux_en_windows(monkeypatch):
    monkeypatch.setattr(p, "DISCOS", {})
    assert p.ruta_os("/mnt/d/IA/x.gguf") == "D:\\IA\\x.gguf"
    monkeypatch.setattr(p, "DISCOS", {"D": "C:\\Datos"})
    assert Path(p.ruta_os("/mnt/d/IA/x.gguf")) == Path("C:/Datos/IA/x.gguf") == Path(p.ruta_os("D:\\IA\\x.gguf"))


@solo_windows
def test_carpetas_conocidas_y_programas():
    assert len(p.carpetas_conocidas()) == 6
    import escritorio_win
    assert isinstance(escritorio_win.apps_instaladas(), (list, dict))
    assert isinstance(escritorio_win.ventanas(), list)


def test_sin_encierro_nada_corre_sin_permiso(orq, monkeypatch, tmp_path):
    """La promesa de seguridad de Windows: donde no hay encierro, un comando sin aprobar no corre por ningun camino."""
    hc = orq["_hc"]()
    corridos, preguntas = [], []
    monkeypatch.setattr(hc, "exige_permiso", lambda: True)
    monkeypatch.setattr(hc.plataforma, "popen_hijo", lambda *a, **k: corridos.append(a) or (_ for _ in ()).throw(OSError("corrio")))
    e = hc.Espacio.__new__(hc.Espacio)
    e.cfg, e.raices = {}, [tmp_path]
    for responde in (None, lambda c, d: preguntas.append(c) and False):
        monkeypatch.setattr(hc, "pedir_aprobacion", responde)
        assert "nadie lo aprobo" in e.ejecutar("git status", ".")
    assert preguntas == ["git status"] and not corridos


@solo_windows
def test_en_windows_se_exige_permiso(orq):
    assert orq["_hc"]().exige_permiso() is True
