"""Parte de orquestador.py: Rutas, puertos, configuracion (orquestador.json/modelos.json), utilidades del sistema, linea de comando de llama-server y turnos.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

# ---------------------------------------------------------------- rutas y puertos
AQUI = Path(__file__).resolve().parent
KLEM = AQUI.parent
MODFILE = KLEM / "modelos.json"
CONFIG = AQUI / "orquestador.json"
LOGDIR = AQUI / "registros"
HOME = Path.home()

PUERTO = int(os.environ.get("ORQ_PUERTO", "8080"))
PUERTO_MODELO = int(os.environ.get("ORQ_PUERTO_MODELO", "8081"))
# Lo que cambia entre Linux y Windows (rutas, procesos, puertos, memoria) esta en plataforma.py
import plataforma
from plataforma import (DISCOS, FLAGS_HIJO, IA_BASE, WINDOWS, matar_arbol, matar_por_puerto,       # noqa: F401
                        popen_hijo, popen_libre, puerto_abierto, python_de, ruta_os)
if WINDOWS:
    import escritorio_win
IA_LINUX = IA_BASE                       # nombre viejo: donde viven los programas compilados y los venvs


def seccion_propia(cfg: dict) -> dict:
    """La seccion "linux" o "windows" de orquestador.json: lo que solo vale en este sistema."""
    s = cfg.get(plataforma.SECCION)
    return s if isinstance(s, dict) else {}


def carpeta_ia(clave: str, sub: str, cfg: dict | None = None) -> Path:
    """Carpeta de datos (modelos, kv-cache, medios, voz, FreeVideo...). Manda lo que diga orquestador.json[clave]
    (o su seccion "linux" / "windows"). Si no esta: <disco D>/IA/<sub> si ese disco esta montado (KLEM_DISCOS, en Linux
    por defecto /mnt/d) y si no ~/ia/<sub> (o KLEM_IA)."""
    cfg = cfg if cfg is not None else leer_json(CONFIG, {})
    valor = seccion_propia(cfg).get(clave) or cfg.get(clave)
    if valor:
        return Path(ruta_os(str(valor)))
    if "D" in DISCOS and Path(DISCOS["D"]).is_dir():
        return Path(DISCOS["D"]) / "IA" / sub
    return IA_LINUX / sub


def python_servicio(nombre: str, base: Path) -> Path:
    """Python del venv de un servicio (voz, habla, LoRAlab, SeedVR2): ~/ia/venvs/<nombre> (ext4: en el disco NTFS los
    venvs van lentos), o <base>/venv si solo existe ese. Los datos (modelos, voces) siguen en <base>."""
    propio, junto = python_de(IA_BASE / "venvs" / nombre), python_de(base / "venv")
    return propio if propio.exists() or not junto.exists() else junto


def rutas_os(obj):
    """Aplica ruta_os a todo un dict/lista (configs con rutas de Windows)."""
    if isinstance(obj, dict):
        return {k: rutas_os(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [rutas_os(v) for v in obj]
    return ruta_os(obj)


LLAMA_EXE = os.environ.get("ORQ_LLAMA_EXE") or plataforma.binario_llama(IA_BASE / "llama-prism")
LLAMA_RAPIDO = os.environ.get("ORQ_LLAMA_RAPIDO") or plataforma.binario_llama(IA_BASE / "llama-kernel", HOME / "llama-kernel")
# llama.cpp oficial (ggml-org): trae lo nuevo antes que el fork de PrismML (ej. --moe-cache-mib, 07-10-2026), pero no
# sabe leer los ternarios PTQ1_0 de Bonsai. Se elige por modelo con "binario": "mainline" en modelos.json.
LLAMA_MAINLINE = os.environ.get("ORQ_LLAMA_MAINLINE") or plataforma.binario_llama(IA_BASE / "llama.cpp")
import strata  # noqa: E402  (rutas y configuracion de Strata)
OPENWEBUI_EXE = os.environ.get("ORQ_OPENWEBUI_EXE", str(plataforma.programa_de(
    IA_BASE / "venvs" / "openwebui" if WINDOWS else IA_BASE / "venv-openwebui", "open-webui")))
COMFY_LINUX = Path(os.environ.get("ORQ_COMFY_DIR", str(IA_BASE / "ComfyUI")))
PUERTO_WEBUI = 3000
PUERTO_COMFY = int(os.environ.get("ORQ_PUERTO_COMFY", "8188"))      # la app de escritorio de ComfyUI usa el 8000
PUERTO_LORALAB = 4990
PUERTO_FREEVIDEO = 8189
PUERTO_HABLA = 8192                # habla (Whisper + Kokoro en la CPU, para conversar)
PUERTO_VOZ = 8191                  # voz (Qwen3-TTS)
MENSAJE_TOPE = "Ya he pensado suficiente. Escribo ahora la respuesta final."
# llama-server pide esta clave (nueva en cada arranque): asi ninguna pagina web puede usar el modelo directo en el 8081
import hashlib
import secrets as _secrets
LLAMA_CLAVE = os.environ.get("ORQ_LLAMA_CLAVE") or _secrets.token_hex(16)
AUTH_MODELO = {"Authorization": f"Bearer {LLAMA_CLAVE}"}

ROLES_INICIALES = {
    "arquitecto": "bonsai2-27b-abliterated",
    "constructor": "qwen3.6-35b-a3b",
    "revisor": "strata-coder-64k",
    "chat": "bonsai2-27b-abliterated",
    "investigador": "swift-bonsai-2",
}
DESCRIPCION_ROLES = {
    "arquitecto": "Planifica (Cline modo Plan, /planificar)",
    "constructor": "Programa (Cline modo Act)",
    "revisor": "Revisa por bloques (/revisar-diff)",
    "chat": "Conversar (app, terminal u Open WebUI)",
    "investigador": "Investiga en internet (nunca un modelo sin filtros: inventan y citan mal)",
    "rapido": "Respuestas al instante y prompts de imagen (modelo chico sin pensar)",
}
DESCRIPCION_AUTO = ("Elige solo: codigo -> constructor, planes -> arquitecto, revisiones -> revisor, internet -> investigador, "
                    "imagenes y charla -> chat")
QUE_SABE = {   # lo que se le cuenta al modelo que consulta sobre cada rol
    "arquitecto": "planifica: arquitectura, division en pasos, decisiones de diseno, entender documentacion",
    "constructor": "programa: escribir y corregir codigo, comandos, detalles de librerias",
    "revisor": "revisa: busca errores, casos borde y problemas en codigo o planes; segunda opinion critica",
    "chat": "conversacion general, explicar, redactar, y ver imagenes si tiene vision",
    "investigador": "investiga en internet: busca, contrasta fuentes y cita",
    "rapido": "responde al instante cosas simples y escribe buenos prompts de imagen",
}

LOGDIR.mkdir(exist_ok=True)


def ahora() -> str:
    return time.strftime("%H:%M:%S")


# ---------------------------------------------------------------- configuracion
def leer_json(ruta: Path, defecto):
    try:
        return json.loads(ruta.read_text(encoding="utf-8-sig"))
    except Exception:
        return defecto


def escribir_json(ruta: Path, datos) -> None:
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    plataforma.reemplazar(tmp, ruta)


def _norm(x: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(x).lower())


def leer_modelos() -> list[dict]:
    """Modelos de modelos.json cuyo archivo existe (o Strata y Basalt con su config)."""
    lista = rutas_os([plataforma.con_afinado(m) for m in leer_json(MODFILE, {}).get("modelos", [])])
    salida = []
    for m in lista:
        if strata.externo(m):
            if m.get("config") and Path(m["config"]).exists():
                salida.append(m)
        elif m.get("archivo") and Path(m["archivo"]).exists():
            salida.append(m)
    return salida


def ajustes_por_defecto(m: dict) -> dict:
    """Contexto y cache iniciales a partir de lo que guardo el optimizador."""
    if m.get("ctxMaxQ4"):            # tiene maximos separados: se parte con 8 bits
        kv, ctx = "q8_0", m.get("ctxMax") or 32768
    else:                            # solo un maximo (medido con 4 bits)
        kv, ctx = "q4_0", m.get("ctxMax") or 32768
    return {"ctx": int(ctx), "kv": kv, "vision": False, "mtp": True, "topePensar": 3000, "esfuerzo": "auto",
            "ngram": bool(m.get("specNgram"))}


def ngram_activo(m: dict, aj: dict) -> bool:
    """Lo que eligio el usuario con el boton manda; si no toco el boton, lo que decidio el laboratorio."""
    if aj.get("ngramManual"):
        return bool(aj.get("ngram"))
    return bool(m.get("specNgram"))


import copy as _copy
_cfg_cache: dict = {"clave": None, "t": 0.0, "cfg": None}


def _firma_archivo(p: Path) -> tuple:
    try:
        s = p.stat()
        return str(p), s.st_mtime_ns, s.st_size
    except OSError:
        return str(p), None, None


def leer_config() -> dict:
    """Configuracion con valores por defecto. Se llama decenas de veces por pedido: se guarda y se relee solo si cambian
    orquestador.json o modelos.json (o cada 5 s, por si aparece o desaparece el archivo de un modelo). Devuelve una
    copia: quien la modifique no cambia la de los demas."""
    clave = (_firma_archivo(CONFIG), _firma_archivo(MODFILE))
    if _cfg_cache["cfg"] is None or _cfg_cache["clave"] != clave or time.time() - _cfg_cache["t"] > 5:
        _cfg_cache.update(clave=clave, t=time.time(), cfg=_leer_config())
    return _copy.deepcopy(_cfg_cache["cfg"])


def _leer_config() -> dict:
    cfg = leer_json(CONFIG, {})
    if seccion_propia(cfg):
        # con los dos sistemas en el mismo PC: "linux": {...} o "windows": {...} pisa los valores comunes
        cfg = dict(cfg, **seccion_propia(cfg))
    cfg.setdefault("roles", dict(ROLES_INICIALES))
    for rol, mid in ROLES_INICIALES.items():       # roles nuevos (investigador) en configs que ya existian
        if rol in ("investigador",):
            cfg["roles"].setdefault(rol, mid)
    cfg.setdefault("ajustes", {})
    cfg.setdefault("autoarranque", {"openwebui": True, "comfyui": False})
    cfg.setdefault("descargarTrasMinutos", 0)
    cfg.setdefault("abrirPanel", True)
    cfg.setdefault("accesoRed", False)     # true = se entra desde el celular en la misma wifi, siempre con clave (klem red on)
    cfg.setdefault("consultas", {})
    cfg["consultas"].setdefault("activo", True)
    cfg["consultas"].setdefault("maxPorPedido", 3)
    cfg["consultas"].setdefault("pasosDelegado", 25)
    cfg["consultas"].setdefault("pasosTarea", 35)
    for m in leer_modelos():
        base = ajustes_por_defecto(m)
        base.update(cfg["ajustes"].get(m["id"], {}))
        cfg["ajustes"][m["id"]] = base
    return cfg


def config_encierro() -> dict:
    """Encierro de los comandos que corren sin aprobacion (orquestador/encierro.py). "encierro": {"activo": false} lo
    apaga; "escribir" agrega carpetas, "puertosBloqueados" agrega puertos (siempre el del orquestador y el del modelo).
    Windows no tiene con que encerrarlos: todos los comandos preguntan antes, salvo que el usuario ponga a mano
    "encierro": {"sinEncierro": true} (ver herramientas_codigo.exige_permiso)."""
    e = leer_config().get("encierro") or {}
    # el orquestador, el modelo y los servicios: ni conectarse (aprobarse solo, ComfyUI no tiene clave) ni ocuparlos
    servicios = (PUERTO_WEBUI, PUERTO_COMFY, PUERTO_LORALAB, PUERTO_FREEVIDEO, PUERTO_HABLA, PUERTO_VOZ)
    puertos = sorted({PUERTO, PUERTO_MODELO, *servicios, *[int(p) for p in e.get("puertosBloqueados") or []]})
    return {"activo": e.get("activo", True), "escribir": list(e.get("escribir") or []), "puertos": puertos,
            "taparSesion": e.get("taparSesion", True), "sinEncierro": bool(e.get("sinEncierro")), "ocultar": e.get("ocultar")}


# ---------------------------------------------------------------- sistema
_vram = {"t": 0.0, "dato": None, "nvml": None}


def _vram_nvml() -> dict | None:
    """Lee la tarjeta con NVML (paquete nvidia-ml-py) sin abrir un proceso. None si no esta disponible."""
    if _vram["nvml"] is False:
        return None
    try:
        if _vram["nvml"] is None:
            import pynvml
            pynvml.nvmlInit()
            _vram["nvml"] = pynvml.nvmlDeviceGetHandleByIndex(0)
        import pynvml
        h = _vram["nvml"]
        mem = pynvml.nvmlDeviceGetMemoryInfo(h)
        return {"usado": int(mem.used // 2**20), "total": int(mem.total // 2**20),
                "uso": int(pynvml.nvmlDeviceGetUtilizationRates(h).gpu),
                "temp": int(pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU))}
    except Exception:
        _vram["nvml"] = False
        return None


def leer_vram() -> dict | None:
    """VRAM, uso y temperatura. La app y el panel preguntan cada 1,5-2 s: antes eso lanzaba un nvidia-smi cada vez,
    que compite por la CPU con los expertos del modelo en RAM. Ahora NVML (si esta) y el dato se reusa 2 s."""
    if time.time() - _vram["t"] < 2:
        return _vram["dato"]
    dato = _vram_nvml()
    if dato is None:
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu,temperature.gpu",
                                  "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4).stdout
            usado, total, uso, temp = [x.strip() for x in out.splitlines()[0].split(",")]
            dato = {"usado": int(usado), "total": int(total), "uso": int(uso), "temp": int(temp)}
        except Exception:
            dato = None
    _vram.update(t=time.time(), dato=dato)
    return dato


def leer_ram() -> dict | None:
    try:
        total, libre = plataforma.memoria()
        return {"usado": round((total - libre) / 2**30, 1), "total": round(total / 2**30, 1)}
    except Exception:
        return None


async def abrir_cuando_responda(url: str, puerto: int, limite: int = 180) -> None:
    fin = time.time() + limite
    while time.time() < fin:
        if puerto_abierto(puerto):
            if WINDOWS:
                if plataforma.hay_sesion_grafica():
                    plataforma.abrir(url)
                return
            env = entorno_grafico()                 # parte 19: el servicio arranca antes que la sesion grafica
            if shutil.which("xdg-open") and (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
                popen_libre(["xdg-open", url], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        await asyncio.sleep(2)


# ---------------------------------------------------------------- argumentos de arranque
_ayuda_cache: dict[str, str] = {}


def ayuda_llama(exe: str) -> str:
    if exe not in _ayuda_cache:
        try:
            _ayuda_cache[exe] = subprocess.run([exe, "--help"], capture_output=True, text=True, timeout=30).stdout
        except Exception:
            _ayuda_cache[exe] = ""
    return _ayuda_cache[exe]


def binario_llama(m: dict) -> str:
    """llama-server de un modelo: "binario" de modelos.json (prism, mainline, rapido o una ruta) si existe; si no,
    binarioRapido (llama-kernel) y al final el de PrismML."""
    b = str(m.get("binario") or "")
    exe = {"prism": LLAMA_EXE, "mainline": LLAMA_MAINLINE, "rapido": LLAMA_RAPIDO}.get(b, ruta_os(b))
    if exe and Path(exe).exists():
        return exe
    if m.get("binarioRapido") and Path(LLAMA_RAPIDO).exists():
        return LLAMA_RAPIDO
    return LLAMA_EXE


def comando_llama(m: dict, aj: dict) -> tuple[list[str], str]:
    exe = binario_llama(m)
    args = [exe, "-m", m["archivo"], "-ngl", str(m.get("ngl", 99)), "-c", str(aj["ctx"]), "-fa", "on",
            "--cache-type-k", aj["kv"], "--cache-type-v", aj["kv"], "-np", "1", "--jinja",
            "--host", "127.0.0.1", "--port", str(PUERTO_MODELO), "--alias", m["id"]]
    if "--api-key" in ayuda_llama(exe):
        args += ["--api-key", LLAMA_CLAVE]
    try:                          # para guardar/restaurar la memoria de la conversacion al consultar a otro modelo
        kv_dir().mkdir(parents=True, exist_ok=True)
        args += ["--slot-save-path", str(kv_dir())]
    except Exception:
        pass
    if m.get("piensa"):
        esf = aj.get("esfuerzo", "auto")
        kwargs = {"reasoning_effort": "xhigh" if esf == "auto" else esf}     # auto: lo decide cada pedido (parte 39)
        if aj.get("esfuerzo") == "ninguno":
            kwargs["enable_thinking"] = False     # las plantillas Qwen3.5 (Bonsai) ignoran reasoning_effort
        if aj.get("pensamientoEnHistorial", leer_config().get("pensamientoEnHistorial", True)):
            # el razonamiento de los turnos anteriores vuelve en el historial (plantillas Qwen3.5/3.6: Bonsai, Qwen3.6):
            # asi la memoria guardada coincide con lo que llega y no se relee el chat al volver (26-10: 10813 -> 22 tokens).
            # Por modelo: ajustes[id].pensamientoEnHistorial (apagado en el de chat: piensa 10k+ tokens y llenaria el contexto)
            kwargs["preserve_thinking"] = True
        args += ["--reasoning-format", "deepseek", "--reasoning-budget", str(aj.get("topePensar", 3000)),
                 "--reasoning-budget-message", MENSAJE_TOPE, "--chat-template-kwargs", json.dumps(kwargs)]
    if m.get("hilos"):
        args += ["-t", str(m["hilos"])]
    if m.get("ubatch"):
        args += ["-ub", str(m["ubatch"]), "-b", str(max(2048, int(m["ubatch"])))]
    if m.get("otCpu"):     # reparto fino del optimizador (fase 4): tercios de capa con --override-tensor
        for pat in m["otCpu"]:
            args += ["-ot", f"{pat}=CPU"]
    elif m.get("cpuMoe"):
        if "n-cpu-moe" in ayuda_llama(exe):
            args += ["--n-cpu-moe", str(m["cpuMoe"])]
        else:
            capas = "|".join(str(i) for i in range(int(m["cpuMoe"])))
            args += ["-ot", f"blk\\.({capas})\\.ffn_.*_exps\\.weight=CPU"]
    # Cache de expertos en la tarjeta (llama.cpp oficial): los expertos que mas se usan quedan copiados en la VRAM y la
    # GPU los calcula al generar; solo los que faltan cruzan el PCIe. La medida sale del laboratorio (moeCacheMib).
    mib = int(aj.get("moeCacheMib", m.get("moeCacheMib")) or 0)
    if mib > 0 and (m.get("cpuMoe") or m.get("otCpu")) and not aj.get("moeCacheFalla") \
            and "moe-cache-mib" in ayuda_llama(exe):
        args += ["--moe-cache-mib", str(mib)]
    if aj.get("vision") and m.get("mmproj") and Path(m["mmproj"]).exists():
        args += ["--mmproj", m["mmproj"]]
        if m.get("mmprojEnRam"):
            args.append("--no-mmproj-offload")
    ayuda = ayuda_llama(exe)
    spec = []
    dflash = ruta_os(m.get("dflash") or "")
    if dflash and aj.get("dflash", True) and not aj.get("dflashFalla") and Path(dflash).exists() and "draft-dflash" in ayuda:
        # DFlash: un modelo chico propone un bloque de tokens de una vez y el grande lo verifica (el laboratorio
        # decide si gana y con cuantos: dflashN). Va en vez del MTP: solo hay un borrador a la vez
        args += ["-md", dflash, "-ngld", "99", "--spec-draft-n-max", str(aj.get("dflashN") or m.get("dflashN") or 3)]
        spec.append("draft-dflash")
    elif aj.get("mtp", True) and m.get("mtp") and Path(m["mtp"]).exists() and "draft-mtp" in ayuda:
        args += ["-md", m["mtp"], "-ngld", "99"]
        spec.append("draft-mtp")
    elif (aj.get("mtp", True) and not m.get("mtp") and "mtp" in Path(m["archivo"]).name.lower()
          and "draft-mtp" in ayuda and not aj.get("mtpIntegradoFalla")):
        # Medido con Tiel Q5 (expertos en RAM): sin MTP 30,8 t/s; 1 token 29,4; 3 tokens 24,9 (texto, 16-10).
        # Remedido 17-10 con codigo y el binario actual: sin MTP 32 t/s; 1 token 38,3 t/s (acierta 91%). Se deja en 1.
        # Con todo en la tarjeta (Bonsai mtp-lean) si gana: 52 -> 68 t/s en codigo con 2 tokens.
        # MTP integrado: la capa que predice el token siguiente viene dentro del mismo GGUF (blk.N.nextn)
        spec.append("draft-mtp")
        args += ["--spec-draft-n-max", str(aj.get("mtpN", 2))]
    if ngram_activo(m, aj) and "ngram-mod" in ayuda:   # +20% al editar codigo; boton en la app
        spec.append("ngram-mod")
    if spec:
        args += ["--spec-type", ",".join(spec)]
    if m.get("sinMmap") and "--load-mode" in ayuda:            # laboratorio: Bonsai ~25% mas rapido sin mmap
        args += ["--load-mode", "none"]
    if m.get("checkpoints") and "checkpoint-min-step" in ayuda:   # modelos hibridos: relee menos en cada mensaje
        args += ["--checkpoint-min-step", str(m["checkpoints"]), "--ctx-checkpoints", "48"]
    if "--no-warmup" in ayuda and not leer_config().get("warmupModelo", False):
        args.append("--no-warmup")           # medido 26-10 con Tiel: listo 5,2 -> 3,9 s y el primer pedido no es mas lento
    if "cache-reuse" in ayuda_llama(exe) and "--cache-reuse" not in (m.get("extra") or []):
        args += ["--cache-reuse", "256"]     # reutiliza la cache aunque el inicio de la conversacion cambie un poco
    args += [str(x) for x in (m.get("extra") or [])]
    return args, str(Path(exe).parent)


def comando_strata(m: dict, aj: dict) -> tuple[list[str], str]:
    """El servidor de Strata o de Basalt con la configuracion que ya tenias, mas lo que decide Klem (ver strata.py)."""
    falta = strata.problema(m)
    if falta:
        raise RuntimeError(f"{m['nombre']}: {falta}")
    run = AQUI / "datos" / m["motor"] / "en-uso.json"
    run.parent.mkdir(parents=True, exist_ok=True)
    try:
        kv_dir().mkdir(parents=True, exist_ok=True)
        slots = kv_dir() if m.get("servidor") else None           # guardar la conversacion: solo los Strata nuevos (0.2+)
    except OSError:
        slots = None
    escribir_json(run, strata.preparar(m, aj["ctx"], aj["kv"], int(aj.get("topePensar", 3000)), run, bool(aj.get("mtp", True)),
                                     strata.sin_vision(m, aj), slots))
    return strata.comando(m, run, PUERTO_MODELO, LLAMA_CLAVE)


# ---------------------------------------------------------------- turnos
class Turno:
    """Un pedido a la vez. Al liberar, si hay pedidos esperando por el modelo que YA esta cargado,
    pasan primero (asi se evitan cambios de modelo innecesarios), pero como maximo 3 seguidos
    para que nadie quede esperando para siempre."""
    MAX_SALTOS = 3

    def __init__(self) -> None:
        self.ocupado = False
        self.cola: list[list] = []
        self.saltos = 0
        self.modelo_actual = lambda: None
        # quien lo tiene: la tarea que tiene que soltarlo y para que (el vigilante suelta el de una tarea que ya termino)
        self.tarea: asyncio.Task | None = None
        self.motivo = ""
        self.desde = 0.0

    def dueno(self, tarea: asyncio.Task | None = None) -> None:
        """Pasa el turno a otra tarea que lo va a soltar (ej. del que cargo el modelo al que responde)."""
        self.tarea = tarea or asyncio.current_task()

    def _tomado(self, mid) -> None:
        self.ocupado, self.motivo, self.desde = True, str(mid or ""), time.time()
        self.dueno()

    def locked(self) -> bool:
        return self.ocupado

    async def tomar(self, mid: str | None = None) -> None:
        if globals().get("registrar_pedido"):
            registrar_pedido(mid)                 # parte 18: cuanto se usa cada modelo (que dejar en la RAM)
        if not self.ocupado and not self.cola:
            self._tomado(mid)
            return
        if globals().get("calentar_para_cola"):
            calentar_para_cola(mid)               # va a esperar: mientras tanto se lee su modelo a la RAM
        fut = asyncio.get_running_loop().create_future()
        item = [mid, fut, time.time()]
        self.cola.append(item)
        try:
            await fut
            self._tomado(mid)
        except asyncio.CancelledError:
            if item in self.cola:
                self.cola.remove(item)
            elif fut.done() and not fut.cancelled():
                self.soltar()          # le toco el turno justo cuando se cancelo: lo pasa al siguiente
            raise

    def soltar(self) -> None:
        self.tarea, self.motivo = None, ""
        if not self.cola:
            self.ocupado = False
            return
        actual = self.modelo_actual()
        elegido = self.cola[0]
        if actual and self.saltos < self.MAX_SALTOS:
            for it in self.cola:
                if it[0] == actual:
                    elegido = it
                    break
        self.saltos = self.saltos + 1 if elegido is not self.cola[0] else 0
        self.cola.remove(elegido)
        elegido[1].set_result(True)    # el turno pasa directo (sigue ocupado)

    def perdido(self) -> bool:
        """Tomado por una tarea que ya termino sin soltarlo: nadie mas lo va a soltar (la cola quedaria trabada)."""
        return self.ocupado and self.tarea is not None and self.tarea.done()

    async def __aenter__(self):
        await self.tomar(None)

    async def __aexit__(self, *exc):
        self.soltar()
