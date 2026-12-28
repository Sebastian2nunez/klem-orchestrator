"""Parte de orquestador.py: los modelos en la RAM (la cache de archivos del sistema).

Cargar un modelo cuyo archivo ya esta en la cache es mucho mas rapido que leerlo del disco (medido 26-10:
Tiel 29 s desde el disco -> 5 s desde la RAM; Bonsai 27B 7,5 -> 3,1 s). El sistema ya guarda lo ultimo que se leyo, pero
32 GB no alcanzan para todos los modelos y al cargar uno se pierde otro. Aqui:
- en_ram(): cuanto de un archivo esta en la cache (mincore; en Windows se estima, ver plataforma.estimar_en_ram).
- Se anota cada pedido por modelo (uso_modelos.json) para saber cuales usas mas.
- En reposo, mantener_ram() lee a la RAM los mas usados que quepan, con prioridad de disco "idle".
- Si un pedido espera turno para otro modelo, ese se empieza a calentar al tiro (parte 01, Turno.tomar).
Nunca se desplaza al modelo cargado si tiene expertos en RAM (Tiel, Qwen3.6...): lo volveria lento. "ramInteligente":
false en orquestador.json lo apaga; "ramReservaGB" (por defecto 5) es lo que se deja libre para el resto del sistema.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de nombres."""
import ctypes
import math
import mmap as _mmap
import threading

if not WINDOWS:
    _libc = ctypes.CDLL("libc.so.6", use_errno=True)
    _libc.mmap.restype = ctypes.c_void_p
    _libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
    _libc.munmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    _libc.mincore.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p]
    _libc.syscall.argtypes = [ctypes.c_long, ctypes.c_int, ctypes.c_int, ctypes.c_int]
USO_MODELOS = LOGDIR / "uso_modelos.json"
VIDA_USO = 6 * 3600              # un pedido de hace 6 h pesa 1/e de uno de ahora
ram_estado: dict = {"calentando": None, "cancelar": False, "uso": None, "ultimo_pedido": 0.0}


def en_ram(ruta) -> tuple[int, int]:
    """(bytes en la cache, tamano) de un archivo. No lo lee: solo pregunta al kernel que paginas tiene."""
    if WINDOWS:
        return plataforma.estimar_en_ram(ruta)
    tam = os.path.getsize(ruta)
    if tam == 0:
        return 0, 0
    fd = os.open(ruta, os.O_RDONLY)
    try:
        dire = _libc.mmap(None, tam, _mmap.PROT_READ, _mmap.MAP_SHARED, fd, 0)
        if dire in (None, ctypes.c_void_p(-1).value):
            return 0, tam
        try:
            vec = ctypes.create_string_buffer((tam + _mmap.PAGESIZE - 1) // _mmap.PAGESIZE)
            if _libc.mincore(ctypes.c_void_p(dire), tam, vec) != 0:
                return 0, tam
            return sum(b & 1 for b in vec.raw) * _mmap.PAGESIZE, tam
        finally:
            _libc.munmap(ctypes.c_void_p(dire), tam)
    finally:
        os.close(fd)


def archivos_de(m: dict) -> list[Path]:
    """Lo que llama-server lee al cargar el modelo m: el GGUF (todas sus partes), la vision y el MTP si se usan."""
    if strata.externo(m):
        return strata.archivos(m)
    f = Path(ruta_os(m["archivo"]))
    lista = sorted(f.parent.glob(re.sub(r"-00001-of-(\d+)", r"-*-of-\1", f.name))) if "-00001-of-" in f.name else [f]
    aj = leer_config()["ajustes"].get(m["id"]) or {}
    for clave, usar in (("mmproj", aj.get("vision")), ("mtp", aj.get("mtp", True))):
        if usar and m.get(clave):
            lista.append(Path(ruta_os(m[clave])))
    return [x for x in lista if x.exists()]


def ram_de(m: dict) -> tuple[int, int]:
    dentro = total = 0
    for f in archivos_de(m):
        a, b = en_ram(f)
        dentro, total = dentro + a, total + b
    return dentro, total


def expertos_en_ram(m: dict | None) -> bool:
    """Mientras corre, este modelo lee sus expertos de la cache: si se la quitan, cada token vuelve al disco."""
    return bool(m and (strata.externo(m) or (m.get("cpuMoe") or m.get("otCpu")) and not m.get("sinMmap")))


def midiendo() -> bool:
    """Un guion de motor/ esta midiendo (comun.Servidor deja la marca): leer del disco ahora le cambiaria el resultado."""
    try:
        return time.time() - (KLEM / "laboratorio" / ".midiendo").stat().st_mtime < 900
    except OSError:
        return False


# ---------------------------------------------------------------- uso de cada modelo
def _uso() -> dict:
    if ram_estado["uso"] is None:
        ram_estado["uso"] = leer_json(USO_MODELOS, None) if USO_MODELOS.exists() else _uso_de_los_chats()
    return ram_estado["uso"]


def _uso_de_los_chats() -> dict:
    """La primera vez: el uso sale de las respuestas guardadas en el chat propio (cada una dice que modelo la escribio)."""
    por_nombre = {m["nombre"]: m["id"] for m in leer_modelos()}
    uso: dict = {}
    try:
        with contextlib.closing(sqlite3.connect(CHAT_DB)) as db:
            filas = db.execute("SELECT json_extract(extra, '$.modelo'), creado FROM mensajes WHERE rol = 'assistant' "
                               "ORDER BY id DESC LIMIT 400").fetchall()
        for nombre, creado in reversed(filas):
            if nombre in por_nombre and creado:
                uso.setdefault(por_nombre[nombre], []).append(round(creado))
    except Exception:
        pass
    return {k: v[-40:] for k, v in uso.items()}


def registrar_pedido(mid: str | None) -> None:
    """Lo llama Turno.tomar (parte 01) en cada pedido: guarda las ultimas 40 horas de uso de cada modelo."""
    if not mid:
        return
    ram_estado["ultimo_pedido"] = time.time()
    modelos = {m["id"] for m in leer_modelos()}
    if mid not in modelos:
        return
    uso = _uso()
    uso[mid] = (uso.get(mid) or [])[-39:] + [round(time.time())]
    try:
        escribir_json(USO_MODELOS, uso)
    except Exception:
        pass


def puntaje(mid: str, ahora_: float | None = None) -> float:
    ahora_ = ahora_ or time.time()
    return sum(math.exp(-(ahora_ - t) / VIDA_USO) for t in _uso().get(mid, []))


def presupuesto_ram(reserva_gb: float | None = None) -> int:
    """Bytes de cache que pueden ocupar los modelos sin apretar al resto del sistema."""
    _, disponible = plataforma.memoria()                    # sin lo que no se puede soltar (programas, ComfyUI...)
    reserva = leer_config().get("ramReservaGB", 5) if reserva_gb is None else reserva_gb
    return max(0, disponible - int(float(reserva) * 2**30))


def plan_ram(modelos: list[dict], actual: dict | None, presupuesto: int, tamanos: dict) -> list[dict]:
    """Los modelos que conviene tener en RAM, en orden: el cargado (si lee expertos de la cache), los de los roles de
    "ramPrioridad" (el constructor) y despues los mas usados, mientras quepan en el presupuesto. tamanos: id -> bytes.
    Uno prioritario que no cabe entero va en PARTE (m["_hasta"] = bytes): 28-10, Tiel (25 GB) nunca cabia en los ~20 GB
    del presupuesto, no se precargaba nada y cada vuelta a el eran ~32 s de disco; con 20 GB en RAM solo lee el resto."""
    roles = leer_config().get("roles") or {}
    prioridad = {roles.get(r) for r in leer_config().get("ramPrioridad", ["constructor"])} - {None}
    orden = sorted((m for m in modelos if puntaje(m["id"]) > 0.05 or m["id"] in prioridad),
                   key=lambda m: (m["id"] not in prioridad, -puntaje(m["id"])))
    if actual:
        orden = [actual] + [m for m in orden if m["id"] != actual["id"]]
    plan, usado = [], 0
    for m in orden:
        t = tamanos.get(m["id"], 0)
        if usado + t > presupuesto:
            if m["id"] in prioridad and presupuesto - usado >= 2 * 2**30:
                plan.append(dict(m, _hasta=presupuesto - usado))
                usado = presupuesto
            continue                       # no cabe: se prueba con el siguiente (uno mas chico puede caber)
        plan.append(m)
        usado += t
    return plan


# ---------------------------------------------------------------- calentar
def _prioridad_idle(archivo) -> None:
    """Se lee el disco solo cuando nadie mas lo usa: no frena al modelo que esta corriendo. Linux: este hilo (ioprio
    clase idle). Windows: ese archivo."""
    try:
        if WINDOWS:
            plataforma.lectura_sin_apuro(archivo)
            return
        _libc.syscall(251, 1, threading.get_native_id(), 3 << 13)     # ioprio_set(IOPRIO_WHO_PROCESS, tid, IDLE)
    except Exception:
        pass


def _leer_archivos(archivos: list[Path], hasta: int | None = None) -> int:
    """Lee los archivos (o sus primeros `hasta` bytes en total) para que queden en la cache del kernel."""
    buf = bytearray(16 * 2**20)
    vista, leidos = memoryview(buf), 0
    for f in archivos:
        with open(f, "rb", buffering=0) as fh:
            _prioridad_idle(fh)
            while not ram_estado["cancelar"] and not midiendo() and (hasta is None or leidos < hasta):
                n = fh.readinto(vista)
                if not n:
                    break
                leidos += n
    return leidos


async def calentar(m: dict, motivo: str = "") -> bool:
    """Lee el modelo m a la RAM en segundo plano. Uno a la vez: si ya se esta calentando otro, este espera su turno
    y el otro se corta (lo nuevo siempre es lo mas urgente)."""
    if not leer_config().get("ramInteligente", True) or strata.es_basalt(m):
        return False                                      # Basalt copia los expertos a su propia memoria: leerlos antes solo le quita RAM
    if ram_estado["calentando"] == m["id"]:
        return True
    if ram_estado["calentando"]:
        ram_estado["cancelar"] = True
        for _ in range(50):
            if not ram_estado["calentando"]:
                break
            await asyncio.sleep(0.1)
    try:
        antes, total = await asyncio.to_thread(ram_de, m)
        if min(total, m.get("_hasta") or total) - antes < 256 * 2**20:
            return True                                   # ya esta (casi) entero en la RAM (o lo que le toca)
        ram_estado.update(calentando=m["id"], cancelar=False)
        t0 = time.time()
        await asyncio.to_thread(_leer_archivos, archivos_de(m), m.get("_hasta"))
        despues, _ = await asyncio.to_thread(ram_de, m)
        if not ram_estado["cancelar"] and despues - antes > 512 * 2**20:
            gestor.evento(f"RAM: deje {m['nombre']} en memoria ({(despues - antes) / 2**30:.1f} GB del disco en "
                          f"{time.time() - t0:.0f} s{', ' + motivo if motivo else ''}): cargara mas rapido")
        return not ram_estado["cancelar"]
    except Exception as e:
        gestor.evento(f"RAM: no pude calentar {m['nombre']}: {e}")
        return False
    finally:
        if ram_estado["calentando"] == m["id"]:
            ram_estado.update(calentando=None, cancelar=False)


def calentar_para_cola(mid: str | None) -> None:
    """Un pedido quedo esperando turno para el modelo mid: se lee a la RAM mientras tanto, si cabe sin desplazar
    al modelo que esta corriendo."""
    if not mid or not leer_config().get("ramInteligente", True) or (gestor.modelo and gestor.modelo["id"] == mid):
        return
    m = next((x for x in leer_modelos() if x["id"] == mid), None)
    if not m:
        return
    async def tarea():
        # se va a cargar igual: leerlo antes no desplaza nada que no se fuera a desplazar. Solo se cuida al que esta
        # corriendo si lee sus expertos de la cache (si se los quitan, cada token va al disco)
        if expertos_en_ram(gestor.modelo):
            _, total = await asyncio.to_thread(ram_de, m)
            _, reservado = await asyncio.to_thread(ram_de, gestor.modelo)
            if total + reservado > await asyncio.to_thread(presupuesto_ram, 1.5):
                return
        await calentar(m, "lo pidieron y espera turno")
    asyncio.create_task(tarea())


def calentar_despues(m: dict | None, motivo: str, espera: float = 20) -> None:
    """Para tarjeta_libre (parte 10): mientras se genera una imagen/voz/video, el disco queda libre. A los `espera`
    segundos (cuando el otro programa ya leyo sus modelos) se vuelve a leer el modelo de texto que se recargara al final."""
    if not m or not leer_config().get("ramInteligente", True):
        return
    async def tarea():
        await asyncio.sleep(espera)
        _, total = await asyncio.to_thread(ram_de, m)
        if total <= await asyncio.to_thread(presupuesto_ram, 2):
            await calentar(m, motivo)
    asyncio.create_task(tarea())


def _reposo() -> bool:
    """Nadie esta usando la IA: ni turno tomado, ni cola, ni pedidos en el ultimo medio minuto, ni modo juego."""
    return (not gestor.turno.ocupado and not gestor.turno.cola and gestor.estado in ("listo", "apagado")
            and time.time() - ram_estado["ultimo_pedido"] > 30 and not midiendo()
            and globals().get("modo_estado", {}).get("modo") != "juego")


async def mantener_ram() -> None:
    """Cada minuto, en reposo: calienta el primer modelo del plan que no este entero en RAM."""
    await asyncio.sleep(90)
    while True:
        try:
            if leer_config().get("ramInteligente", True) and _reposo() and not ram_estado["calentando"]:
                modelos = leer_modelos()
                estado = {m["id"]: await asyncio.to_thread(ram_de, m) for m in modelos}
                plan = plan_ram(modelos, gestor.modelo if expertos_en_ram(gestor.modelo) else None,
                                await asyncio.to_thread(presupuesto_ram), {k: v[1] for k, v in estado.items()})
                # al Strata cargado se le guarda su lugar, pero no se le lee el archivo: el maneja su propia memoria
                falta = next((m for m in plan if not strata.es_basalt(m) and not (strata.externo(m) and gestor.modelo and m["id"] == gestor.modelo["id"])
                              and min(estado[m["id"]][1], m.get("_hasta") or estado[m["id"]][1])
                              - estado[m["id"]][0] > 256 * 2**20), None)
                if falta:
                    await calentar(falta, "de los que mas usas")
        except Exception as e:
            gestor.evento(f"RAM: {e}")
        await asyncio.sleep(60)


@app.get("/api/ram")
async def api_ram():
    modelos = leer_modelos()
    estado = {m["id"]: await asyncio.to_thread(ram_de, m) for m in modelos}
    presupuesto = await asyncio.to_thread(presupuesto_ram)
    plan = {m["id"] for m in plan_ram(modelos, gestor.modelo if expertos_en_ram(gestor.modelo) else None, presupuesto,
                                      {k: v[1] for k, v in estado.items()})}
    return {"activo": leer_config().get("ramInteligente", True), "presupuestoGB": round(presupuesto / 2**30, 1),
            "calentando": ram_estado["calentando"],
            "modelos": [{"id": m["id"], "nombre": m["nombre"], "enRamGB": round(estado[m["id"]][0] / 2**30, 1),
                         "tamanoGB": round(estado[m["id"]][1] / 2**30, 1), "puntaje": round(puntaje(m["id"]), 2),
                         "planeado": m["id"] in plan} for m in modelos]}


# ---------------------------------------------------------------- convivir con ComfyUI
# VRAM que necesita ComfyUI por familia de workflow (pico medido 26-10 en la RTX 5060, con margen). SDXL (WAI
# Illustrious 896x1152, 28 pasos): +3,8 a 4,1 GB, y con Bonsai 2 9B cargado sale igual de rapido (2,3 it/s, 14 s).
# Lo que no esta aqui (Qwen Image...) no se probo: el modelo de texto se descarga como siempre.
VRAM_IMAGEN = {"sdxl": 4000}
VRAM_COMFY_ABRIR = 400           # lo que ocupa ComfyUI vacio (CUDA) si todavia no esta abierto


@app.get("/api/imagen/convive")
async def api_imagen_convive(familia: str = ""):
    """La pregunta comfy_nucleo antes de una imagen: si el modelo de texto cargado puede quedarse en la tarjeta."""
    necesita = (leer_config().get("vramImagen") or VRAM_IMAGEN).get((familia or "").lower())
    v = _vram_nvml() or leer_vram()
    if not necesita or not v or not gestor.modelo or gestor.estado != "listo" or not leer_config().get("convivirImagen", True):
        return {"convive": False}
    libre = v["total"] - v["usado"] - (0 if puerto_abierto(PUERTO_COMFY) else VRAM_COMFY_ABRIR)
    convive = libre >= necesita
    if convive:
        gestor.evento(f"Imagen {familia}: {gestor.modelo['nombre']} se queda cargado ({libre} MiB libres, hacen falta {necesita})")
    return {"convive": convive, "libreMiB": libre, "necesitaMiB": necesita, "modelo": gestor.modelo["id"]}


_al_iniciar_sin_ram = al_iniciar


async def al_iniciar():                            # noqa: F811  (agrega el cuidador de la RAM al arranque)
    await _al_iniciar_sin_ram()
    asyncio.create_task(mantener_ram())
