"""Respaldo de lo que git no guarda (chats, memoria, configuraciones), con el mismo formato que linux/respaldar.sh: uno
hecho en Linux se restaura aca y al reves. Guarda los ultimos 14. No sube nada a internet.

  klem respaldar                                        un respaldo ahora
  klem respaldar --activar                              ademas uno cada dia a las 04:30 (o al prender el PC)
  .venv\\Scripts\\python windows\\respaldar.py --restaurar [CARPETA]             muestra que haria (el ultimo, si no dices cual)
  .venv\\Scripts\\python windows\\respaldar.py --restaurar [CARPETA] --aplicar   lo restaura; lo que habia queda en para-borrar"""
from __future__ import annotations

import argparse
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

KLEM = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KLEM / "orquestador"))
import plataforma as p  # noqa: E402

GUARDAR = 14
REG = "orquestador/registros"
DEL_REPO = ["ESTADO.md", "modelos.json", "programador.json", "orquestador/orquestador.json",
            *(f"{REG}/{x}.json" for x in ("galeria", "series", "curador_modelos", "uso_modelos", "recortes")), f"{REG}/encargos",
            "orquestador/cola"]
CHATS = KLEM / "orquestador" / "datos" / "chats.sqlite3"


def lugares() -> dict[str, Path]:
    """nombre en el respaldo -> donde vive."""
    return {"chats.sqlite3": CHATS, **{r: KLEM / r for r in DEL_REPO}, "entorno": p.carpeta_config() / "entorno",
            "oido.json": p.carpeta_config() / "oido.json", "extra_model_paths.yaml": p.IA_BASE / "ComfyUI" / "extra_model_paths.yaml"}


def copiar(origen: Path, destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    if origen.is_dir():
        shutil.copytree(origen, destino, dirs_exist_ok=True, ignore=shutil.ignore_patterns("_hechos"))
    else:
        shutil.copy2(origen, destino)


def respaldos() -> list[Path]:
    return sorted(d for d in p.respaldos().glob("*") if d.is_dir() and re.fullmatch(r"\d{4}-\d\d-\d\d_\d{4}", d.name))


def respaldar() -> Path:
    d = p.respaldos() / time.strftime("%Y-%m-%d_%H%M")
    d.mkdir(parents=True, exist_ok=True)
    for nombre, origen in lugares().items():
        if not origen.exists():
            continue
        if nombre != "chats.sqlite3":
            copiar(origen, d / nombre)
            continue
        # con la API de SQLite: queda consistente aunque Klem este escribiendo
        with closing(sqlite3.connect(origen)) as o, closing(sqlite3.connect(d / nombre)) as c:
            o.backup(c)
            estado = c.execute("PRAGMA integrity_check").fetchone()[0]
        if estado != "ok":
            raise SystemExit(f"El respaldo de los chats salio danado: {estado}")
    for viejo in respaldos()[:-GUARDAR]:
        shutil.rmtree(viejo, ignore_errors=True)
    print(f"Respaldo listo: {d}")
    return d


def activar() -> None:
    """Tarea del Programador de tareas de Windows, solo para este usuario. StartWhenAvailable: si el PC estaba apagado, al prenderlo."""
    exe = Path(p.python_actual()).with_name("pythonw.exe")
    q = lambda x: "'" + str(x).replace("'", "''") + "'"
    argumentos = f'-X utf8 "{Path(__file__).resolve()}"'
    guion = (f"$a = New-ScheduledTaskAction -Execute {q(exe if exe.exists() else p.python_actual())} "
             f"-Argument {q(argumentos)}; $t = New-ScheduledTaskTrigger -Daily -At 04:30; "
             "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable; "
             "Register-ScheduledTask -TaskName 'Klem respaldo' -Action $a -Trigger $t -Settings $s -Force -ErrorAction Stop | Out-Null")
    r = subprocess.run([p.powershell(), "-NoProfile", "-NonInteractive", "-Command", guion], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"No pude crear la tarea diaria: {r.stderr.strip()[:400]}")
    print("Respaldo automatico activado: todos los dias a las 04:30 (o al prender el PC). Se quita en el Programador de tareas.")


def restaurar(cual: str, aplicar: bool) -> int:
    hechos = respaldos()
    d = Path(cual) if cual else (hechos[-1] if hechos else None)
    if not d or not any((d / n).exists() for n in lugares()):       # sin chats.sqlite3 = todavia no habia ningun chat
        raise SystemExit(f"No encuentro un respaldo en {d or p.respaldos()}")
    print(f"Respaldo: {d}")
    if aplicar and p.puerto_abierto(p.PUERTO):
        raise SystemExit("Klem esta corriendo: primero  klem detener")
    guardar = KLEM / "para-borrar" / f"restaurado-{time.strftime('%Y%m%d-%H%M%S')}"
    for nombre, destino in lugares().items():
        if not (d / nombre).exists():
            continue
        print(f"  {nombre} -> {destino}")
        if not aplicar:
            continue
        # un -wal viejo junto a la base restaurada se aplicaria encima y la danaria
        for f in [destino, *(destino.with_name(destino.name + x) for x in ("-wal", "-shm") if nombre == "chats.sqlite3")]:
            if f.exists():
                g = guardar / nombre
                g.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(f), str(g.with_name(f.name)))
        copiar(d / nombre, destino)
    print(f"Restaurado. Lo que habia quedo en {guardar}" if aplicar else "No toque nada. Para restaurarlo de verdad agrega --aplicar.")
    return 0


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--activar", action="store_true")
    a.add_argument("--restaurar", nargs="?", const="", default=None, metavar="CARPETA")
    a.add_argument("--aplicar", action="store_true")
    a = a.parse_args()
    if a.restaurar is not None:
        return restaurar(a.restaurar, a.aplicar)
    if a.activar:
        activar()
    respaldar()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
