"""Parte de orquestador.py: Gestor del modelo (cargar/descargar/precalentar), app FastAPI y seguridad (Guardia).

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

# ---------------------------------------------------------------- gestor del modelo
async def liberar_vram_comfy() -> None:
    """Si ComfyUI esta abierto, le pide que saque sus modelos de la tarjeta (quedan en RAM) antes de cargar
    un modelo de texto. Cubre el caso de una imagen cortada a la mitad o generada a mano en ComfyUI."""
    if not puerto_abierto(PUERTO_COMFY):
        return
    try:
        async with httpx.AsyncClient(timeout=10) as cli:
            async def ocupado() -> float:
                dev = (await cli.get(f"http://127.0.0.1:{PUERTO_COMFY}/system_stats", timeout=5)).json()["devices"][0]
                return float(dev.get("torch_vram_total", 0))
            try:
                antes = await ocupado()
            except Exception:
                antes = 2e9
            if antes < 1.0e9:
                return                    # ComfyUI no tiene nada en la tarjeta: no hay que esperar
            await cli.post(f"http://127.0.0.1:{PUERTO_COMFY}/free", json={"unload_models": True, "free_memory": False})
            fin, previo, quietos = time.time() + 15, antes, 0
            while time.time() < fin:
                await asyncio.sleep(1)
                try:
                    ahora_v = await ocupado()
                except Exception:
                    break
                if ahora_v < 1.0e9:
                    break
                quietos = quietos + 1 if abs(ahora_v - previo) < 5e7 else 0
                if quietos >= 2:          # ya no baja mas: lo que queda es su reserva fija
                    break
                previo = ahora_v
    except Exception:
        pass


def opcional_que_fallo(args: list[str], m: dict) -> tuple[str, str] | None:
    """Si un modelo se cayo al cargar, lo primero opcional que se le puede quitar: (marca en ajustes, que es).
    "draft-mtp" va dentro de --spec-type, que con ngram es "draft-mtp,ngram-mod": se busca dentro de cada argumento."""
    spec = " ".join(str(a) for a in args)
    for cond, clave, nombre in (("draft-dflash" in spec, "dflashFalla", "DFlash"),
                                ("--moe-cache-mib" in args, "moeCacheFalla", "la cache de expertos en la tarjeta"),
                                ("draft-mtp" in spec and not m.get("mtp"), "mtpIntegradoFalla", "el MTP integrado")):
        if cond:
            return clave, nombre
    return None


def guarda_memoria(m: dict) -> bool:
    """Si se puede guardar y recuperar la conversacion del modelo (/slots). Strata: los adoptados con "klem strata" (0.2+).
    Basalt no tiene /slots: guarda conversaciones solo si su configuracion trae conversation-cache-disk-mib."""
    return not strata.externo(m) or bool(m.get("servidor")) and not strata.es_basalt(m)


def usa_herramientas(m: dict) -> bool:
    """El Strata viejo no sabia usarlas; el de "klem strata" si ("herramientas": true en modelos.json)."""
    return not strata.externo(m) or bool(m.get("herramientas"))


async def strata_nombre(cli: httpx.AsyncClient, m: dict) -> str:
    try:
        r = await cli.get(f"http://127.0.0.1:{PUERTO_MODELO}/v1/models", headers=AUTH_MODELO)
        return str(r.json()["data"][0]["id"])
    except Exception:
        return str(m.get("idServidor") or m["id"])


class Gestor:
    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.modelo: dict | None = None
        self.estado = "apagado"           # apagado | cargando | listo | error
        self.detalle = ""
        self.desde = 0.0
        self.ultimo_uso = 0.0
        self.log_ruta = LOGDIR / "modelo.log"
        self.log_f = None
        self.turno = Turno()              # un pedido a la vez (ver Turno)
        self.turno.modelo_actual = lambda: self.modelo["id"] if self.modelo else None
        self.cambio = asyncio.Lock()      # carga/descarga
        self.esperando = 0
        self.actual: dict | None = None   # pedido en curso
        self.actividad: collections.deque = collections.deque(maxlen=40)
        self.eventos: collections.deque = collections.deque(maxlen=60)
        self.contexto: dict = {}
        self.memoria: dict = self._leer_memorias()   # modelo id -> [archivo .bin en kvDir, hora, firma] de su ultima conversacion
        self.sin_memoria: set = set()    # modelos donde guardar el slot fallo
        self.preserva: dict = {}         # modelo id -> su plantilla tiene preserve_thinking
        self.memoria_reciente = 0.0      # hacer_consulta ya guardo hace poco: no duplicar
        self.ultimo_cambio: dict = {}

    def evento(self, texto: str) -> None:
        self.eventos.appendleft({"hora": ahora(), "texto": texto})
        try:
            avisos.vigilar_evento(texto)          # los importantes llegan al celular (avisos.py)
        except Exception:
            pass

    def resolver(self, nombre: str | None) -> dict | None:
        cfg = leer_config()
        modelos = {m["id"]: m for m in leer_modelos()}
        if nombre and nombre in cfg["roles"]:
            nombre = cfg["roles"][nombre]
        if nombre in modelos:
            return modelos[nombre]
        if not nombre and self.modelo:
            return self.modelo
        # nombre desconocido: el modelo del rol "chat". Si ese no esta en este PC, otro que si: antes el chat no contestaba
        return next((modelos[x] for x in [cfg["roles"].get("chat"), *cfg["roles"].values()] if x in modelos), None) \
            or next(iter(modelos.values()), None)

    def id_servidor(self) -> str:
        if not self.modelo:
            return ""
        return self.modelo.get("idServidor") or self.modelo["id"]

    async def asegurar(self, m: dict) -> None:
        """Deja cargado el modelo m (si ya lo esta, no hace nada)."""
        if globals().get("modo_estado", {}).get("modo") == "juego":
            raise RuntimeError("Modo juego activo: la IA esta descargada para dejarle la tarjeta al juego. "
                               "Sal del modo juego para usarla.")
        async with self.cambio:
            if self.modelo and self.modelo["id"] == m["id"] and self.estado == "listo" and self.proc and self.proc.poll() is None:
                if puerto_abierto(PUERTO_MODELO):
                    return
                # el proceso sigue vivo pero ya no atiende (se colgo o quedo a medio cerrar): se reinicia
                self.evento(f"{m['nombre']} dejo de responder; lo reinicio")
            t0 = time.time()
            await self._descargar()
            t1 = time.time()
            await liberar_vram_comfy()
            # el modelo rapido (Bonsai 9B, ~2,5 GB) y Qwen3-TTS 0.6B caben juntos (medido 27-10: 7,0 de 8 GB): cerrar la voz
            # obligaba al control por voz a arrancarla en frio (~10 s antes de la primera palabra) en cada conversacion
            if not (m["id"] == leer_config().get("roles", {}).get("rapido") and leer_config().get("vozConRapido", True)):
                await liberar_voz()
            await liberar_freevideo()
            t2 = time.time()
            await self._cargar(m)
            t3 = time.time()
            self.ultimo_cambio = {"modelo": m["nombre"], "descargar": round(t1 - t0, 1), "liberar": round(t2 - t1, 1),
                                  "cargar": round(t3 - t2, 1), "hora": ahora()}
            self.evento(f"Cambio a {m['nombre']}: descargar {t1 - t0:.1f} s, liberar otros {t2 - t1:.1f} s, "
                        f"cargar {t3 - t2:.1f} s")

    # ---- memoria entre cambios: al sacar el modelo de la tarjeta (imagen, voz, video, 3D, otro modelo) se guarda su
    # cache de la conversacion (slot KV) y al volver a cargarlo se restaura: no relee el chat entero (con chats largos
    # eran 20+ s despues de cada imagen). "memoriaEntreCambios": false en orquestador.json lo apaga.
    # Sobrevive a reiniciar el orquestador: las relecturas mas caras de Tiel (50-90k tokens, 2-3 min) venian de ahi.
    @staticmethod
    def _leer_memorias() -> dict:
        try:
            return {k: v for k, v in json.loads((LOGDIR / "memoria_kv.json").read_text("utf-8")).items() if len(v) == 3}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}

    def _anotar_memorias(self) -> None:
        try:
            escribir_json(LOGDIR / "memoria_kv.json", self.memoria)
        except OSError as e:
            self.evento(f"No pude anotar la memoria guardada: {e}")

    @staticmethod
    def _firma_memoria(m: dict) -> list:
        """Lo que tiene que coincidir para poder restaurar un slot (cambiar el contexto o la cache lo invalida)."""
        aj = leer_config()["ajustes"].get(m["id"]) or {}
        return [m.get("archivo") or [m.get("config"), m.get("strataArgs")], aj.get("ctx"), aj.get("kv")]

    async def _guardar_memoria(self) -> None:
        m = self.modelo
        if not m or not guarda_memoria(m) or self.estado != "listo" or not leer_config().get("memoriaEntreCambios", True):
            return
        if m["id"] in self.sin_memoria or time.time() - self.memoria_reciente < 15 or not puerto_abierto(PUERTO_MODELO):
            return
        # Medido 17-10 con Bonsai (hibrido): con pensamiento NO sirve si el razonamiento no vuelve en el historial (sin
        # los checkpoints el modelo hibrido no puede retroceder: relee todo). Desde 26-10 vuelve (pensamientoEnHistorial
        # + preserve_thinking de la plantilla): 10813 -> 22 tokens. Si la plantilla no lo tiene (ej. MiroThinker), no se guarda.
        aj = leer_config()["ajustes"].get(m["id"]) or {}
        if m.get("piensa") and str(aj.get("esfuerzo", "")) != "ninguno":
            if not (aj.get("pensamientoEnHistorial", leer_config().get("pensamientoEnHistorial", True))
                    and await self._preserva_pensamiento(m)):
                return
        archivo = "auto-" + re.sub(r"[^A-Za-z0-9._-]", "_", m["id"])[:60] + ".bin"
        t1 = time.time()
        if self.memoria.pop(m["id"], None):        # se va a sobrescribir: si esto se corta no puede quedar anotado a medias
            self._anotar_memorias()
        res = await slot_accion("save", archivo, intentos=1, segundos=40)
        if res is None:
            self.sin_memoria.add(m["id"])          # este modelo/binario no lo soporta (ej. con vision): no reintentar
            return
        if int(res.get("n_saved") or 0) >= 300:
            self.memoria[m["id"]] = [archivo, time.time(), self._firma_memoria(m)]
            self._anotar_memorias()
            self.evento(f"Guarde la memoria de {m['nombre']} ({res['n_saved']} tokens, {time.time() - t1:.1f} s)")

    async def _preserva_pensamiento(self, m: dict) -> bool:
        """Si la plantilla del modelo cargado sabe devolver el razonamiento al historial (preserve_thinking)."""
        if m["id"] not in self.preserva:
            try:
                async with httpx.AsyncClient(timeout=10) as cli:
                    r = await cli.get(f"http://127.0.0.1:{PUERTO_MODELO}/props", headers=AUTH_MODELO)
                self.preserva[m["id"]] = "preserve_thinking" in str(r.json().get("chat_template", ""))
            except Exception:
                return False
        return self.preserva[m["id"]]

    async def _restaurar_memoria(self, m: dict) -> None:
        dato = self.memoria.pop(m["id"], None)
        if not dato:
            return
        self._anotar_memorias()
        if time.time() - dato[1] > 3 * 3600 or dato[2] != self._firma_memoria(m):
            return
        t1 = time.time()
        res = await slot_accion("restore", dato[0], intentos=1)
        if res and res.get("n_restored"):
            self.evento(f"{m['nombre']} recupero su memoria ({res['n_restored']} tokens, {time.time() - t1:.1f} s): "
                        "no relee la conversacion")

    async def _descargar(self) -> None:
        if self.proc is not None:
            try:
                await self._guardar_memoria()
            except Exception as e:
                self.evento(f"No pude guardar la memoria: {e}")
            nombre = self.modelo["nombre"] if self.modelo else "modelo"
            self.evento(f"Descargando {nombre}")
            self.estado = "descargando"
            antes = (_vram_nvml() or {}).get("usado")
            await asyncio.to_thread(matar_arbol, self.proc)
            await self._esperar_vram_libre(antes)
        self.proc, self.modelo, self.estado, self.detalle = None, None, "apagado", ""
        if self.log_f:
            try:
                self.log_f.close()
            except Exception:
                pass
            self.log_f = None

    @staticmethod
    async def _esperar_vram_libre(antes: int | None) -> None:
        """Antes se esperaban 2 s fijos tras cerrar el modelo. El proceso ya termino (matar_arbol espera): solo falta
        que el driver devuelva la memoria. Se mira la tarjeta hasta que deja de bajar (maximo 2 s)."""
        if antes is None:
            await asyncio.sleep(2)                  # sin NVML no se puede mirar: como antes
            return
        previo, fin = antes, time.time() + 2
        while time.time() < fin:
            await asyncio.sleep(0.15)
            ahora_v = (_vram_nvml() or {}).get("usado", 0)
            if ahora_v < antes - 300 and abs(ahora_v - previo) < 30:
                return                              # ya bajo y se quedo quieta
            previo = ahora_v

    async def _cargar(self, m: dict) -> None:
        aj = leer_config()["ajustes"].get(m["id"]) or ajustes_por_defecto(m)
        if strata.externo(m):
            args, cwd = comando_strata(m, aj)
            limite = 900
        else:
            args, cwd = await asyncio.to_thread(comando_llama, m, aj)
            limite = 420
        if puerto_abierto(PUERTO_MODELO):
            # Algo sigue escuchando en el puerto del modelo (un llama-server colgado de antes): el nuevo no podria
            # abrirlo, o las conexiones caerian en el viejo y se cortarian (ReadError).
            self.evento(f"El puerto {PUERTO_MODELO} sigue ocupado por un modelo anterior; lo cierro")
            await asyncio.to_thread(matar_por_puerto, PUERTO_MODELO, ("llama", "python", "strata", "basalt"))
            for _ in range(10):
                await asyncio.sleep(1)
                if not puerto_abierto(PUERTO_MODELO):
                    break
            else:
                self.estado, self.detalle = "error", "puerto ocupado por un proceso colgado"
                self.evento(f"No pude liberar el puerto {PUERTO_MODELO}: hay un llama-server colgado. Reinicia el PC.")
                raise RuntimeError(f"El puerto {PUERTO_MODELO} esta tomado por un modelo colgado que no se deja "
                                   "cerrar. Reinicia el PC.")
        self.modelo, self.estado, self.desde = m, "cargando", time.time()
        self.detalle = f"contexto {aj['ctx']}, cache {aj['kv']}"
        self.evento(f"Cargando {m['nombre']} ({self.detalle})")
        try:          # el log de la carga anterior se guarda (sirve para ver por que se cayo un modelo)
            if self.log_ruta.exists():
                plataforma.reemplazar(self.log_ruta, self.log_ruta.with_name("modelo.anterior.log"))
        except OSError:
            pass
        if self.log_f:                    # el reintento sin MTP llega aqui con el log del intento anterior abierto
            try:
                self.log_f.close()
            except Exception:
                pass
        log = self.log_f = open(self.log_ruta, "w", encoding="utf-8", errors="replace")
        log.write(f"[{ahora()}] {' '.join(args)}\n\n")
        log.flush()
        try:
            env = dict(os.environ, STRATA_API_KEY=LLAMA_CLAVE) if strata.externo(m) else None
            self.proc = popen_hijo(args, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, env=env)
        except Exception as e:
            self.estado, self.detalle = "error", f"no pude iniciar: {e}"
            self.evento(f"Error al iniciar {m['nombre']}: {e}")
            raise RuntimeError(self.detalle)
        fin = time.time() + limite
        async with httpx.AsyncClient(timeout=3) as cli:
            while time.time() < fin:
                if self.proc.poll() is not None:
                    break
                try:
                    r = await cli.get(f"http://127.0.0.1:{PUERTO_MODELO}/health", headers=AUTH_MODELO)
                    if r.status_code == 200 and (not strata.externo(m) or strata.listo(r)):
                        if strata.externo(m):        # exige su propio nombre de modelo en cada pedido
                            self.modelo = m = dict(m, idServidor=await strata_nombre(cli, m))
                        self.estado, self.desde, self.ultimo_uso = "listo", time.time(), time.time()
                        self.evento(f"{m['nombre']} listo en {int(time.time() - fin + limite)} s")
                        try:
                            await self._restaurar_memoria(m)
                        except Exception as e:
                            self.evento(f"No pude restaurar la memoria: {e}")
                        if (m.get("cpuMoe") or m.get("otCpu")) and not m.get("sinMmap") and \
                                leer_config().get("precalentar", True):
                            asyncio.create_task(self._precalentar(m))
                        return
                except Exception:
                    pass
                await asyncio.sleep(0.3)          # antes 1,5 s: con el modelo en RAM carga en ~3 s, no vale esperar de mas
        cola = "\n".join(self.leer_log(12))
        quitar = opcional_que_fallo(args, m) if self.proc.poll() is not None else None
        if quitar and getattr(self, "_reintentos", 0) < 3:
            # lo opcional (DFlash, cache de expertos, MTP integrado) no funciono con este modelo/binario (o no cupo en la
            # VRAM): se marca en ajustes[id] y se carga sin eso. Para volver a probarlo se borra la marca.
            clave, nombre = quitar
            cfg = leer_json(CONFIG, {})
            cfg.setdefault("ajustes", {}).setdefault(m["id"], {})[clave] = True
            escribir_json(CONFIG, cfg)
            self.evento(f"{m['nombre']}: {nombre} no funciono ({cola.strip().splitlines()[-1][:150] if cola.strip() else '?'}); "
                        f"cargo sin eso (ajustes.{clave} en orquestador.json)")
            self._reintentos = getattr(self, "_reintentos", 0) + 1
            try:
                return await self._cargar(m)
            finally:
                self._reintentos -= 1
        motivo = "se cerro al cargar" if self.proc.poll() is not None else "no respondio a tiempo"
        await asyncio.to_thread(matar_arbol, self.proc)
        self.proc, self.estado = None, "error"
        self.detalle = f"{m['nombre']} {motivo}"
        self.evento(f"Error: {self.detalle}")
        raise RuntimeError(f"{self.detalle}. Ultimas lineas:\n{cola}")

    async def _precalentar(self, m: dict) -> None:
        """Los expertos que quedan en RAM se leen del disco recien cuando el primer pedido los usa, de a pedacitos
        (medido 17-10: el primer pedido a Tiel tardo 90-110 s). Aqui se lee el GGUF de corrido en segundo plano,
        asi queda en la cache de disco del sistema y el primer pedido lo encuentra en memoria."""
        if globals().get("calentar") and leer_config().get("ramInteligente", True):
            await calentar(m, "expertos del modelo recien cargado")     # parte 18: uno a la vez, prioridad idle
            return
        try:
            f = Path(ruta_os(m["archivo"]))
            partes = sorted(f.parent.glob(re.sub(r"-00001-of-(\d+)", r"-*-of-\1", f.name))) if "-00001-of-" in f.name else [f]
            total = sum(x.stat().st_size for x in partes)
            ram = leer_ram()
            if ram and total / 2**30 > ram["total"] * 0.85:
                self.evento(f"{m['nombre']}: no precaliento ({total / 2**30:.0f} GB no caben en la RAM)")
                return
            self.evento(f"Precalentando {m['nombre']} ({total / 2**30:.1f} GB del disco a la RAM)...")
            t0 = time.time()

            def leer() -> bool:
                buf = bytearray(16 * 2**20)
                vista = memoryview(buf)
                for parte in partes:
                    with open(parte, "rb", buffering=0) as fh:
                        while True:
                            if not (self.modelo and self.modelo["id"] == m["id"]):
                                return False         # cambiaron de modelo: se deja
                            if not fh.readinto(vista):
                                break
                return True
            if await asyncio.to_thread(leer):
                self.evento(f"{m['nombre']} precalentado en {time.time() - t0:.0f} s")
        except Exception as e:
            self.evento(f"No pude precalentar {m['nombre']}: {e}")

    async def descargar(self) -> None:
        async with self.cambio:
            await self._descargar()

    def leer_log(self, n: int = 80) -> list[str]:
        try:
            with open(self.log_ruta, "rb") as f:
                f.seek(0, 2)
                tam = f.tell()
                f.seek(max(0, tam - 40000))
                texto = f.read().decode("utf-8", errors="replace")
            return texto.splitlines()[-n:]
        except Exception:
            return []


gestor: Gestor | None = None
servicios: dict[str, subprocess.Popen] = {}
from contextlib import asynccontextmanager


def diagnostico_modelo() -> str:
    """Estado de llama-server y sus ultimas lineas, para errores.log (ayuda a saber si se cayo o solo corto la conexion)."""
    try:
        if gestor is None or gestor.proc is None:
            estado = "no habia proceso del modelo"
        elif gestor.proc.poll() is None:
            estado = f"llama-server sigue vivo (puerto {'abierto' if puerto_abierto(PUERTO_MODELO) else 'CERRADO'})"
        else:
            estado = f"llama-server SE CERRO (codigo {gestor.proc.poll()})"
        lineas = gestor.leer_log(400) if gestor else []
        # Si llama-server aborta, las ultimas lineas son solo el stack trace y la CAUSA (CUDA error, OOM, assert)
        # queda mas arriba: se busca aparte y se pone primero.
        causa = [x for x in lineas if re.search(
            r"CUDA error|GGML_ASSERT|ggml_abort|out of memory|failed to allocate|cudaMalloc|illegal memory|"
            r"Segmentation|terminate called|what\(\)|unable to allocate", x, re.I)][:4]
        cola = "\n".join("    " + x for x in lineas[-15:])
        txt_causa = ("  -> posible causa en modelo.log:\n" + "\n".join("    " + x[:300] for x in causa) + "\n") if causa else ""
        return f"  -> {estado}; {txt_causa}  ultimas lineas de modelo.log:\n{cola}\n"
    except Exception as e:
        return f"  -> sin diagnostico ({e})\n"


def _silenciar_cortes(loop, ctx):
    """asyncio avisa con un traceback cada vez que el celular o el navegador cortan una conexion; es inofensivo."""
    if isinstance(ctx.get("exception"), (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
        return
    loop.default_exception_handler(ctx)


@asynccontextmanager
async def ciclo_de_vida(_app):
    asyncio.get_running_loop().set_exception_handler(_silenciar_cortes)
    await al_iniciar()
    yield
    await al_cerrar()

app = FastAPI(title="Orquestador IA", docs_url=None, redoc_url=None, lifespan=ciclo_de_vida)


# ---------------------------------------------------------------- seguridad
# 1) Cualquier pagina web abierta en el navegador puede mandar un POST "simple" a http://localhost:8080 (apagar el PC,
#    cambiar ajustes, modo IA...). Se rechazan los pedidos que cambian algo si vienen de OTRO sitio. Los programas
#    (Open WebUI, Cline, curl, las herramientas) no mandan cabecera Origin y pasan igual.
# 2) Opcional: "claveRed" en orquestador.json. Si se pone, los equipos de la red (no este PC ni Tailscale) necesitan la
#    clave: se abre una vez http://IP:8080/app?clave=LA_CLAVE y queda guardada en una cookie (o cabecera X-Clave /
#    Authorization: Bearer). Vacia = como antes.
import hmac
import ipaddress
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, quote, unquote, urlsplit

METODOS_QUE_CAMBIAN = {"POST", "PUT", "PATCH", "DELETE"}
_RED_TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
_clave_cache = {"mtime": None, "clave": ""}


def _clave_red() -> str:
    try:
        mt = CONFIG.stat().st_mtime
    except OSError:
        return ""
    if mt != _clave_cache["mtime"]:
        _clave_cache.update(mtime=mt, clave=str(leer_json(CONFIG, {}).get("claveRed") or ""))
    return _clave_cache["clave"]


_nombres_cache = {"t": 0.0, "nombres": frozenset()}


def nombres_propios() -> frozenset:
    """Nombres con que se puede llamar a este PC: localhost, su nombre de red, el de Tailscale (urlPublica) y los
    de "hostsPermitidos" en orquestador.json. Antes se aceptaba CUALQUIER *.ts.net, pero cualquiera puede publicar
    una pagina en algo.ts.net (Tailscale Funnel) y desde ahi mandar pedidos a localhost:8080."""
    if time.time() - _nombres_cache["t"] < 30:
        return _nombres_cache["nombres"]
    cfg = leer_json(CONFIG, {})
    n = {"localhost", "127.0.0.1", "::1"}
    try:
        pc = socket.gethostname().lower()
        n.update({pc, pc + ".local"})
    except Exception:
        pass
    for u in [cfg.get("urlPublica") or ""] + list(cfg.get("hostsPermitidos") or []):
        u = str(u).strip().lower()
        if u:
            n.add((urlsplit(u).hostname or "") if "//" in u else u.split(":")[0])
    n.discard("")
    _nombres_cache.update(t=time.time(), nombres=frozenset(n))
    return _nombres_cache["nombres"]


def _es_ip(h: str) -> bool:
    try:
        ipaddress.ip_address(h.strip("[]"))
        return True
    except ValueError:
        return False


def host_permitido(host: str) -> bool:
    """Contra 'DNS rebinding' (una pagina cuyo dominio de pronto apunta a 127.0.0.1): solo se atiende si la
    cabecera Host es una IP o un nombre conocido de este PC. Los programas locales mandan 'localhost' o la IP."""
    h = (host or "").lower().strip()
    if not h:
        return True                       # HTTP/1.0 o clientes raros sin Host: no es un navegador
    h = h[1:h.index("]")] if h.startswith("[") and "]" in h else h.rsplit(":", 1)[0] if h.count(":") == 1 else h
    # *.ts.net lo resuelve Tailscale (no se puede hacer apuntar a 127.0.0.1): sirve como Host, no como Origin
    return _es_ip(h) or h in nombres_propios() or h.endswith(".ts.net")


def _origen_confiable(origen: str, host: str) -> bool:
    try:
        o = urlsplit(origen)
    except Exception:
        return False
    if not o.hostname:
        return False                      # "null" (archivos locales, iframes aislados)
    if o.netloc.lower() == (host or "").lower() and host_permitido(host):
        return True                       # la propia app (localhost, IP de la wifi o Tailscale)
    h = o.hostname.lower()
    if not (_es_ip(h) and ipaddress.ip_address(h).is_loopback or h in nombres_propios()):
        return False
    # Ademas el PUERTO: antes valia cualquier pagina de localhost, y un servidor cualquiera (ej. uno que levanto un
    # comando en el :5000) podia abrirse en el navegador y aprobar comandos. Solo el orquestador, Open WebUI y la
    # direccion publica exacta (urlPublica, por Tailscale).
    puerto = o.port or (443 if o.scheme == "https" else 80)
    if puerto in (PUERTO, PUERTO_WEBUI):
        return True
    pub = urlsplit(str(leer_json(CONFIG, {}).get("urlPublica") or ""))
    return bool(pub.hostname) and pub.hostname.lower() == h and (pub.port or (443 if pub.scheme == "https" else 80)) == puerto


def _cliente_local(scope) -> bool:
    ip = (scope.get("client") or ("", 0))[0]
    try:
        d = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return d.is_loopback or d in _RED_TAILSCALE


class Guardia:
    def __init__(self, app_):
        self.app = app_

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        hdrs = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        ruta = scope.get("path", "")
        motivo, codigo, poner_cookie = None, 0, False
        origen = hdrs.get("origin")
        if not host_permitido(hdrs.get("host", "")):
            motivo, codigo = "Nombre de host desconocido (agregalo a hostsPermitidos en orquestador.json)", 421
        elif scope.get("method") in METODOS_QUE_CAMBIAN and origen and not _origen_confiable(origen, hdrs.get("host", "")):
            motivo, codigo = f"Pedido bloqueado: viene de otro sitio ({origen[:80]})", 403
        clave = _clave_red()
        if not motivo and clave and not _cliente_local(scope):
            qs = parse_qs(scope.get("query_string", b"").decode("latin-1"))
            en_url = (qs.get("clave") or [""])[0]
            galleta = SimpleCookie()
            try:
                galleta.load(hdrs.get("cookie", ""))
            except Exception:
                pass
            dada = hdrs.get("x-clave") or (unquote(galleta["clave_ia"].value) if "clave_ia" in galleta else "") or en_url
            auth = hdrs.get("authorization", "")
            if not dada and auth.lower().startswith("bearer "):
                dada = auth[7:].strip()
            if not hmac.compare_digest(dada.encode(), clave.encode()):
                motivo, codigo = "Falta la clave de acceso: abre /app?clave=TU_CLAVE una vez desde este equipo", 401
            elif en_url:
                poner_cookie = True
        if motivo:
            cuerpo = {"error": {"message": motivo}} if ruta.startswith("/v1") else {"error": motivo}
            return await JSONResponse(cuerpo, status_code=codigo)(scope, receive, send)
        if not poner_cookie:
            return await self.app(scope, receive, send)

        async def enviar(msg):
            if msg["type"] == "http.response.start":
                galleta_txt = f"clave_ia={quote(clave)}; Max-Age=31536000; Path=/; HttpOnly; SameSite=Lax"
                msg = dict(msg, headers=list(msg.get("headers") or []) + [(b"set-cookie", galleta_txt.encode())])
            await send(msg)
        return await self.app(scope, receive, enviar)


app.add_middleware(Guardia)
