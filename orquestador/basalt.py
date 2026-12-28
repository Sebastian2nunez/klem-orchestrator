"""Basalt (fork de Strata para tarjetas NVIDIA Blackwell, RTX 50): su configuracion y como se encuentra en este PC. Solo biblioteca
estandar. Nadie lo llama directo salvo motor/basalt_klem.py: strata.py manda aqui a los modelos con "motor": "basalt".

Klem abre basalt.exe el mismo, con una copia de tu basalt_config.json que trae un solo modelo y el puerto de los modelos (8081): el
8080 es el de Klem y el de Basalt a la vez, asi que los dos no pueden estar abiertos por separado. Tu archivo no se toca."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import plataforma as p

# lo que en el .json es una ruta relativa a su carpeta
RUTAS = ("model", "expert-profile", "expert-profile-save", "kv-disk", "conversation-cache-dir", "draft-vocab", "vision-exe",
         "shared-expert-arena", "control-vector")
# del bloque "server" solo sirve lo que cambia las respuestas. Puerto, red, clave, pagina y cuando descargarlo los decide Klem
DEL_SERVIDOR = ("temperature", "top-p", "top-k", "min-p", "presence-penalty", "frequency-penalty", "repetition-penalty", "penalty-last-n",
                "seed", "more-samplers", "thinking-temperature", "gbnf-grammar", "force-call-on-reopen")
NO_VAN = ("idle-unload", "idle-sleep", "min-free-vram-mib")
KV_CHICA = ("nvfp4", "q4_0", "k8v4", "k8v5")


def leer(ruta) -> dict:
    """basalt_config.json admite comentarios // hasta el fin de la linea (fuera de las comillas)."""
    try:
        texto = Path(ruta).read_text(encoding="utf-8-sig")
        d = json.loads(re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*', lambda m: m[1] or "", texto))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def entradas(cfg: dict) -> list[dict]:
    return [x for x in cfg.get("models") or [] if isinstance(x, dict) and x.get("model")]


def nombre_de(entrada: dict) -> str:
    return str(entrada.get("alias") or Path(str(entrada["model"]).replace("\\", "/")).stem)


def copia_de(cfg: dict, entrada: dict, carpeta: Path) -> dict:
    """La configuracion de UN modelo, con las rutas completas: vale desde cualquier carpeta."""
    def completas(d: dict) -> dict:
        salida = {}
        for k, v in d.items():
            if k in RUTAS and isinstance(v, str) and not Path(v).is_absolute() and (k == "model" or (carpeta / v).parent.is_dir()):
                v = str((carpeta / v).resolve())
            salida[k] = v
        return salida
    return {"version": cfg.get("version", 2), "models": [completas(entrada)], "engine": completas(cfg.get("engine") or {}),
            "server": dict(cfg.get("server") or {})}


def valor(cfg: dict, opcion: str, defecto=None):
    """Lo que vale una opcion: la del modelo le gana a la de "engine"."""
    e = (entradas(cfg) or [{}])[0]
    return e.get(opcion, (cfg.get("engine") or {}).get(opcion, defecto))


def familia_kv(kv) -> str:
    return "q4_0" if str(kv) in KV_CHICA else "q8_0"


def preparar(m: dict, ctx: int, kv: str, tope: int, mtp: bool = True, cambios: dict | None = None) -> dict:
    """El .json con que se abre: el tuyo (m["config"]) mas lo que decide Klem. m["strataArgs"]: lo que gano al medir."""
    cfg = leer(p.ruta_os(m["config"]))
    e = dict(entradas(cfg)[0])
    motor = {k: v for k, v in (cfg.get("engine") or {}).items() if k not in NO_VAN}
    for k in NO_VAN:
        e.pop(k, None)
    e["max-context"] = int(ctx)
    if familia_kv(valor(cfg, "kv", "fp16")) != familia_kv({"q4_0": "nvfp4", "q8_0": "int8"}.get(kv, kv)):
        e["kv"] = {"q4_0": "nvfp4", "q8_0": "int8"}.get(kv, kv)     # se cambio en Sistema; si no, queda la que trae
    if tope > 0:                                                  # sin poner nada, no tiene tope
        e["reasoning-budget-tokens"] = int(tope)
    for k, v in {**(m.get("strataArgs") or {}), **(cambios or {})}.items():
        if v is None:
            e.pop(k, None)
        else:
            e[k] = v
    if not mtp:
        e["spec"] = 0                                             # sin borrador
    elif str(e.get("spec", motor.get("spec", ""))) in ("0", "1"):
        e.pop("spec", None)                                       # tu archivo lo apaga y aqui se prendio: el largo de siempre
        motor.pop("spec", None)
    server = {k: v for k, v in (cfg.get("server") or {}).items() if k in DEL_SERVIDOR}
    return {"version": cfg.get("version", 2), "models": [e], "engine": motor, "server": {**server, "host": "127.0.0.1"}}


def raiz_de(exe) -> Path:
    """La carpeta de Basalt: basalt.exe vive en bin/ y su .venv al lado."""
    exe = Path(exe)
    return exe.parent.parent if exe.parent.name.lower() == "bin" else exe.parent


def comando(m: dict, run: Path, puerto: int, clave: str = "") -> tuple[list[str], str]:
    exe = Path(p.ruta_os(m["servidor"]))
    # la clave solo se acepta en la linea de comandos (como la de llama-server); el puerto ahi le gana al del archivo
    return [str(exe), "serve", "--config", str(run), "--port", str(puerto)] + (["--api-key", clave] if clave else []), str(raiz_de(exe))


def archivos(m: dict) -> list[Path]:
    f = [Path(p.ruta_os(str(x["model"]))) for x in entradas(leer(p.ruta_os(m.get("config") or "")))[:1]]
    return [x for x in f if x.is_file()]


def ve(m: dict) -> bool:
    """Si esta abierto con la vision encendida ("dynamic", "cpu" o el numero de una tarjeta)."""
    return str(valor(leer(p.ruta_os(m.get("config") or "")), "vision", "off")).lower() not in ("off", "false", "none")


def problema(m: dict) -> str:
    """Por que este modelo no puede abrir ("" = todo en su lugar). Cada version de Basalt trae su propia carpeta."""
    lista = entradas(leer(p.ruta_os(m.get("config") or "")))
    if not lista:
        return f"no existe su configuracion {m.get('config')}"
    if not m.get("servidor") or not Path(p.ruta_os(m["servidor"])).is_file():
        return f"no existe Basalt ({m.get('servidor')}). Si lo actualizaste, corre  klem basalt adoptar"
    if not Path(p.ruta_os(str(lista[0]["model"]))).is_file():
        return f"no existe el modelo {lista[0]['model']}. Si lo moviste, corre  klem basalt adoptar"
    return ""


# ---------------------------------------------------------------- encontrar el Basalt de este PC
def _ejecutable(carpeta: Path) -> Path | None:
    n = "basalt.exe" if p.WINDOWS else "basalt"
    return next((x for x in (carpeta / "bin" / n, carpeta / n) if x.is_file()), None)


def corriendo(lineas: list[tuple[int, list[str], str]]) -> list[dict]:
    """Los Basalt abiertos ahora: {servidor, config, pid}. config vacia = se abrio sin archivo de configuracion."""
    salida, vistos = [], set()
    for pid, args, exe in lineas:
        i = next((i for i, a in enumerate(args[:3]) if re.search(r"(?i)(^|[\\/])basalt(\.exe)?$", a)), None)
        if i is None or args[i + 1:i + 2] != ["serve"]:
            continue
        # la ruta que da el sistema es completa; la escrita puede ser "bin\basalt.exe" o solo "basalt"
        ruta = next((Path(x) for x in (exe, args[i]) if Path(x).is_absolute() and Path(x).is_file()
                     and Path(x).stem.lower() == "basalt"), None)
        j = args.index("--config") + 1 if "--config" in args else 0
        cfg = args[j] if 0 < j < len(args) else next((a.split("=", 1)[1] for a in args if a.startswith("--config=")), "")
        if ruta is None or ruta in vistos:
            continue
        vistos.add(ruta)
        bases = [raiz_de(ruta), ruta.parent]
        if not p.WINDOWS:
            try:
                bases.insert(0, Path(os.readlink(f"/proc/{pid}/cwd")))
            except OSError:
                pass
        hallada = next((b / cfg for b in bases if cfg and (b / cfg).is_file()), None)      # b / ruta completa = la completa
        salida.append({"servidor": str(ruta), "config": str(hallada or ""), "pid": pid})
    return salida


def _version(carpeta: Path) -> list[int]:
    return [int(x) for x in re.findall(r"\d+", (re.search(r"v?(\d+(?:\.\d+)+)", carpeta.name) or [""])[0])]


def instalados() -> list[dict]:
    """Las carpetas de Basalt con su configuracion, la version mas nueva primero."""
    h = Path.home()
    bases = [h, h / "ia", p.IA_BASE, h / "Documents", h / "Downloads", h / "Desktop", h / "OneDrive" / "Escritorio", Path("C:/") if p.WINDOWS else h]
    if os.environ.get("LOCALAPPDATA"):
        bases.append(Path(os.environ["LOCALAPPDATA"]))
    carpetas = [Path(os.environ["ORQ_BASALT_DIR"])] if os.environ.get("ORQ_BASALT_DIR") else []
    for b in dict.fromkeys(bases):
        try:
            dentro = [x for x in b.glob("[Bb]asalt*") if x.is_dir()]
        except OSError:
            continue
        carpetas += [y for x in dentro for y in (x, *(z for z in x.glob("[Bb]asalt*") if z.is_dir()))]     # el .zip a veces trae otra adentro
    salida = {}
    for c in carpetas:
        exe = _ejecutable(c)
        cfgs = [f for f in sorted(c.glob("*.json"), key=lambda f: (f.name != "basalt_config.json", f.name)) if entradas(leer(f))]
        if exe and cfgs:
            salida.setdefault(exe.resolve(), {"servidor": str(exe.resolve()), "config": str(cfgs[0].resolve()), "pid": 0, "_v": _version(c)})
    return sorted(salida.values(), key=lambda x: x["_v"], reverse=True)


def en_disco(log: str) -> str:
    """El aviso de Basalt cuando la RAM no le alcanza y lee expertos del disco: ahi es cuando se arrastra."""
    m = re.search(r"([\d.,]+) experts on SSD \(([^)]*)\)", log)
    return f"{m[1]} expertos leidos del disco ({m[2]}): falta RAM libre" if m else ""
