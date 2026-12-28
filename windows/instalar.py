"""Segunda mitad de windows/instalar.cmd (la primera arma .venv): configuraciones, comando "klem" y revision del PC.
Se puede correr las veces que haga falta: nunca pisa una configuracion que ya exista.

  --modelos CARPETA    donde estan los .gguf (sin esto los busca en tu usuario y en los discos)
  --autoarranque       abrir Klem solo al iniciar sesion"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

KLEM = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(KLEM / "orquestador"), str(KLEM / "terminal")]
import plataforma as p  # noqa: E402

p.colores_consola()
NO_MIRAR = {"windows", "program files", "program files (x86)", "programdata", "$recycle.bin", "system volume information",
            "appdata", "node_modules", ".git", ".venv", "venv", "venvs", "site-packages", "steamapps", "__pycache__", "recovery"}


def verde(t): print(f"\033[32m{t}\033[0m")
def amarillo(t): print(f"\033[33m{t}\033[0m")


def leer(ruta: Path) -> dict:
    return json.loads(ruta.read_text(encoding="utf-8-sig"))


def escribir(ruta: Path, datos: dict) -> None:
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def discos() -> list[Path]:
    """Los discos fijos de este PC (sin red ni pendrives)."""
    if not p.WINDOWS:
        return []
    import ctypes
    return [Path(f"{x}:\\") for x in "CDEFGHIJKLMNOPQRSTUVWXYZ" if ctypes.windll.kernel32.GetDriveTypeW(f"{x}:\\") == 3]


def buscar_gguf(raices: list[Path], segundos: float = 45) -> dict[str, Path]:
    """nombre en minusculas -> ruta de cada .gguf, hasta 8 carpetas adentro. Corta a los 45 s."""
    hallados, fin = {}, time.time() + segundos
    for raiz in raices:
        base = len(raiz.parts)
        for carpeta, subs, archivos in os.walk(raiz):
            if time.time() > fin:
                amarillo("  Corte la busqueda a los 45 s. Si falta algo:  windows\\instalar.cmd --modelos CARPETA")
                return hallados
            subs[:] = [s for s in subs if s.lower() not in NO_MIRAR] if len(Path(carpeta).parts) - base < 8 else []
            for a in archivos:
                if a.lower().endswith(".gguf"):
                    hallados.setdefault(a.lower(), Path(carpeta) / a)
    return hallados


def carpeta_comun(archivos: list[Path]) -> Path | None:
    """La carpeta que agrupa mas modelos: Klem agrega solo los .gguf que aparezcan ahi."""
    if not archivos:
        return None
    votos = Counter(f.parent for f in archivos)
    mejor = votos.most_common(1)[0][0]
    cuantos = lambda d: sum(n for c, n in votos.items() if d == c or d in c.parents)
    for padre in mejor.parents:                  # ...\modelos\27B y ...\modelos\9B -> ...\modelos
        if len(padre.parts) < 3 or padre == Path.home() or cuantos(padre) <= cuantos(mejor):
            break
        mejor = padre
    return mejor


def armar_modelos(hallados: dict[str, Path]) -> list[dict]:
    """Los modelos del ejemplo que esten en este PC, con su ruta real. Lo afinado en Linux queda de punto de partida."""
    salida = []
    for m in leer(KLEM / "modelos.ejemplo.json")["modelos"]:
        real = hallados.get(Path(m.get("archivo") or "x").name.lower())
        if not real:
            continue
        m["archivo"] = str(real)
        for k in ("mmproj", "mtp"):
            if m.get(k):
                otro = hallados.get(Path(m[k]).name.lower())
                if otro:
                    m[k] = str(otro)
                else:
                    m.pop(k)
        salida.append(m)
    return salida


def configurar(carpeta: str) -> None:
    conf = p.carpeta_config()
    conf.mkdir(parents=True, exist_ok=True)
    p.IA_BASE.mkdir(parents=True, exist_ok=True)
    if not (conf / "entorno").exists():
        shutil.copy2(KLEM / "windows" / "entorno.ejemplo", conf / "entorno")
    print(f"  Variables: {conf / 'entorno'}")

    modelos, orq, prog = KLEM / "modelos.json", KLEM / "orquestador" / "orquestador.json", KLEM / "programador.json"
    comun, lista = None, []
    if carpeta or not modelos.exists():
        print("  Buscando modelos .gguf...")
        hallados = buscar_gguf([Path(carpeta)] if carpeta else [p.IA_BASE, Path.home(), *discos()])
        utiles = [f for n, f in hallados.items() if "mmproj" not in n]
        lista = armar_modelos(hallados)
        comun = carpeta_comun(utiles)
        print(f"  {len(utiles)} modelo(s)" + (f", casi todos en {comun}" if comun else ""))
    if not modelos.exists():
        escribir(modelos, {"modelos": lista})
        verde(f"  modelos.json: {len(lista)} con ajustes conocidos (los demas .gguf de esa carpeta se agregan solos al abrir la app)")
    if not orq.exists():
        cfg = leer(KLEM / "orquestador" / "orquestador.ejemplo.json")
        cfg["accesoRed"] = False                 # cerrado a la red hasta que se pida (klem red on)
        cfg.pop("urlPublica", None)
        ids = [m["id"] for m in lista]
        if ids:
            cfg["roles"] = {rol: (mid if mid in ids else ids[0]) for rol, mid in cfg["roles"].items()}
            cfg["ajustes"] = {k: v for k, v in cfg["ajustes"].items() if k in ids}
        escribir(orq, cfg)
        verde("  orquestador.json: listo, cerrado a la red")
    if comun and (carpeta or not (leer(orq).get("windows") or {}).get("carpetaModelos")):
        cfg = leer(orq)
        cfg.setdefault("windows", {})["carpetaModelos"] = str(comun)
        escribir(orq, cfg)
    if not prog.exists():
        proyectos = Path.home() / "Proyectos"
        proyectos.mkdir(exist_ok=True)
        cfg = leer(KLEM / "programador.ejemplo.json")
        cfg.update(carpetas=[str(proyectos)], comandosSinConfirmar=[])       # sin encierro en Windows, todos preguntan
        escribir(prog, cfg)
        verde(f"  programador.json: el chat trabaja solo dentro de {proyectos}")


def agregar_al_path() -> None:
    if not p.WINDOWS:
        return
    import ctypes
    import winreg
    nuevo = str(KLEM / "windows" / "bin")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE) as k:
        try:
            actual, tipo = winreg.QueryValueEx(k, "Path")
        except FileNotFoundError:
            actual, tipo = "", winreg.REG_EXPAND_SZ
        if nuevo.lower() in [x.strip().rstrip("\\").lower() for x in actual.split(";")]:
            return
        winreg.SetValueEx(k, "Path", 0, tipo, (actual.rstrip(";") + ";" if actual else "") + nuevo)
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, "Environment", 2, 3000, None)      # que lo vean las ventanas nuevas
    verde('  Comando "klem" agregado a tu PATH (abre una terminal nueva para usarlo)')


def llama_servers() -> dict[str, Path]:
    """Los llama-server.exe que haya: los de ~/ia y los compilados directo en la carpeta del usuario."""
    rutas = {}
    for var, carpeta in (("ORQ_LLAMA_EXE", "llama-prism"), ("ORQ_LLAMA_RAPIDO", "llama-kernel"), ("ORQ_LLAMA_MAINLINE", "llama.cpp")):
        exe = os.environ.get(var) or p.binario_llama(*(b / carpeta for b in (p.IA_BASE, Path.home(), KLEM.parent)
                                                      if Path(p.binario_llama(b / carpeta)).exists()), p.IA_BASE / carpeta)
        if Path(exe).is_file():
            rutas[var] = Path(exe)
    return rutas


def anotar_llama() -> bool:
    """Anota en "entorno" los que no esten donde Klem los busca solo. Sin el normal, usa cualquiera de los otros."""
    rutas = llama_servers()
    if not rutas:
        return False
    if "ORQ_LLAMA_EXE" not in rutas:
        rutas["ORQ_LLAMA_EXE"] = rutas.get("ORQ_LLAMA_RAPIDO") or rutas["ORQ_LLAMA_MAINLINE"]
    f, ya = p.carpeta_config() / "entorno", p.leer_entorno()
    nuevas = [f"{k}={v}" for k, v in rutas.items() if k not in ya]
    if nuevas:
        with open(f, "a", encoding="utf-8") as a:
            a.write("\n# Encontrados por el instalador\n" + "\n".join(nuevas) + "\n")
    for k, v in rutas.items():
        print(f"  {k} = {v}")
    return True


def revisar() -> None:
    try:
        gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=15).stdout.strip()
        print(f"  Tarjeta: {gpu}")
    except (OSError, subprocess.SubprocessError):
        amarillo("  No encuentro nvidia-smi: instala el driver de NVIDIA")
    if not anotar_llama():
        amarillo("  Falta llama-server. Dos caminos:\n"
                 "    windows\\instalar-extras.cmd llama     baja el oficial con CUDA (rapido; no lee los Bonsai PTQ1_0)\n"
                 "    windows\\compilar-llama.cmd            lo compila en este PC (tambien el fork que lee los Bonsai)")
    import basalt
    import strata
    for x in basalt.instalados()[:1]:
        verde(f"  Encontre Basalt en {basalt.raiz_de(x['servidor'])}:  klem basalt adoptar  agrega sus modelos a Klem")
    if strata.configuraciones():
        verde("  Encontre Strata: abre tu modelo ahi y, con el andando,  klem strata adoptar  lo agrega a Klem")
    if not p.buscar_programa("ffmpeg"):
        amarillo("  Falta ffmpeg (audio y video):  winget install Gyan.FFmpeg")
    if not leer(KLEM / "modelos.json")["modelos"] and not (leer(KLEM / "orquestador" / "orquestador.json").get("windows") or {}).get("carpetaModelos"):
        amarillo("  No encontre modelos: windows\\descargar-modelos.cmd llm, o windows\\instalar.cmd --modelos CARPETA")


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--modelos", default="")
    a.add_argument("--autoarranque", action="store_true")
    a = a.parse_args()
    print("[3/4] Configuracion")
    if a.modelos and not Path(a.modelos).is_dir():
        raise SystemExit(f"No existe la carpeta {a.modelos}")
    configurar(a.modelos)
    agregar_al_path()
    if a.autoarranque:
        import klem_windows
        klem_windows.al_inicio(True)
        verde("  Klem va a abrirse solo al iniciar sesion (klem autoarranque off lo quita)")
    print("[4/4] Revision")
    revisar()
    print()
    verde('Listo. Abre "windows\\Abrir Klem.cmd" con doble clic, o en una terminal nueva:  klem iniciar')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
