#!/usr/bin/env python3
"""Copia de trabajo del orquestador, para que una IA le agregue funciones sin tocar el sistema en marcha.

  copia_klem.py preparar [--nueva]    copia el codigo a <carpeta de programador.json>/klem-dev
  copia_klem.py diff [ruta]           que cambio en la copia (con ruta: el detalle de ese archivo)
  copia_klem.py aplicar               corre las pruebas, respalda y pasa los cambios al sistema real

Aplicar escribe en el repositorio: desde el encierro falla, asi que solo corre si una persona aprobo el comando.
Nunca borra: un archivo borrado en la copia sigue en el sistema real. Si un archivo real cambio despues de preparar la
copia, se detiene en vez de pisarlo. Sin dependencias: solo Python."""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "orquestador"))
import plataforma  # noqa: E402
BASE = ".klem-dev-base.json"
FUERA_CARPETAS = {".git", ".venv", "__pycache__", ".pytest_cache", "para-borrar", "cache-web", "docs", "node_modules"}
FUERA_RELATIVAS = {"orquestador/datos", "orquestador/registros", "orquestador/cola"}
FUERA_ARCHIVOS = {"orquestador/orquestador.json", "programador.json", "modelos.json", "modelos-descarga.json", BASE}
SEGURIDAD = ("orquestador/encierro.py", "orquestador/herramientas_codigo.py", "orquestador/partes/01_base.py",
             "orquestador/partes/02_gestor.py", "orquestador/partes/27_temas_delicados.py",
             "orquestador/partes/37_ver_orquestador.py", "orquestador/avisos.py", "orquestador/plataforma.py", "orquestador/cuentas_seguras.py",
             "motor/copia_klem.py", "linux/", "windows/")


def enlazar_carpeta(origen: Path, enlace: Path) -> None:
    if plataforma.WINDOWS:                       # un enlace normal pide administrador; una "junction" no
        import _winapi
        _winapi.CreateJunction(str(origen), str(enlace))
    else:
        enlace.symlink_to(origen)


def destino_por_defecto() -> Path:
    try:
        carpetas = json.loads((RAIZ / "programador.json").read_text(encoding="utf-8")).get("carpetas") or []
    except (OSError, ValueError):
        carpetas = []
    if not carpetas:
        raise SystemExit("programador.json no tiene carpetas de trabajo. Usa --destino.")
    return Path(carpetas[0]) / "klem-dev"


def archivos(raiz: Path) -> dict[str, Path]:
    salida = {}
    for f in raiz.rglob("*"):
        rel = f.relative_to(raiz).as_posix()
        if (not f.is_file() or f.is_symlink() or rel in FUERA_ARCHIVOS or set(f.relative_to(raiz).parts) & FUERA_CARPETAS
                or any(rel == c or rel.startswith(c + "/") for c in FUERA_RELATIVAS) or ".antes-" in f.name):
            continue
        salida[rel] = f
    return salida


def huella(f: Path) -> str:
    return hashlib.sha256(f.read_bytes()).hexdigest()


def cambios(copia: Path) -> dict[str, list[str]]:
    reales, propios = archivos(RAIZ), archivos(copia)
    base = leer_base(copia)
    nuevos = sorted(r for r in propios if r not in reales and r not in base)
    editados = sorted(r for r in propios if r in reales and huella(propios[r]) != base.get(r))
    borrados = sorted(r for r in base if r not in propios)
    return {"nuevos": nuevos, "editados": editados, "borrados": borrados}


def leer_base(copia: Path) -> dict:
    try:
        return json.loads((copia / BASE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SystemExit(f"{copia} no es una copia preparada. Corre: copia_klem.py preparar")


def preparar(copia: Path, nueva: bool) -> int:
    if copia.exists():
        c = cambios(copia) if (copia / BASE).exists() else {"nuevos": ["?"], "editados": [], "borrados": []}
        pendientes = len(c["editados"]) + len(c["nuevos"]) + len(c["borrados"])
        if pendientes and not nueva:
            print(f"Ya existe {copia} con {pendientes} cambio(s) sin aplicar. Sigue trabajando ahi, o usa 'preparar --nueva' "
                  "si quieres empezar de cero (la anterior queda guardada al lado).")
            return 0
        if pendientes:
            guardada = copia.with_name(f"{copia.name}.antes-{time.strftime('%Y%m%d-%H%M%S')}")
            copia.rename(guardada)
            print(f"La copia anterior quedo en {guardada}")
    reales = archivos(RAIZ)
    for rel, f in reales.items():
        d = copia / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, d)
    (copia / BASE).write_text(json.dumps({r: huella(f) for r, f in reales.items()}, indent=0), encoding="utf-8")
    if (RAIZ / ".venv").exists() and not (copia / ".venv").exists():
        enlazar_carpeta(RAIZ / ".venv", copia / ".venv")   # el mismo Python: linux/restaurar-respaldo.sh y las pruebas lo usan
    print(f"Copia lista en {copia} ({len(reales)} archivos). Programa ahi; el sistema real no cambia hasta 'aplicar'.")
    return 0


def es_seguridad(rel: str) -> bool:
    return any(rel == s or (s.endswith("/") and rel.startswith(s)) for s in SEGURIDAD)


def _lineas(f: Path) -> list[str]:
    return f.read_text(encoding="utf-8", errors="replace").splitlines()


def ver_diff(copia: Path, ruta: str = "") -> int:
    c = cambios(copia)
    if ruta:
        rel = ruta.strip().removeprefix("./")
        antes = _lineas(RAIZ / rel) if (RAIZ / rel).is_file() else []
        despues = _lineas(copia / rel) if (copia / rel).is_file() else []
        print("\n".join(difflib.unified_diff(antes, despues, f"real/{rel}", f"copia/{rel}", lineterm="", n=2)) or "Sin diferencias.")
        return 0
    if not c["nuevos"] and not c["editados"] and not c["borrados"]:
        print("La copia no tiene cambios.")
        return 0
    for tipo in ("editados", "nuevos"):
        for rel in c[tipo]:
            antes = _lineas(RAIZ / rel) if tipo == "editados" else []
            filas = list(difflib.ndiff(antes, _lineas(copia / rel))) if len(antes) < 3000 else []
            mas, menos = sum(x.startswith("+ ") for x in filas), sum(x.startswith("- ") for x in filas)
            print(f"{tipo[:-1]:8} {rel} +{mas} -{menos}" + ("  [SEGURIDAD]" if es_seguridad(rel) else ""))
    for rel in c["borrados"]:
        print(f"borrado  {rel}  (aplicar NO lo borra: sigue en el sistema real)")
    print("Detalle de un archivo: copia_klem.py diff RUTA")
    return 0


def aplicar(copia: Path, python: str, probar: bool = True) -> int:
    c = cambios(copia)
    pendientes = c["editados"] + c["nuevos"]
    if not pendientes:
        print("La copia no tiene cambios: no hay nada que aplicar.")
        return 0
    base, reales = leer_base(copia), archivos(RAIZ)
    choques = [r for r in c["editados"] if huella(reales[r]) != base.get(r)] + [r for r in c["nuevos"] if r in reales]
    if choques:
        print("NO aplique nada: estos archivos cambiaron en el sistema real despues de preparar la copia:")
        print("\n".join(f"  {r}" for r in choques))
        print("Pasa tus cambios a una copia nueva: 'preparar --nueva' y vuelve a hacerlos ahi.")
        return 2
    with tempfile.TemporaryFile(dir=RAIZ):           # sin aprobacion falla aqui, antes de gastar un minuto en pruebas
        pass
    if probar:
        print("Corriendo las pruebas de la copia...", flush=True)
        r = subprocess.run([python, "-m", "pytest", "-q", "tests"], cwd=copia, capture_output=True, text=True)
        print("\n".join((r.stdout + r.stderr).splitlines()[-15:]))
        if r.returncode:
            print("NO aplique nada: las pruebas fallaron.")
            return 3
    respaldo = RAIZ / "para-borrar" / f"antes-copia-{time.strftime('%Y%m%d-%H%M%S')}"
    for rel in c["editados"]:
        d = respaldo / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(RAIZ / rel, d)
    for rel in pendientes:
        d = RAIZ / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(copia / rel, d)
        base[rel] = huella(d)
        print(f"aplicado {rel}" + ("  [SEGURIDAD]" if es_seguridad(rel) else ""))
    (copia / BASE).write_text(json.dumps(base, indent=0), encoding="utf-8")
    print(f"Listo: {len(pendientes)} archivo(s). Respaldo en {respaldo}. Los .py entran en uso con 'klem reiniciar'.")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Copia de trabajo del orquestador")
    p.add_argument("accion", choices=["preparar", "diff", "aplicar"])
    p.add_argument("ruta", nargs="?", default="", help="con diff: el archivo a mirar")
    p.add_argument("--nueva", action="store_true", help="con preparar: empieza de cero y guarda la anterior")
    p.add_argument("--destino", help="carpeta de la copia (por defecto <programador.json>/klem-dev)")
    a = p.parse_args(argv)
    copia = Path(a.destino).expanduser() if a.destino else destino_por_defecto()
    if a.accion == "preparar":
        return preparar(copia, a.nueva)
    if not copia.exists():
        print(f"No existe {copia}. Corre primero: copia_klem.py preparar")
        return 1
    if a.accion == "diff":
        return ver_diff(copia, a.ruta)
    venv = plataforma.python_de(RAIZ / ".venv")
    try:
        return aplicar(copia, str(venv if venv.exists() else sys.executable))
    except PermissionError:
        print("NO aplique nada: sin permiso para escribir en el sistema real. Aplicar necesita que el usuario lo apruebe: "
              "muestra el cambio, pidele que diga que si y corre este comando con pedir_permiso=true.")
        return 4


if __name__ == "__main__":
    sys.exit(main())
