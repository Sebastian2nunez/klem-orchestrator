"""Lo que en Linux hace systemd y Windows no trae: dejar el orquestador corriendo sin ventana, levantarlo si se cae y abrirlo
al iniciar sesion. Lo usa klem.py; no hace falta llamarlo a mano. Sin dependencias.

  klem_windows.py vigia     corre el orquestador y lo vuelve a abrir si se cae (lo lanza "klem iniciar")"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

KLEM = Path(__file__).resolve().parent.parent
sys.path.append(str(KLEM / "orquestador"))
import plataforma  # noqa: E402

REGISTROS = KLEM / "orquestador" / "registros"
LOG = REGISTROS / "orquestador.log"                 # lo que en Linux muestra journalctl
PARAR = REGISTROS / ".parar"                        # "klem detener" lo crea: el vigia no lo vuelve a abrir
PID = REGISTROS / ".pid"
CLAVE_INICIO = r"Software\Microsoft\Windows\CurrentVersion\Run"
NOMBRE_INICIO = "Klem Orchestrator"


def python_del_proyecto(ventana: bool = True) -> str:
    py = plataforma.python_de(KLEM / ".venv")
    py = py if py.exists() else Path(plataforma.python_actual())
    sin = py.with_name("pythonw.exe")
    return str(py if ventana or not sin.exists() else sin)


def argumentos() -> list[str]:
    return [python_del_proyecto(), "-X", "utf8", str(KLEM / "orquestador" / "orquestador.py")]


def lanzar() -> None:
    """Abre al vigia aparte: sigue vivo al cerrar esta terminal."""
    REGISTROS.mkdir(parents=True, exist_ok=True)
    PARAR.unlink(missing_ok=True)
    plataforma.popen_libre([python_del_proyecto(), "-X", "utf8", str(Path(__file__).resolve()), "vigia"], cwd=str(KLEM),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def vigia() -> int:
    """Como Restart=on-failure: si se cae lo abre de nuevo a los 5 s. Si se cae 5 veces en 5 minutos deja de insistir."""
    caidas: list[float] = []
    env = dict(os.environ, ORQ_SIN_NAVEGADOR="1", PYTHONUNBUFFERED="1")
    while True:
        if LOG.exists() and LOG.stat().st_size > 2_000_000:
            plataforma.reemplazar(LOG, LOG.with_suffix(".anterior.log"))
        with open(LOG, "a", encoding="utf-8", errors="replace") as f:
            f.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} arranca\n")
            f.flush()
            # si el vigia muere, el orquestador y sus modelos tambien; lo que el usuario abrio "aparte" sigue vivo
            pr = plataforma.popen_hijo(argumentos(), soltar=True, cwd=str(KLEM), env=env, stdin=subprocess.DEVNULL,
                                       stdout=f, stderr=subprocess.STDOUT)
            PID.write_text(str(pr.pid), encoding="utf-8")
            codigo = pr.wait()
            plataforma.matar_arbol(pr)              # nada queda usando la tarjeta
            f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} termino con codigo {codigo}\n")
        if codigo == 0 or PARAR.exists():
            return 0
        caidas = [t for t in caidas if time.time() - t < 300] + [time.time()]
        if len(caidas) >= 5:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write("--- se cayo 5 veces en 5 minutos: no insisto mas\n")
            return 1
        time.sleep(5)
        if PARAR.exists():                          # "klem detener" llego durante la espera
            return 0


def de_klem(pid: int) -> int:
    """El pid del orquestador si `pid` es el o uno de sus hijos; 0 si es de otro programa. No basta con que sea "python":
    Open WebUI tambien lo es, y tambien usa el 8080."""
    try:
        nuestro = int(PID.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    padres = {p: padre for p, padre, _ in plataforma.procesos()}
    for _ in range(8):
        if pid == nuestro:
            return nuestro
        pid = padres.get(pid, 0)
    return 0


def final_del_log(n: int = 15) -> str:
    try:
        return "\n".join(LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-n:])
    except OSError:
        return "(sin registro)"


def al_inicio(encender: bool | None = None) -> bool:
    """Abrir Klem al iniciar sesion (solo este usuario, sin administrador). None = solo mirar como esta."""
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, CLAVE_INICIO, 0, winreg.KEY_READ | winreg.KEY_WRITE) as k:
        if encender:
            linea = subprocess.list2cmdline([python_del_proyecto(ventana=False), "-X", "utf8", str(KLEM / "terminal" / "klem.py"),
                                             "iniciar"])
            winreg.SetValueEx(k, NOMBRE_INICIO, 0, winreg.REG_SZ, linea)
        elif encender is False:
            try:
                winreg.DeleteValue(k, NOMBRE_INICIO)
            except FileNotFoundError:
                pass
        try:
            return bool(winreg.QueryValueEx(k, NOMBRE_INICIO)[0])
        except FileNotFoundError:
            return False


if __name__ == "__main__":
    if sys.argv[1:] == ["vigia"]:
        raise SystemExit(vigia())
    raise SystemExit("Uso: klem iniciar | detener | reiniciar")
