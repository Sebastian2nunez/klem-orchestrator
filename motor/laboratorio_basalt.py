"""Laboratorio de Basalt para una RTX 50 de 8 GB: mide, cambia UNA cosa a la vez, y se queda solo con lo que gana en TU PC.

  python laboratorio_basalt.py revisar                    mira el PC (RAM, tarjeta, disco, quien ocupa la VRAM). No cambia ni carga nada
  python laboratorio_basalt.py probar                     prueba los ajustes, uno por uno (cerca de 20 cargas del modelo)
  python laboratorio_basalt.py probar --solo ram,largo    solo esos grupos: ram, vram, borrador, bus, lectura, largo
  python laboratorio_basalt.py version CARPETA_NUEVA      tu Basalt de hoy contra otra version, con la misma configuracion
  python laboratorio_basalt.py modelo OTRO.basalt         tu modelo de hoy contra otro archivo, con la misma configuracion
  python laboratorio_basalt.py url http://127.0.0.1:8080  mide lo que ya este abierto (Strata, llama.cpp, Klem...) sin tocarlo
  python laboratorio_basalt.py ver                        todo lo medido hasta ahora

Tu basalt_config.json nunca se cambia. Lo que gana queda en un archivo NUEVO, resultados/basalt_config.ganador.json, y para volver
atras basta abrir Basalt con el de siempre. No instala ni baja nada, no toca overclock, BIOS ni Windows, y no cierra tus programas.
Solo biblioteca estandar de Python (3.10 o mas nuevo). Opciones: --config RUTA, --alias NOMBRE, --ctx-largo 100000."""
from __future__ import annotations

import argparse
import base64
import csv
import ctypes
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

WIN = sys.platform == "win32"
AQUI = Path(os.environ.get("LAB_SALIDA") or Path(__file__).resolve().parent / "resultados")
PUERTO = int(os.environ.get("LAB_PUERTO", "8093"))
GANA = 1.04                 # menos de 4 % no cuenta, y tampoco lo que no supere el ruido medido
VRAM_MIN = 150              # MiB que deben sobrar en el peor momento: con la VRAM llena, Windows usa RAM y todo se arrastra
RAM_MIN = 1.0               # GB
CAMPOS = ["fecha", "grupo", "prueba", "ok", "escribe", "prosa", "codigo", "lee", "escribe_largo", "tokens_largo", "vram_libre_mib",
          "ram_libre_gb", "expertos_gpu", "en_vram_pct", "en_disco", "carga_s", "version", "cambios", "motivo"]
CUENTO = "Escribe un cuento sobre un farero que encuentra una radio. Al menos ocho parrafos."
CODIGO = "Escribe en Python una clase Inventario con agregar, quitar, buscar y total, con docstrings y manejo de errores."
FRASE = "La historia de la computacion pasa por calculadoras mecanicas, tubos de vacio, transistores y circuitos integrados. "
RUTAS = ("model", "expert-profile", "expert-profile-save", "kv-disk", "conversation-cache-dir", "draft-vocab", "vision-exe")


def di(t: str = "") -> None:
    print(t, flush=True)


def fin(t: str) -> None:
    di("\n" + t)
    raise SystemExit(1)


def correr(args: list[str], limite: float = 60) -> str:
    try:
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=limite)
        return r.stdout + ("\n" + r.stderr if r.returncode else "")
    except (OSError, subprocess.TimeoutExpired):
        return ""


# ---------------------------------------------------------------- tu configuracion
def leer(f: Path) -> dict:
    """basalt_config.json admite comentarios // fuera de las comillas."""
    try:
        t = Path(f).read_text(encoding="utf-8-sig")
        d = json.loads(re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*', lambda m: m[1] or "", t))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def entradas(cfg: dict) -> list[dict]:
    return [m for m in cfg.get("models") or [] if isinstance(m, dict) and m.get("model")]


def nombre(e: dict) -> str:
    return str(e.get("alias") or Path(str(e["model"]).replace("\\", "/")).stem)


def ejecutable(carpeta: Path, n: str = "basalt") -> Path | None:
    n += ".exe" if WIN else ""
    return next((x for x in (carpeta / "bin" / n, carpeta / n) if x.is_file()), None)


def buscar_config() -> Path | None:
    h = Path.home()
    bases = [Path.cwd(), h, h / "ia", h / "Documents", h / "Downloads", h / "Desktop", h / "OneDrive" / "Escritorio", h / "OneDrive" / "Desktop"]
    bases += [Path(f"{d}:/") for d in "CDE"] if WIN else []
    halladas = []
    for b in bases:
        try:
            dentro = [b, *(x for x in b.glob("[Bb]asalt*") if x.is_dir())]
        except OSError:
            continue
        for c in dentro:
            for d in (c, *(x for x in c.glob("[Bb]asalt*") if c is not b and x.is_dir())):
                f = d / "basalt_config.json"
                if ejecutable(d) and entradas(leer(f)):
                    v = [int(x) for x in re.findall(r"\d+", (re.search(r"v?(\d+(?:\.\d+)+)", d.name) or [""])[0])]
                    halladas.append((v, f.resolve()))
    return max(halladas, key=lambda x: (x[0], str(x[1])))[1] if halladas else None


class Base:
    """Tu Basalt de hoy: el programa, tu archivo y el modelo que se mide."""

    def __init__(self, a: argparse.Namespace) -> None:
        f = Path(a.config).resolve() if a.config else buscar_config()
        if not f or not entradas(leer(f)):
            fin("No encontre tu basalt_config.json. Repite con  --config \"RUTA\\basalt_config.json\"")
        self.archivo, self.cfg, self.carpeta = f, leer(f), f.parent
        exe = ejecutable(self.carpeta) or ejecutable(self.carpeta.parent)
        if not exe and getattr(a, "basalt", ""):
            exe = ejecutable(Path(a.basalt).resolve())
        if not exe:
            fin(f"No encontre basalt.exe junto a {f}. Repite con  --basalt \"CARPETA DE BASALT\"")
        self.exe = exe
        lista = entradas(self.cfg)
        self.e = next((x for x in lista if a.alias and nombre(x) == a.alias), None if a.alias else lista[0])
        if self.e is None:
            fin(f"No hay un modelo {a.alias}. Estan: {', '.join(nombre(x) for x in lista)}")
        self.e = self.completa(self.e)
        if not Path(self.e["model"]).is_file():
            fin(f"No existe el modelo {self.e['model']}")

    def completa(self, d: dict) -> dict:
        s = {}
        for k, v in d.items():
            if k in RUTAS and isinstance(v, str) and not Path(v).is_absolute():
                v = str((self.carpeta / v).resolve())
            s[k] = v
        return s

    def valor(self, k: str, defecto=None):
        return self.e.get(k, (self.cfg.get("engine") or {}).get(k, defecto))

    def con(self, cambios: dict, todos: bool = False) -> dict:
        """Tu configuracion mas unos cambios (None = quitar la opcion). Con un solo modelo, salvo que se pidan todos."""
        motor = self.completa(self.cfg.get("engine") or {})
        e = dict(self.e)
        otros = [self.completa(x) for x in entradas(self.cfg)] if todos else []
        for k, v in cambios.items():
            if k in motor:                         # era de todos: los demas modelos la conservan
                de_todos = motor.pop(k)
                for x in otros:
                    x.setdefault(k, de_todos)
            e.pop(k, None)
            if v is not None:
                e[k] = v
        lista = [e if nombre(x) == nombre(self.e) else x for x in otros] or [e]
        return {"version": self.cfg.get("version", 2), "models": lista, "engine": motor, "server": dict(self.cfg.get("server") or {})}


# ---------------------------------------------------------------- mirar el PC mientras corre
def vram() -> tuple[int, int]:
    """(usada, total) en MiB."""
    try:
        u, t = correr(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"], 10).splitlines()[0].split(",")
        return int(u), int(t)
    except (IndexError, ValueError):
        return 0, 0


def ram_gb() -> tuple[float, float]:
    """(libre, total) en GB."""
    if WIN:
        class M(ctypes.Structure):
            _fields_ = [("n", ctypes.c_ulong), ("carga", ctypes.c_ulong)] + [(x, ctypes.c_ulonglong) for x in "abcdefg"]
        m = M()
        m.n = ctypes.sizeof(M)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.b / 2**30, m.a / 2**30
    try:
        d = dict(re.findall(r"(\w+):\s+(\d+)", Path("/proc/meminfo").read_text()))
        return int(d["MemAvailable"]) / 2**20, int(d["MemTotal"]) / 2**20
    except (OSError, KeyError):
        return 0.0, 0.0


class Vigia(threading.Thread):
    """El peor momento: lo minimo que quedo libre de VRAM y de RAM."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.seguir, self.vram, self.ram = True, [], []

    def run(self) -> None:
        while self.seguir:
            u, t = vram()
            if t:
                self.vram.append(t - u)
            self.ram.append(ram_gb()[0])
            time.sleep(1)

    def peor(self) -> tuple[int, float]:
        self.seguir = False
        self.join(12)
        return (min(self.vram) if self.vram else 0), round(min(self.ram), 1) if self.ram else 0.0


# ---------------------------------------------------------------- abrir y preguntar
def http(url: str, cuerpo: dict | None = None, limite: float = 900):
    r = urllib.request.Request(url, None if cuerpo is None else json.dumps(cuerpo).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=limite) as x:
        t = x.read().decode("utf-8", "replace")
    try:
        return json.loads(t)
    except ValueError:
        return t


class Servidor:
    def __init__(self, exe: Path, cfg: dict, puerto: int = PUERTO) -> None:
        self.exe, self.cfg, self.puerto, self.url = exe, cfg, puerto, f"http://127.0.0.1:{puerto}"
        self.log, self.proc = AQUI / "ultimo-servidor.log", None

    def __enter__(self) -> "Servidor":
        AQUI.mkdir(parents=True, exist_ok=True)
        # solo este PC, y sin abrir el navegador ni descargarse solo a mitad de una medida
        s = {k: v for k, v in self.cfg["server"].items() if k not in ("open", "web-port", "idle-unload", "idle-sleep", "api-key", "api-key-file")}
        run = AQUI / "ultima-configuracion.json"
        run.write_text(json.dumps({**self.cfg, "server": {**s, "host": "127.0.0.1", "port": self.puerto}}, indent=2, ensure_ascii=False),
                       encoding="utf-8")
        raiz = self.exe.parent.parent if self.exe.parent.name.lower() == "bin" else self.exe.parent
        with open(self.log, "w", encoding="utf-8") as f:
            self.proc = subprocess.Popen([str(self.exe), "serve", "--config", str(run), "--port", str(self.puerto)], cwd=raiz, stdout=f,
                                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=not WIN,
                                         creationflags=0x08000000 if WIN else 0)
        return self

    def esperar(self, limite: float = 900) -> bool:
        t = time.time() + limite
        while time.time() < t and self.proc.poll() is None:
            try:
                d = http(self.url + "/health", limite=5)
                if not isinstance(d, dict) or (d.get("loaded") is not False and str(d.get("status")).lower() not in ("starting", "loading")):
                    return True
            except OSError:
                pass
            time.sleep(1)
        return False

    def __exit__(self, *_) -> None:
        if self.proc and self.proc.poll() is None:
            if WIN:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True)
            else:
                import signal
                os.killpg(self.proc.pid, signal.SIGTERM)
        try:
            self.proc.wait(30)
        except Exception:
            pass
        time.sleep(3 if vram()[1] else 0)       # que la tarjeta suelte la memoria

    def texto(self) -> str:
        t = self.log.read_text(encoding="utf-8", errors="replace") if self.log.exists() else ""
        m = re.search(r"engine log: (.+)", t)
        try:
            return t + "\n" + Path(m[1].strip()).read_text(encoding="utf-8", errors="replace")[-200000:] if m else t
        except OSError:
            return t


def metricas(url: str) -> dict:
    """Cuantos expertos hay en la tarjeta y de donde salieron los que se usaron (Basalt lo cuenta en /metrics)."""
    try:
        t = str(http(url + "/metrics", limite=10))
    except OSError:
        return {}
    d = {"uso": {}}
    for linea in t.splitlines():
        m = re.match(r"(basalt_\w+)(\{[^}]*\})?\s+([\d.eE+]+)$", linea)
        if not m:
            continue
        if m[1] == "basalt_expert_lookups_total":
            x = re.search(r'tier="(\w+)"', m[2] or "")
            d["uso"][x[1] if x else "?"] = float(m[3])
        elif m[1] in ("basalt_gpu_expert_slots", "basalt_experts_spilled"):
            d[m[1]] = int(float(m[3]))
    return d


def pedir(url: str, modelo: str, texto: str, n: int) -> dict:
    t0 = time.time()
    r = http(url + "/v1/chat/completions", {"model": modelo, "messages": [{"role": "user", "content": texto}], "max_tokens": n,
                                            "temperature": 0.6, "seed": 7, "reasoning_effort": "none",
                                            "chat_template_kwargs": {"enable_thinking": False}})
    seg = time.time() - t0
    t, u = r.get("timings") or {}, r.get("usage") or {}
    gen = t.get("generated") or t.get("predicted_n") or u.get("completion_tokens") or 0
    ms = t.get("decode_ms") or t.get("predicted_ms")
    leidos = t.get("prompt_n") or t.get("prompt_tokens") or u.get("prompt_tokens") or 0
    return {"escribe": float(t.get("predicted_per_second") or 0) or (gen * 1000 / ms if ms else gen / seg if seg else 0),
            "lee": float(t.get("prompt_per_second") or 0) or (leidos * 1000 / t["prompt_ms"] if t.get("prompt_ms") else 0),
            "tokens": int(u.get("prompt_tokens") or leidos), "generados": int(gen)}


def largo_de(tokens: int, marca: str) -> str:
    return f"[{marca}] " + "".join(f"{i}. {FRASE}" for i in range(tokens // 34)) + "\nCuenta en varios parrafos de que trata el texto."


def medir_url(url: str, ctx_largo: int = 0, vueltas: int = 3) -> dict:
    """Mitad prosa y mitad codigo (el borrador acierta mucho mas en codigo), y la lectura de un texto largo."""
    try:
        mid = str(http(url + "/v1/models", limite=20)["data"][0]["id"])
    except (OSError, KeyError, IndexError, TypeError):
        mid = "modelo"
    pedir(url, mid, "Di hola.", 16)
    pedir(url, mid, CUENTO, 200)                 # calentar: los expertos que usa esta conversacion suben a la tarjeta
    prosa = [pedir(url, mid, f"{i}. {CUENTO}", 300)["escribe"] for i in range(vueltas)]
    codigo = [pedir(url, mid, f"{i}. {CODIGO}", 300)["escribe"] for i in range(vueltas)]
    marca = str(time.time_ns())                 # distinta cada vez: si no, contesta con lo que ya tenia leido
    lee = [pedir(url, mid, largo_de(16000, f"{marca}-{i}"), 8)["lee"] for i in range(2)]
    f = {"prosa": round(statistics.median(prosa), 1), "codigo": round(statistics.median(codigo), 1), "lee": round(max(lee))}
    f["escribe"] = round((f["prosa"] + f["codigo"]) / 2, 1)
    if ctx_largo:
        r = [pedir(url, mid, largo_de(ctx_largo, marca + "-largo"), 250) for _ in range(3)]      # la primera lee, las otras ya lo tienen
        f["escribe_largo"], f["tokens_largo"] = round(statistics.median(x["escribe"] for x in r[1:]), 1), r[0]["tokens"]
    return f


# ---------------------------------------------------------------- el experimento
def guardar(f: dict) -> None:
    AQUI.mkdir(parents=True, exist_ok=True)
    salida, nuevo = AQUI / "medidas.csv", not (AQUI / "medidas.csv").exists()
    with open(salida, "a", encoding="utf-8", newline="") as h:
        w = csv.DictWriter(h, CAMPOS, extrasaction="ignore")
        if nuevo:
            w.writeheader()
        w.writerow({**f, "fecha": time.strftime("%Y-%m-%d %H:%M")})


def probar(exe: Path, cfg: dict, prueba: str, cambios: dict, grupo: str = "", ctx_largo: int = 0) -> dict:
    di(f"\n-> {prueba} ...")
    f = {"grupo": grupo, "prueba": prueba, "ok": False, "escribe": 0.0, "lee": 0.0, "escribe_largo": 0.0, "en_disco": 0, "motivo": "",
         "cambios": json.dumps(cambios), "version": exe.parent.parent.name}
    t0, v = time.time(), Vigia()
    v.start()
    with Servidor(exe, cfg) as s:
        if not s.esperar():
            f["motivo"] = "no abrio: " + (ultimo_error(s.texto()) or f"mira {s.log}")
        else:
            f["carga_s"] = round(time.time() - t0)
            try:
                f.update(medir_url(s.url, ctx_largo))
            except (OSError, ValueError, KeyError) as e:
                f["motivo"] = f"fallo al contestar: {e}"
            m = metricas(s.url)
            uso = m.get("uso") or {}
            f["expertos_gpu"], f["en_disco"] = m.get("basalt_gpu_expert_slots", ""), m.get("basalt_experts_spilled", 0)
            f["en_vram_pct"] = round(100 * uso.get("vram", 0) / sum(uso.values()), 1) if sum(uso.values()) else ""
            aviso = re.search(r"([\d.,]+) experts on SSD", s.texto())
            f["en_disco"] = f["en_disco"] or (int(re.sub(r"\D", "", aviso[1])) if aviso else 0)
            tope = re.search(r"page-locked complement bounded to ([\d.]+) GiB", s.texto())
            f["tope_ram"] = tope[1] if tope else ""
    f["vram_libre_mib"], f["ram_libre_gb"] = v.peor()
    if not f["motivo"]:
        if f["vram_libre_mib"] and f["vram_libre_mib"] < VRAM_MIN:
            f["motivo"] = "deja muy poca VRAM libre"
        elif f["ram_libre_gb"] < RAM_MIN:
            f["motivo"] = "deja muy poca RAM libre"
    f["ok"] = f["escribe"] > 0 and not f["motivo"]
    guardar(f)
    di(f"   escribe {f['escribe']} t/s (prosa {f.get('prosa', 0)}, codigo {f.get('codigo', 0)})   lee {f['lee']:.0f} t/s"
       + (f"   con {f['tokens_largo']} tokens de charla: {f['escribe_largo']} t/s" if f.get("tokens_largo") else ""))
    di(f"   peor momento: {f['vram_libre_mib']} MiB de VRAM y {f['ram_libre_gb']} GB de RAM libres"
       + (f" · expertos en la tarjeta {f['expertos_gpu']}" if f.get("expertos_gpu") else "")
       + (f" · OJO, {f['en_disco']} leidos del disco" if f["en_disco"] else "") + (f"\n   {f['motivo']}" if f["motivo"] else ""))
    return f


def ultimo_error(t: str) -> str:
    x = [y.strip() for y in t.splitlines() if re.search(r"(?i)error|refus|needs|unknown|not found|missing", y)]
    return x[-1][:220] if x else ""


def tarjeta_libre() -> None:
    """No cierra nada: avisa y se detiene."""
    lista = correr(["tasklist", "/FO", "CSV", "/NH"] if WIN else ["ps", "-eo", "comm"]).lower()
    abiertos = [x for x in ("basalt", "strata", "llama-server", "ollama_llama_server", "blender", "unity") if
                (f'"{x}.exe"' in lista if WIN else re.search(rf"^{x}$", lista, re.M))]
    if abiertos:
        fin(f"Cierra primero: {', '.join(abiertos)}. Dos programas en la tarjeta arruinan la medida.")
    u, t = vram()
    if t and u > 2500:
        fin(f"La tarjeta ya tiene {u} MiB ocupados. Cierra juegos, ComfyUI o el navegador con videos, y repite. "
            "Para ver quien es:  python laboratorio_basalt.py revisar")
    if t:
        di(f"VRAM ocupada por el escritorio: {u} MiB de {t}. RAM libre: {ram_gb()[0]:.1f} GB. No uses el PC para otra cosa mientras mide.")


def grupos(b: Base, topado: bool, ctx_largo: int) -> list[tuple[str, str, str, list[dict]]]:
    """(grupo, que se mira, por que, cambios a probar). Cada uno se queda solo si gana en lo que se mira."""
    reserva = int(b.valor("vram-reserve-mib", 700) or 700)
    borrador = "nada" if str(b.valor("spec", "")) in ("0", "1") else str(b.valor("drafter", "dflash2"))
    ctx = int(b.valor("max-context", 8192))
    ram = [{"resident-budget-gib": x} for x in (15, 16.5)] if topado and not b.valor("resident-budget-gib") else []
    lista = [
        ("ram", "escribe", "Basalt en Windows fija en RAM hasta el 45 % del total; lo que sobra lo lee del archivo", ram),
        ("vram", "escribe", "cada 100 MiB que se sueltan son unos 59 expertos mas en la tarjeta",
         [{"vram-reserve-mib": x} for x in (700, 512, 384) if x < reserva]),
        ("borrador", "escribe", "adivinar tokens acelera, pero el borrador ocupa VRAM que los expertos querrian",
         [{"drafter": d, "spec": None} for d in ("mtp", "dflash2") if d != borrador] + ([{"spec": 0}] if borrador != "nada" else [])),
        ("bus", "escribe", "con PCIe 3.0 mover 96 expertos por vuelta puede costar mas de lo que ayuda",
         [{"adapt-swaps": 48}, {"adapt-swaps": 24}, {"adapt-every": 3}]),
        ("lectura", "lee", "cuanto del texto largo procesa la CPU mientras los expertos cruzan el bus", [{"prefill-cpu-share": x} for x in (0.75, 0.45)]),
        ("largo", "escribe_largo", "en charlas largas la memoria del chat le quita sitio a los expertos; esto deja en RAM lo mas viejo",
         [{"kv-resident": x} for x in (65536, 32768) if x < min(ctx, ctx_largo)]),
    ]
    return [x for x in lista if x[3]]


def cmd_probar(a: argparse.Namespace) -> int:
    b = Base(a)
    tarjeta_libre()
    solo = {x.strip() for x in a.solo.split(",") if x.strip()}
    ctx = int(b.valor("max-context", 8192))
    ctx_largo = min(a.ctx_largo, int(ctx * 0.85)) if not solo or "largo" in solo else 0
    di(f"Basalt: {b.exe}\nModelo: {nombre(b.e)}, contexto {ctx} (no se cambia)\nTu archivo: {b.archivo} (no se cambia)")
    # dos veces lo mismo: la diferencia es el ruido de este PC
    b1 = probar(b.exe, b.con({}), "como esta hoy, 1", {}, "base", ctx_largo)
    if not b1["ok"] and not b1["escribe"]:
        fin(f"No pude medir tu configuracion actual: {b1['motivo']}")
    b2 = probar(b.exe, b.con({}), "como esta hoy, 2", {}, "base", ctx_largo)
    ruido = max((abs(b1[k] - b2[k]) / max(b1[k], b2[k], 1) for k in ("escribe", "lee")), default=0)
    pide = max(GANA, 1 + 1.5 * ruido)
    di(f"\nRuido entre dos medidas iguales: {ruido:.1%}. Solo cuenta como mejora lo que pase de {pide - 1:.0%}.")
    mejor = b1 if b1["escribe"] >= b2["escribe"] else b2
    gana, notas = {}, []
    topado = bool(b1["en_disco"] or b2["en_disco"])
    if b1.get("tope_ram"):
        di(f"Basalt puso un tope de {b1['tope_ram']} GiB a los expertos fijados en RAM" + (" y algunos quedaron en el disco." if topado else ", y alcanzo."))
    lista = [g for g in grupos(b, topado or "ram" in solo, ctx_largo or 0) if not solo or g[0] in solo]
    di("Se probaran: " + ", ".join(f"{g[0]} ({len(g[3])})" for g in lista))
    for grupo, mira, porque, pruebas in lista:
        di(f"\n=== {grupo}: {porque} ===")
        if mira == "escribe_largo" and gana:       # la charla larga con lo que ya gano, para no darle a este ajuste merito ajeno
            f = probar(b.exe, b.con(gana), "lo ganado hasta aqui", gana, grupo, ctx_largo)
            mejor = f if f["ok"] else mejor
        for c in pruebas:
            nuevo = {**gana, **c}
            f = probar(b.exe, b.con(nuevo), ", ".join(f"{k} {'de fabrica' if v is None else v}" for k, v in c.items()), nuevo, grupo,
                       ctx_largo if mira == "escribe_largo" else 0)
            # lo que se mira tiene que ganar, y escribir y leer no pueden caer mas que el ruido
            bien = f["ok"] and f[mira] > mejor[mira] * pide and all(f[k] >= mejor[k] / pide for k in ("escribe", "lee"))
            if f["ok"] and f["en_disco"] > mejor["en_disco"] and mira != "escribe_largo":
                bien = False
            di("   SE QUEDA" if bien else "   no gana lo suficiente")
            if bien:
                notas.append(f"{grupo}: {mejor[mira]} -> {f[mira]} t/s")
                gana, mejor = nuevo, {**mejor, **{k: v for k, v in f.items() if k != "escribe_largo" or v}}
            elif not f["ok"] and grupo == "vram":
                break                          # mas abajo es peor
    if not gana:
        di("\nNada le gano a tu configuracion de hoy. Eso tambien es un resultado: ya estaba bien afinada.")
        return 0
    di("\n=== Comprobacion final: ganador, hoy, hoy, ganador ===")
    g1 = probar(b.exe, b.con(gana), "ganador, 1", gana, "final", ctx_largo)
    h1 = probar(b.exe, b.con({}), "como esta hoy, 3", {}, "final", ctx_largo)
    h2 = probar(b.exe, b.con({}), "como esta hoy, 4", {}, "final", ctx_largo)
    g2 = probar(b.exe, b.con(gana), "ganador, 2", gana, "final", ctx_largo)
    tabla([("escribir", "escribe"), ("  prosa", "prosa"), ("  codigo", "codigo"), ("leer", "lee"), ("escribir en charla larga", "escribe_largo")],
          "hoy", [h1, h2], "ganador", [g1, g2])
    if not (g1["ok"] and g2["ok"]):
        fin("El ganador fallo en la comprobacion, asi que no lo guardo. Revisa  resultados/medidas.csv")
    if not any(sum(x[k] for x in (g1, g2)) > sum(x[k] for x in (h1, h2)) * GANA for k in ("escribe", "lee", "escribe_largo")):
        fin("Juntos no se sostuvo la mejora: era ruido. Quedate con tu configuracion de hoy.")
    destino = AQUI / "basalt_config.ganador.json"
    if destino.exists():
        shutil.copy2(destino, destino.with_suffix(f".{time.strftime('%Y%m%d-%H%M%S')}.json"))
    destino.write_text(json.dumps(b.con(gana, todos=True), indent=2, ensure_ascii=False), encoding="utf-8")
    di(f"\nGanaron: {'; '.join(notas)}\nCambios: {json.dumps(gana)}\nQueda en: {destino}\n"
       f"Para usarlo:  \"{b.exe}\" serve --config \"{destino}\"   (o  klem basalt adoptar \"{destino}\")\n"
       f"Para volver atras: abre Basalt como siempre. {b.archivo.name} sigue igual.")
    return 0


def tabla(filas: list, na: str, a: list[dict], nb: str, c: list[dict]) -> None:
    di(f"\n{'t/s':<26}{na:>12}{nb:>12}{'cambio':>10}")
    for titulo, k in filas:
        x, y = (statistics.mean(float(r.get(k) or 0) for r in g) for g in (a, c))
        if x and y:
            di(f"{titulo:<26}{x:>12.1f}{y:>12.1f}{(y / x - 1):>+10.0%}")


def duelo(a: argparse.Namespace, b: Base, na: str, ea: Path, ca: dict, nb: str, eb: Path, cb: dict) -> tuple[list, list]:
    """A B B A: si el PC se va calentando o llenando, les toca parejo a los dos."""
    ctx_largo = min(a.ctx_largo, int(int(b.valor("max-context", 8192)) * 0.85))
    r = {na: [], nb: []}
    for quien, exe, cfg in ((na, ea, ca), (nb, eb, cb), (nb, eb, cb), (na, ea, ca)):
        f = probar(exe, cfg, f"{quien}, {len(r[quien]) + 1}", {}, "duelo", ctx_largo)
        r[quien].append(f)
        if not f["escribe"]:
            fin(f"{quien} no se pudo medir: {f['motivo']}")
    tabla([("escribir", "escribe"), ("  prosa", "prosa"), ("  codigo", "codigo"), ("leer", "lee"), ("escribir en charla larga", "escribe_largo"),
           ("VRAM libre (MiB)", "vram_libre_mib"), ("RAM libre (GB)", "ram_libre_gb")], na, r[na], nb, r[nb])
    return r[na], r[nb]


def cmd_version(a: argparse.Namespace) -> int:
    b = Base(a)
    carpeta = Path(a.cual).resolve()
    nuevo = ejecutable(carpeta)
    if not nuevo:
        fin(f"No encontre basalt en {carpeta}")
    faltan = [x for x in ("cublas64_13.dll", "cublasLt64_13.dll") if WIN and not (nuevo.parent / x).exists() and (b.exe.parent / x).exists()]
    if faltan:
        fin(f"Le faltan {' y '.join(faltan)}. Copialos desde {b.exe.parent} a {nuevo.parent}")
    raiz = nuevo.parent.parent
    if (raiz / "pyproject.toml").exists() and not (raiz / ".venv").exists():
        fin(f"Falta su Python. En una terminal:  cd \"{raiz}\"  y despues  uv sync")
    tarjeta_libre()
    di(f"hoy   = {b.exe.parent.parent.name}\nnueva = {raiz.name}")
    duelo(a, b, "hoy", b.exe, b.con({}), "nueva", nuevo, b.con({}))
    # con todos tus modelos en el archivo: un usuario de Windows reporto que tras descargar uno ya no cargaba ninguno (0.12.0, #4961)
    di("\n-> la version nueva, soltar la tarjeta y volver a cargar, con todos tus modelos en el archivo ...")
    with Servidor(nuevo, b.con({}, todos=True)) as s:
        try:
            if not s.esperar():
                raise OSError("no abrio")
            pedir(s.url, nombre(b.e), "Di hola.", 8)
            di(f"   soltar: {http(s.url + '/unload', {}, 120)}")
            time.sleep(4)
            pedir(s.url, nombre(b.e), "Di hola otra vez.", 8)
            di("   volvio a cargar bien: gpu.py podra pedirle la tarjeta como siempre")
        except (OSError, ValueError) as e:
            di(f"   FALLO ({e}). No la uses con gpu.py todavia: tu version de hoy sigue intacta. Detalle en {s.log}")
    destino = AQUI / "basalt_config.version-nueva.json"
    destino.write_text(json.dumps(b.con({}, todos=True), indent=2, ensure_ascii=False), encoding="utf-8")
    di(f"\nPara usar la nueva:  \"{nuevo}\" serve --config \"{destino}\"   (tu misma configuracion, con las rutas completas)"
       "\nLa de hoy no se toco: para volver, abrela como siempre.")
    return 0


def cmd_modelo(a: argparse.Namespace) -> int:
    b = Base(a)
    otro = Path(a.cual).resolve()
    if not otro.is_file():
        fin(f"No existe {otro}")
    tarjeta_libre()
    duelo(a, b, "hoy", b.exe, b.con({}), "el otro", b.exe, b.con({"model": str(otro), "alias": otro.stem, "expert-profile": None,
                                                                "expert-profile-save": None}))
    di("\nEsto compara velocidad, no calidad. Antes de cambiarte, hazles las mismas 5 preguntas dificiles a los dos.")
    return 0


def cmd_url(a: argparse.Namespace) -> int:
    v = Vigia()
    v.start()
    try:
        f = medir_url(a.cual.rstrip("/").removesuffix("/v1"), a.ctx_largo if a.largo else 0)
    except (OSError, ValueError) as e:
        fin(f"No contesto {a.cual}: {e}")
    f["vram_libre_mib"], f["ram_libre_gb"] = v.peor()
    guardar({**f, "grupo": "url", "prueba": a.etiqueta or a.cual, "ok": True})
    di(json.dumps(f, indent=2, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- revisar el PC
PS = r"""
$ErrorActionPreference='SilentlyContinue'
$n=@{}; Get-Process | ForEach-Object { $n["$($_.Id)"]=$_.ProcessName }
$g=Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory | ForEach-Object {
  if ($_.Name -match 'pid_(\d+)_') { [pscustomobject]@{p=$n[$Matches[1]]; m=[math]::Round($_.DedicatedUsage/1MB)} } }
$d=Get-PnpDevice -PresentOnly | Where-Object { $_.Class -eq 'SCSIAdapter' -and $_.InstanceId -like 'PCI*' } | ForEach-Object {
  $q=@{}; Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName DEVPKEY_PciDevice_CurrentLinkSpeed,DEVPKEY_PciDevice_CurrentLinkWidth,DEVPKEY_PciDevice_MaxLinkSpeed,DEVPKEY_PciDevice_MaxLinkWidth | ForEach-Object { $q[$_.KeyName]=$_.Data }
  [pscustomobject]@{n=$_.FriendlyName; v=$q['DEVPKEY_PciDevice_CurrentLinkSpeed']; a=$q['DEVPKEY_PciDevice_CurrentLinkWidth']; vm=$q['DEVPKEY_PciDevice_MaxLinkSpeed']; am=$q['DEVPKEY_PciDevice_MaxLinkWidth']} }
$r=Get-CimInstance Win32_PhysicalMemory | ForEach-Object { [pscustomobject]@{l=$_.DeviceLocator; b=$_.BankLabel; gb=$_.Capacity/1GB; mhz=$_.ConfiguredClockSpeed} }
$pf=Get-CimInstance Win32_PageFileUsage | ForEach-Object { [pscustomobject]@{f=$_.Name; mb=$_.AllocatedBaseSize} }
@{gpu=@($g|Where-Object {$_.m -ge 20}|Sort-Object m -Descending|Select-Object -First 12); disco=@($d); ram=@($r); pagina=@($pf); plan=(powercfg /getactivescheme)} | ConvertTo-Json -Depth 4 -Compress
"""


def velocidad_disco(f: Path) -> float:
    """GB/s leyendo seguido partes salteadas del modelo. Sale de mas si Windows ya lo tenia en memoria."""
    tam, n, t0 = f.stat().st_size, 0, time.perf_counter()
    with open(f, "rb", buffering=0) as h:
        for i in range(6):
            h.seek(int(tam * (0.07 + 0.15 * i)))
            for _ in range(32):
                n += len(h.read(8 << 20))
    return n / 2**30 / (time.perf_counter() - t0)


def cmd_revisar(a: argparse.Namespace) -> int:
    libre, total = ram_gb()
    di(f"RAM: {total:.1f} GB, libres ahora {libre:.1f} GB")
    q = correr(["nvidia-smi", "--query-gpu=name,driver_version,memory.used,memory.total,pcie.link.gen.max,pcie.link.width.current,"
                "clocks.max.memory,power.limit", "--format=csv,noheader"]).strip()
    di(f"Tarjeta: {q or 'no pude leer nvidia-smi'}")
    d = {}
    if WIN:
        try:
            d = json.loads(correr(["powershell", "-NoProfile", "-EncodedCommand", base64.b64encode(PS.encode("utf-16-le")).decode()], 90) or "{}")
        except ValueError:
            di("(no pude leer los detalles de Windows)")
    for m in d.get("ram") or []:
        di(f"  modulo {m.get('l')} / {m.get('b')}: {m.get('gb')} GB a {m.get('mhz')} MHz")
    if d.get("gpu"):
        di("\nQuien ocupa la VRAM ahora (100 MiB libres = unos 59 expertos mas en la tarjeta):")
        for x in d["gpu"]:
            di(f"  {x.get('m'):>6} MiB  {x.get('p') or 'un proceso del sistema'}")
    for x in d.get("disco") or []:
        di(f"\nDisco NVMe {x.get('n')}: " + (f"enlace PCIe {x['v']}.0 x{x.get('a')} (el disco aguanta {x.get('vm')}.0 x{x.get('am')})"
                                          if x.get("v") else "Windows no dice a que velocidad va su enlace"))
        if x.get("v") and x.get("vm") and x["v"] < x["vm"] and x["v"] < 3:
            di("  Esta en una ranura lenta. Si la ranura M.2 de la placa quedo libre, ahi el enlace sube a 3.0 x4.")
    if d.get("plan"):
        di(f"\nEnergia: {str(d['plan']).strip()}")
    for x in d.get("pagina") or []:
        di(f"Archivo de paginacion: {x.get('f')} de {x.get('mb')} MB")
    f = Path(a.config).resolve() if a.config else buscar_config()
    if not f:
        di("\nNo encontre Basalt. Repite con  --config \"RUTA\\basalt_config.json\"")
        return 0
    b = Base(a)
    di(f"\nBasalt: {b.exe}\nArchivo: {b.archivo}")
    for e in entradas(b.cfg):
        di("  " + nombre(e) + ": " + ", ".join(f"{k}={v}" for k, v in {**(b.cfg.get("engine") or {}), **e}.items() if k not in ("model", "alias")))
    modelo = Path(b.e["model"])
    di(f"Disco del modelo: {velocidad_disco(modelo):.1f} GB/s leyendo seguido, {shutil.disk_usage(modelo.parent).free / 2**30:.0f} GB libres")
    banco = ejecutable(b.exe.parent.parent, "basalt-bench")
    if banco and vram()[0] < 2500:
        di("\nLa medida propia de Basalt (RAM y bus de la tarjeta):\n" + correr([str(banco), "--hardware"], 180).strip())
        di("Para comparar: un PC casi igual (5600G, RTX 5060 en PCIe 3.0 x8, 31 GB, Windows) marco 48,8 GB/s de RAM.")
    logs = sorted((Path.home() / ".cache" / "basalt").glob("*/engine.log"), key=lambda x: x.stat().st_mtime, reverse=True)
    for log in logs[:1]:
        t = log.read_text(encoding="utf-8", errors="replace")
        di(f"\nLo ultimo que dijo Basalt ({log}):")
        for patron in (r"page-locked complement bounded[^\n]*", r"[\d.,]+ experts on SSD[^\n]*", r"expert cache auto:[^\n]*", r"[^\n]*4 KiB pages[^\n]*"):
            x = re.findall(patron, t)
            if x:
                di("  " + x[-1].strip()[:260])
        if not re.search(r"experts on SSD", t):
            di("  Ningun aviso de expertos en el disco: el grupo \"ram\" no hace falta.")
    return 0


def cmd_ver(_: argparse.Namespace) -> int:
    f = AQUI / "medidas.csv"
    if not f.exists():
        fin("Todavia no hay nada medido.")
    di(f"{'fecha':<17}{'prueba':<38}{'escribe':>8}{'lee':>7}{'larga':>7}{'VRAM':>6}{'disco':>7}")
    with open(f, encoding="utf-8", newline="") as h:
        for x in csv.DictReader(h):
            di(f"{x['fecha']:<17}{x['prueba'][:36]:<38}{x['escribe']:>8}{x['lee']:>7}{x['escribe_largo'] or '-':>7}{x['vram_libre_mib']:>6}{x['en_disco'] or 0:>7}"
               + (f"  {x['motivo'][:60]}" if x["motivo"] else ""))
    return 0


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("accion", choices=["revisar", "probar", "version", "modelo", "url", "ver"])
    p.add_argument("cual", nargs="?", default="")
    p.add_argument("--config", default="", help="tu basalt_config.json, si no lo encuentra solo")
    p.add_argument("--basalt", default="", help="la carpeta de Basalt, si no esta junto a tu archivo")
    p.add_argument("--alias", default="", help="cual de tus modelos (si no, el primero)")
    p.add_argument("--solo", default="", help="grupos separados por coma: ram,vram,borrador,bus,lectura,largo")
    p.add_argument("--ctx-largo", type=int, default=100000, help="tokens de la charla larga")
    p.add_argument("--largo", action="store_true", help="con url: medir tambien la charla larga")
    p.add_argument("--etiqueta", default="", help="con url: un nombre para la medida")
    a = p.parse_args()
    if a.accion in ("version", "modelo", "url") and not a.cual:
        fin(f"Falta decir cual:  python laboratorio_basalt.py {a.accion} ...")
    return {"revisar": cmd_revisar, "probar": cmd_probar, "version": cmd_version, "modelo": cmd_modelo, "url": cmd_url, "ver": cmd_ver}[a.accion](a)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        di("\nCortado. Lo ya medido quedo en resultados/medidas.csv y tu configuracion no cambio.")
        sys.exit(130)
