"""Todo lo de Strata en un solo lugar (solo biblioteca estandar): lo usan el orquestador y los guiones de motor/.

Klem abre el servidor de Strata el mismo (python + server.py + un .json) en vez de "strata launch": asi lo cierra al cambiar de
modelo y la tarjeta queda libre. El .json, el python y el server.py son los que Strata ya uso en este PC: se copian una vez con
"klem strata" (detectar / adoptar) y Klem solo les cambia el contexto, la cache, el tope de pensar y lo que gano midiendo.

Los modelos con "motor": "basalt" entran por las mismas funciones y los atiende basalt.py."""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import basalt
import plataforma as p

STRATA_DIR = Path(os.environ.get("ORQ_STRATA_DIR") or p.IA_BASE / "Strata")
STRATA_PY = os.environ.get("ORQ_STRATA_PY") or str(p.python_de(STRATA_DIR / ".venv"))
SERVIDORES = ("terminal/serve/server.py", "serve/server.py")      # desde la 0.2.16 vive en terminal/


def externo(m: dict | None) -> bool:
    """El modelo no lo abre llama-server: es de Strata o de Basalt (su propio servidor, su propia configuracion)."""
    return bool(m) and m.get("motor") in ("strata", "basalt")


def es_basalt(m: dict) -> bool:
    return m.get("motor") == "basalt"


def ve(m: dict) -> bool:
    """Si puede recibir imagenes. Klem no usa la vision de Strata; la de Basalt si, cuando su configuracion la enciende."""
    return es_basalt(m) and basalt.ve(m)


def sin_vision(m: dict, aj: dict) -> dict:
    """Basalt: la vision apagada en Sistema deja esa VRAM para expertos."""
    return {"vision": "off"} if ve(m) and not aj.get("vision") else {}


def leer(ruta) -> dict:
    try:
        d = json.loads(Path(ruta).read_text(encoding="utf-8-sig"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def servidor(m: dict) -> tuple[str, Path]:
    """(python, server.py) de un modelo: los que se adoptaron con el, o los de ORQ_STRATA_DIR."""
    if m.get("servidor"):
        return str(p.ruta_os(m.get("python") or STRATA_PY)), Path(p.ruta_os(m["servidor"]))
    return STRATA_PY, next((STRATA_DIR / s for s in SERVIDORES if (STRATA_DIR / s).is_file()), STRATA_DIR / SERVIDORES[-1])


def raiz_de(server: Path) -> Path:
    """La carpeta de Strata: las rutas relativas de su .json parten de ahi."""
    return server.parents[2] if server.parent.parent.name == "terminal" else server.parents[1]


def poner(args: list[str], opcion: str, valor) -> None:
    """Cambia, agrega o quita (valor None) una opcion de la lista. True = una opcion sin valor (--kv-grow)."""
    if opcion in args:
        i = args.index(opcion)
        con_valor = i + 1 < len(args) and not (args[i + 1].startswith("--"))
        del args[i:i + (2 if con_valor else 1)]
    if valor is True:
        args.append(opcion)
    elif valor is not None and valor is not False:
        args += [opcion, str(valor)]


def valor(args: list[str], opcion: str) -> str | None:
    if opcion not in args:
        return None
    i = args.index(opcion) + 1
    return args[i] if i < len(args) and not args[i].startswith("--") else ""


def preparar(m: dict, ctx: int, kv: str, tope: int, destino: Path, mtp: bool = True, cambios: dict | None = None,
             slots: Path | None = None) -> dict:
    """El .json con que se abre: el de Strata (m["config"]) mas lo que decide Klem. m["strataArgs"]: lo que gano al medir."""
    if es_basalt(m):
        return basalt.preparar(m, ctx, kv, tope, mtp, cambios)
    sc = leer(p.ruta_os(m["config"]))
    args = [str(p.ruta_os(x)) for x in sc.get("args", [])]
    poner(args, "--max-context", int(ctx))
    poner(args, "--kv", "int8" if kv == "q8_0" else kv)          # Strata llama "int8" a la cache de 8 bits
    for k, v in {**(m.get("strataArgs") or {}), **(cambios or {})}.items():
        poner(args, k, v)
    if not mtp:                                                   # sin borrador: ~1 GB mas para expertos, pero suele ir mas lento
        poner(args, "--mtp", None)
        poner(args, "--spec", None)
    sc["args"] = args
    if tope >= 0 or "reasoning_budget_tokens" not in sc:
        sc["reasoning_budget_tokens"] = max(0, int(tope))
    sc["log"] = str(destino.with_suffix(".log"))
    if slots is not None:
        sc["slot_save_path"] = str(slots)                         # guardar la conversacion al cambiar de modelo
    sc["lazy_load"] = False
    # la clave la pone Klem en el entorno, distinta en cada arranque; y cuando descargarlo tambien lo decide Klem
    for k in ("api_key", "api_keys", "idle_unload_s"):
        sc.pop(k, None)
    sc.pop("host", None)                                          # nunca a la red: el que sale es el orquestador
    return sc


def archivos(m: dict) -> list[Path]:
    """Los archivos del modelo que nombra su configuracion (todas las partes), para saber cuanta RAM necesita."""
    if es_basalt(m):
        return basalt.archivos(m)
    hallados: list[Path] = []
    for x in leer(p.ruta_os(m.get("config") or "")).get("args", []):
        f = Path(p.ruta_os(str(x)))
        if f.suffix.lower() in (".gguf", ".strata", ".safetensors") and f.is_file():
            partes = sorted(f.parent.glob(re.sub(r"-00001-of-(\d+)", r"-*-of-\1", f.name))) if "-00001-of-" in f.name else [f]
            hallados += [y for y in partes if y not in hallados]
    return hallados


def comando(m: dict, run: Path, puerto: int, clave: str = "") -> tuple[list[str], str]:
    """clave: Basalt la recibe aqui; Strata, en el entorno (STRATA_API_KEY)."""
    if es_basalt(m):
        return basalt.comando(m, run, puerto, clave)
    py, server = servidor(m)
    return [py, str(server), "--engine", "strata", "--config", str(run), "--port", str(puerto)], str(raiz_de(server))


def listo(r) -> bool:
    """/health contesta 200 antes de tiempo en algunas versiones: dice "loaded": false o "starting" hasta terminar."""
    try:
        d = r.json()
    except ValueError:
        return True
    return not isinstance(d, dict) or (d.get("loaded") is not False and str(d.get("status", "")).lower() not in ("starting", "loading"))


def problema(m: dict) -> str:
    """Por que este modelo no puede abrir ("" = todo en su lugar). Strata se actualiza seguido y cambia de carpeta."""
    if es_basalt(m):
        return basalt.problema(m)
    if not Path(p.ruta_os(m.get("config") or "")).is_file():
        return f"no existe su configuracion {m.get('config')}"
    py, server = servidor(m)
    for que, ruta in (("el Python de Strata", py), ("el servidor de Strata", server)):
        if not Path(ruta).is_file():
            return f"no existe {que} ({ruta}). Si actualizaste Strata: abre el modelo ahi y corre  klem strata adoptar"
    exe = leer(p.ruta_os(m["config"])).get("exe")
    if exe and Path(str(exe)).is_absolute() and not Path(p.ruta_os(exe)).is_file():
        return f"no existe el motor de Strata ({exe}). Abre el modelo en Strata y corre  klem strata adoptar"
    return ""


# ---------------------------------------------------------------- encontrar el Strata de este PC
def lineas_de_comando() -> list[tuple[int, list[str], str]]:
    """(pid, argumentos, ejecutable) de lo que esta corriendo."""
    if p.WINDOWS:
        r = subprocess.run([p.powershell(), "-NoProfile", "-NonInteractive", "-Command",
                            "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); Get-CimInstance Win32_Process | "
                            "Where-Object { $_.CommandLine -match 'server\\.py' -or $_.Name -like 'basalt*' } | "
                            "ForEach-Object { [pscustomobject]@{p=$_.ProcessId;c=$_.CommandLine;e=$_.ExecutablePath} } | ConvertTo-Json -Compress"],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        try:
            datos = json.loads(r.stdout or "[]")
        except ValueError:
            return []
        datos = [datos] if isinstance(datos, dict) else datos
        return [(int(d["p"]), partir(d["c"] or ""), d["e"] or "") for d in datos]
    salida = []
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                args = (d / "cmdline").read_bytes().decode(errors="replace").split("\0")[:-1]
                salida.append((int(d.name), args, os.readlink(d / "exe")))
            except OSError:
                continue
    return salida


def partir(linea: str) -> list[str]:
    """Una linea de comandos de Windows en argumentos (comillas dobles; \\ es parte de la ruta)."""
    return [a or b for a, b in re.findall(r'"([^"]*)"|(\S+)', linea)]


def corriendo() -> list[dict]:
    """Los servidores de Strata abiertos ahora: {python, servidor, config, pid}."""
    salida, vistos = [], set()
    for pid, args, exe in lineas_de_comando():
        i = next((i for i, a in enumerate(args) if re.search(r"(^|[\\/])serve[\\/]server\.py$", a)), None)
        cfg = valor(args, "--config")
        if i is None or not cfg or cfg in vistos:
            continue
        py = args[0] if Path(args[0]).is_file() else exe
        server = Path(args[i])
        cfg_abs = Path(cfg) if Path(cfg).is_absolute() else raiz_de(server) / cfg
        if server.is_file() and cfg_abs.is_file():
            vistos.add(cfg)
            salida.append({"python": py, "servidor": str(server), "config": str(cfg_abs), "pid": pid})
    return salida


def carpetas_probables() -> list[Path]:
    h = Path.home()
    lista = [STRATA_DIR, h / "Strata", h / "strata", h / ".strata", h / "Documents" / "Strata", h / "ia" / "Strata"]
    if os.environ.get("STRATA_HOME"):
        lista.insert(0, Path(os.environ["STRATA_HOME"]))
    if os.environ.get("LOCALAPPDATA"):
        lista.append(Path(os.environ["LOCALAPPDATA"]) / "Strata")
    lista.append(h / ".local" / "share" / "strata")
    vistas: list[Path] = []
    for c in lista:
        if c.is_dir() and c.resolve() not in vistas:
            vistas.append(c.resolve())
    return vistas


def configuraciones() -> list[Path]:
    """Los .json con que Strata abre modelos (strata-<modelo>.json, launch/<nombre>.json), el mas nuevo primero."""
    hallados = {}
    for base in carpetas_probables():
        for patron in ("strata-*.json", "launch/*.json", "*/launch/*.json", "*/*/launch/*.json"):
            for f in base.glob(patron):
                d = leer(f)
                if isinstance(d.get("args"), list) and "strata-orquestador" not in f.name and "strata-comparar" not in f.name:
                    hallados[f] = f.stat().st_mtime
    return sorted(hallados, key=hallados.get, reverse=True)


def servidores_instalados() -> list[tuple[str, str]]:
    """(python, server.py) de las carpetas probables, para un .json que se encontro sin tener Strata abierto."""
    salida = []
    for base in carpetas_probables():
        for patron in ("serve/server.py", "*/serve/server.py", "*/*/serve/server.py", "*/*/*/serve/server.py"):
            for s in base.glob(patron):
                raiz = raiz_de(s)
                pys = [p.python_de(raiz / ".venv"), *raiz.glob("python/python.exe"), *raiz.glob("*/python/python.exe"),
                       *raiz.glob("runtime/python.exe"), *raiz.glob("python/bin/python3")]
                py = next((x for x in pys if x.is_file()), None)
                if py:
                    salida.append((str(py), str(s)))
    return salida


def nombre_de(cfg: dict, ruta: Path) -> str:
    """El nombre del modelo, sacado de los archivos que abre."""
    for x in [cfg.get("model"), cfg.get("model_path"), *cfg.get("args", [])]:
        m = re.search(r"([^\\/]+?)(?:-0000\d-of-0000\d)?\.(?:gguf|strata)$", str(x or ""), re.I)
        if m and not re.search(r"(?i)mmproj|^mtp|draft", m[1]):
            return m[1]
    return ruta.stem.removeprefix("strata-")


# ---------------------------------------------------------------- velocidad
def velocidad(resp: dict, segundos: float) -> tuple[float, float]:
    """(lee, escribe) en t/s de una respuesta. Los nombres de "timings" cambian entre versiones; sin ellos se calcula con el
    reloj, que incluye la lectura del prompt (sirve para comparar, sale algo mas bajo)."""
    t, u = resp.get("timings") or {}, resp.get("usage") or {}
    lee = float(t.get("prompt_per_second") or 0)
    escribe = float(t.get("predicted_per_second") or 0)
    n, ms = t.get("generated") or t.get("predicted_n") or u.get("completion_tokens"), t.get("decode_ms") or t.get("predicted_ms")
    if not escribe and n and ms:
        escribe = float(n) * 1000 / float(ms)
    n, ms = t.get("prompt_tokens") or t.get("prompt_n") or u.get("prompt_tokens"), t.get("prompt_ms")
    if not lee and n and ms:
        lee = float(n) * 1000 / float(ms)
    if not escribe and segundos > 0:
        escribe = float(u.get("completion_tokens") or 0) / segundos
    return lee, escribe
