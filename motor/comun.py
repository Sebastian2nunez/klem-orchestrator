"""Lo que comparten los scripts del motor (optimizar, laboratorio, comparar, medir-oc): modelos.json, el binario de
llama.cpp, un llama-server de prueba en otro puerto, pedidos HTTP y la VRAM. Solo usa la libreria estandar + httpx."""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import statistics
import subprocess
import time
from pathlib import Path

import httpx

KLEM = Path(__file__).resolve().parent.parent
MODFILE = KLEM / "modelos.json"
ORQ_CFG = KLEM / "orquestador" / "orquestador.json"
LAB = KLEM / "laboratorio"
IA_LINUX = Path(os.environ.get("KLEM_IA_LINUX", str(Path.home() / "ia")))
LLAMA_EXE = os.environ.get("ORQ_LLAMA_EXE", str(IA_LINUX / "llama-prism" / "build" / "bin" / "llama-server"))
LLAMA_RAPIDO = os.environ.get("ORQ_LLAMA_RAPIDO", str(IA_LINUX / "llama-kernel" / "build" / "bin" / "llama-server"))
LLAMA_MAINLINE = os.environ.get("ORQ_LLAMA_MAINLINE", str(IA_LINUX / "llama.cpp" / "build" / "bin" / "llama-server"))
PUERTO_ORQ = int(os.environ.get("ORQ_PUERTO", "8080"))
DISCOS = {k.strip().upper(): v.strip() for k, _, v in
          (x.partition("=") for x in os.environ.get("KLEM_DISCOS", "D=/mnt/d").split(";") if "=" in x)}

COLORES = {"cian": "36", "verde": "32", "amarillo": "33", "rojo": "31", "blanco": "1"}


def say(texto: str = "", color: str = "") -> None:
    print(f"\033[{COLORES[color]}m{texto}\033[0m" if color else texto, flush=True)


class Auto:
    """--auto: las preguntas se responden solas con el valor por defecto (lo usa el panel)."""
    activo = False


def preguntar(texto: str, defecto: str) -> str:
    if Auto.activo:
        say(f"{texto} -> {defecto} (automatico)")
        return defecto
    try:
        return input(f"{texto} ").strip() or defecto
    except EOFError:
        return defecto


def fin(texto: str, codigo: int = 1) -> None:
    say()
    say(texto, "amarillo")
    if not Auto.activo:
        try:
            input("Enter para cerrar")
        except EOFError:
            pass
    raise SystemExit(codigo)


def ruta_os(p):
    """'D:\\IA\\...' (configuraciones viejas) -> '/mnt/d/IA/...' (igual que el orquestador)."""
    if not isinstance(p, str):
        return p
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", p)
    if not m or m.group(1).upper() not in DISCOS:
        return p
    return str(Path(DISCOS[m.group(1).upper()]) / m.group(2).replace("\\", "/"))


def leer_json(ruta: Path, defecto):
    try:
        return json.loads(ruta.read_text(encoding="utf-8-sig"))
    except Exception:
        return defecto


def leer_modelos() -> dict:
    return leer_json(MODFILE, {"modelos": []})


def guardar_modelos(datos: dict) -> None:
    tmp = MODFILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(MODFILE)


def modelo(mid: str) -> dict | None:
    for m in leer_modelos().get("modelos", []):
        if m.get("id") == mid:
            return {k: ruta_os(v) if k in ("archivo", "mmproj", "mtp", "config") else v for k, v in m.items()}
    return None


def ajustes(mid: str) -> dict:
    return (leer_json(ORQ_CFG, {}).get("ajustes") or {}).get(mid) or {}


BINARIOS = {"prism": LLAMA_EXE, "mainline": LLAMA_MAINLINE, "rapido": LLAMA_RAPIDO}


def binario(m: dict, forzado: str = "") -> str:
    """Como binario_llama del orquestador (parte 01). forzado: una ruta o prism / mainline / rapido."""
    forzado = BINARIOS.get(forzado, forzado)
    if forzado:
        return forzado
    b = str(m.get("binario") or "")
    exe = BINARIOS.get(b, ruta_os(b))
    if exe and Path(exe).exists():
        return exe
    return LLAMA_RAPIDO if m.get("binarioRapido") and Path(LLAMA_RAPIDO).exists() else LLAMA_EXE


def nombre_binario(exe: str) -> str:
    """Nombre corto del binario: la carpeta bajo ~/ia (llama-prism, llama.cpp...)."""
    try:
        return Path(exe).resolve().relative_to(IA_LINUX.resolve()).parts[0]
    except ValueError:
        return "binario"


_ayudas: dict[str, str] = {}


def ayuda(exe: str) -> str:
    if exe not in _ayudas:
        try:
            r = subprocess.run([exe, "--help"], capture_output=True, text=True, timeout=30)
            _ayudas[exe] = r.stdout + r.stderr
        except Exception:
            _ayudas[exe] = ""
    return _ayudas[exe]


def args_expertos(m: dict, exe: str, cpu_moe: int | None = None) -> list[str]:
    """Expertos en RAM: otCpu (reparto fino del optimizador) o cpuMoe capas completas."""
    cpu_moe = m.get("cpuMoe") if cpu_moe is None else cpu_moe
    if cpu_moe is None and m.get("otCpu"):
        return [x for p in m["otCpu"] for x in ("-ot", f"{p}=CPU")]
    if not cpu_moe:
        return []
    if "n-cpu-moe" in ayuda(exe):
        return ["--n-cpu-moe", str(int(cpu_moe))]
    return ["-ot", "blk\\.(" + "|".join(str(i) for i in range(int(cpu_moe))) + ")\\.ffn_.*_exps\\.weight=CPU"]


def mediana(valores: list[float]) -> float:
    return statistics.median_low(valores) if valores else 0.0


def vram() -> tuple[int, int]:
    """(usada, total) en MiB; (0, 0) si no se puede leer."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
        usado, total = (int(x.strip()) for x in out.splitlines()[0].split(","))
        return usado, total
    except Exception:
        return 0, 0


def puerto_ocupado(puerto: int) -> list[tuple[str, int]]:
    """(nombre, pid) de lo que escucha en un puerto (ss)."""
    try:
        out = subprocess.run(["ss", "-ltnpH", f"sport = :{puerto}"], capture_output=True, text=True, timeout=10).stdout
        return [(n, int(p)) for n, p in re.findall(r'\("([^"]+)",pid=(\d+)', out)]
    except Exception:
        return []


def matar_en_puerto(puerto: int, nombres=("llama", "python", "strata")) -> None:
    for nombre, pid in puerto_ocupado(puerto):
        if nombre.lower().startswith(nombres):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def liberar_orquestador(que_hace: str) -> None:
    """Si el orquestador esta corriendo, le pide soltar la tarjeta (sin apagarlo: la app y Cline siguen conectados)."""
    try:
        est = httpx.get(f"http://127.0.0.1:{PUERTO_ORQ}/api/estado", timeout=3).json()
    except Exception:
        return
    if est.get("modelo"):
        say("El orquestador tiene un modelo cargado. Si el chat o Cline lo estan usando, se corta.", "amarillo")
        if preguntar(f"Lo descargo para {que_hace}? (s/n)", "s").lower() != "s":
            fin("Cancelado.")
    try:
        httpx.post(f"http://127.0.0.1:{PUERTO_ORQ}/api/descargar", timeout=90)
    except Exception:
        pass
    say("Orquestador: tarjeta liberada. No uses el chat mientras esto corre (volveria a cargar un modelo).", "amarillo")
    time.sleep(3)


class Servidor:
    """llama-server (o Strata) de prueba en un puerto propio. Se usa con 'with': al salir se cierra entero."""

    def __init__(self, args: list[str], puerto: int, log: Path, cwd: str | None = None, limite: int = 420) -> None:
        self.args, self.puerto, self.log, self.cwd, self.limite = args, puerto, log, cwd, limite
        self.proc: subprocess.Popen | None = None
        self.url = f"http://127.0.0.1:{puerto}"

    def __enter__(self) -> "Servidor":
        matar_en_puerto(self.puerto)          # una prueba colgada de una corrida anterior
        self.log.parent.mkdir(parents=True, exist_ok=True)
        with open(self.log, "w", encoding="utf-8", errors="replace") as f:
            self.proc = subprocess.Popen(self.args, cwd=self.cwd, stdout=f, stderr=subprocess.STDOUT,
                                         stdin=subprocess.DEVNULL, start_new_session=True)
        return self

    def esperar(self) -> bool:
        fin_t = time.time() + self.limite
        while time.time() < fin_t and self.proc.poll() is None:
            try:
                if httpx.get(f"{self.url}/health", timeout=3).status_code == 200:
                    time.sleep(2)
                    return True
            except Exception:
                pass
            time.sleep(2)
        return False

    def texto_log(self) -> str:
        try:
            return self.log.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def post(self, ruta: str, cuerpo: dict, timeout: float = 900) -> dict:
        r = httpx.post(self.url + ruta, json=cuerpo, timeout=httpx.Timeout(timeout, connect=10))
        r.raise_for_status()
        return r.json()

    def __exit__(self, *exc) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
                self.proc.wait(timeout=10)
            except Exception:
                try:
                    os.killpg(self.proc.pid, signal.SIGKILL)
                except OSError:
                    pass
        time.sleep(3)                          # que la tarjeta suelte la memoria


def python_para_tests() -> str:
    return shutil.which("python3") or shutil.which("python") or ""
