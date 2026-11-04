"""Lo descargado corre sin internet y pasa por el antivirus."""
import os
import shutil
import stat

import pytest


@pytest.fixture
def hc(orq, monkeypatch, tmp_path):
    h = orq["_hc"]()
    monkeypatch.setenv("HOME", str(tmp_path / "casa"))
    (tmp_path / "casa" / "Descargas").mkdir(parents=True)
    monkeypatch.setattr(h, "_ESCANEADOS", {})
    return h


@pytest.mark.parametrize("comando,detecta", [
    ("~/Descargas/juego.AppImage", True),
    ("bash ~/Descargas/instalar.sh", True),
    ("cd ~/Descargas && ./x", True),
    ("VAR=1 nohup python3 ~/Descargas/a.py", True),
    ("timeout 10 /tmp/programa", True),
    ("ls ~/Descargas", False),
    ("curl -L -o ~/Descargas/x https://ejemplo.cl/x", False),
    ("chmod +x ~/Descargas/x", False),
    ("python3 -c 'print(1)'", False),
    ("python3 main.py", False),
    # 02-11: el | dentro de comillas partia el comando y bloqueaba una descarga normal
    ("cd ~/Descargas && grep -oE 'https://x/(a|b)/v.mp4' mix.html", False),
    ("cd ~/Descargas; curl -o m.html https://x.cl; grep -c 'a;./b' m.html", False),
    ("cd ~/Descargas && echo 'hola' && ./x", True),
    ("bash -c 'cd ~/Descargas; ./x'", True),
    ("sh -c \"~/Descargas/x\"", True),
    ("echo 'sin cerrar; ~/Descargas/x", True),
])
def test_detecta_programas_descargados(hc, tmp_path, comando, detecta):
    assert bool(hc.programas_descargados(comando, tmp_path, [tmp_path])) is detecta


def test_proyecto_en_tmp_no_cuenta_pero_descargas_si(hc, tmp_path):
    assert not hc.programas_descargados("./correr", tmp_path, [tmp_path])
    assert hc.programas_descargados("~/Descargas/x", tmp_path / "casa" / "Descargas", [tmp_path])


def _clam_falso(tmp_path, monkeypatch, cuerpo):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    f = bin_ / "clamscan"
    f.write_text("#!/bin/sh\n" + cuerpo)
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_}:{os.environ['PATH']}")


def test_detectado_va_a_cuarentena_y_no_se_ejecuta(hc, tmp_path, monkeypatch):
    malo = tmp_path / "casa" / "Descargas" / "malo.sh"
    marca = tmp_path / "corrio"
    malo.write_text(f"#!/bin/sh\ntouch {marca}\n")
    malo.chmod(0o755)
    _clam_falso(tmp_path, monkeypatch, f'echo "{malo}: Falso.Virus FOUND"\nexit 1\n')
    nota, malos = hc.escanear([malo])
    assert malos == [malo] and "ALERTA" in nota and not malo.exists() and not marca.exists()
    assert list((tmp_path / "casa/.local/share/klem-cuarentena").iterdir())


def test_error_del_antivirus_nunca_dice_limpio(hc, tmp_path, monkeypatch):
    f = tmp_path / "casa" / "Descargas" / "x"
    f.write_text("x")
    _clam_falso(tmp_path, monkeypatch, 'echo "sin firmas" >&2\nexit 2\n')
    nota, malos = hc.escanear([f])
    assert "no se pudo escanear" in nota and not malos and "no detecto" not in nota


def test_limpio_no_se_vuelve_a_escanear(hc, tmp_path, monkeypatch):
    f = tmp_path / "casa" / "Descargas" / "x"
    f.write_text("x")
    _clam_falso(tmp_path, monkeypatch, "exit 0\n")
    assert "no detecto nada" in hc.escanear([f])[0]
    assert hc.escanear([f])[0] == ""


@pytest.mark.skipif(not shutil.which("bwrap"), reason="sin bwrap")
def test_encierro_sin_red_de_verdad(orq):
    import json
    import subprocess
    import sys
    enc = orq["_hc"]().ENCIERRO
    cfg = {"escribir": ["/tmp"], "puertosBloqueados": [], "sinRed": True}
    r = subprocess.run([sys.executable, "-I", str(enc), json.dumps(cfg), "--", "cat", "/proc/net/dev"],
                       capture_output=True, text=True)
    interfaces = [x.split(":")[0].strip() for x in r.stdout.splitlines() if ":" in x]
    assert r.returncode == 0 and interfaces == ["lo"], r.stderr
