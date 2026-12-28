"""Parte de orquestador.py: Cola de la noche (trabajos pesados que se hacen solos en un horario).

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.

Se pueden encolar: video, musica y voz (los mismos datos que el Estudio), imagen (ComfyUI) y autopiloto (seguir el
plan de un proyecto). Corre uno a la vez, solo dentro del horario (o al pedir "correr ahora") y solo si nadie esta
usando el PC: si hubo un chat en los ultimos minutos, espera. Al terminar manda un resumen al celular (ntfy).
Todo queda en orquestador/cola/ (cola.json + los archivos grandes de cada pedido)."""

COLA_DIR = AQUI / "cola"
COLA_ARCHIVO = COLA_DIR / "cola.json"
COLA_TIPOS = ("video", "musica", "voz", "imagen", "autopiloto")
COLA_DEFECTO = {"activa": True, "desde": "01:00", "hasta": "08:00", "minutosSinUso": 10, "horasMaxAutopiloto": 3}


class ColaNoche:
    def __init__(self) -> None:
        self.items: list[dict] = leer_json(COLA_ARCHIVO, [])
        for it in self.items:                     # si el orquestador se cerro a mitad de un trabajo, se reintenta
            if it.get("estado") == "trabajando":
                it["estado"] = "pendiente"
        self.forzar = False                       # "correr ahora": hasta vaciar la cola, sin mirar el horario
        self.actual: dict | None = None
        self.motivo = ""                          # por que no esta corriendo (para la app)
        self.propio_hasta = 0.0                   # hasta cuando la actividad del modelo fue nuestra (autopiloto)
        self.hechos_tanda: list[dict] = []
        self.tarea: asyncio.Task | None = None
        self.reabrir: list[str] = []              # servicios que se cerraron para liberar RAM (se reabren al final)

    # ------------------------------------------------------------ datos
    def cfg(self) -> dict:
        return dict(COLA_DEFECTO, **(leer_config().get("cola") or {}))

    def guardar(self) -> None:
        COLA_DIR.mkdir(exist_ok=True)
        escribir_json(COLA_ARCHIVO, self.items)

    def agregar(self, tipo: str, datos: dict, titulo: str = "") -> dict:
        iid = uuid.uuid4().hex[:8]
        datos = dict(datos or {})
        for k in [k for k, v in datos.items() if k.endswith("_b64") and isinstance(v, str) and len(v) > 2000]:
            COLA_DIR.mkdir(exist_ok=True)         # imagenes/videos subidos: a un archivo aparte (cola.json chico)
            f = COLA_DIR / f"{iid}_{k}.txt"
            f.write_text(datos[k], encoding="utf-8")
            datos[k] = "@archivo:" + f.name
        if not titulo:
            titulo = str(datos.get("prompt") or datos.get("texto") or datos.get("estilo") or datos.get("ruta") or "")[:120]
        it = {"id": iid, "tipo": tipo, "titulo": titulo, "datos": datos, "estado": "pendiente", "creado": ahora(),
              "inicio": "", "fin": "", "mensaje": "", "archivos": []}
        self.items.append(it)
        self.guardar()
        return it

    def _datos_reales(self, it: dict) -> dict:
        d = dict(it["datos"])
        for k, v in list(d.items()):
            if isinstance(v, str) and v.startswith("@archivo:"):
                f = COLA_DIR / v.split(":", 1)[1]
                d[k] = f.read_text(encoding="utf-8") if f.exists() else ""
        return d

    def _limpiar_archivos(self, it: dict) -> None:
        """Los archivos aparte se mueven a cola/_hechos (no se borran; el usuario decide)."""
        for v in it["datos"].values():
            if isinstance(v, str) and v.startswith("@archivo:"):
                f = COLA_DIR / v.split(":", 1)[1]
                if f.exists():
                    (COLA_DIR / "_hechos").mkdir(exist_ok=True)
                    f.replace(COLA_DIR / "_hechos" / f.name)

    def info(self) -> dict:
        c = self.cfg()
        return {"items": self.items[-60:], "config": c, "enHorario": self.en_horario(c), "forzar": self.forzar,
                "actual": self.actual["id"] if self.actual else "", "motivo": self.motivo,
                "pendientes": sum(1 for x in self.items if x["estado"] == "pendiente")}

    # ------------------------------------------------------------ cuando corre
    @staticmethod
    def _minutos(hhmm: str) -> int:
        h, _, m = str(hhmm or "0:0").partition(":")
        return (int(h or 0) % 24) * 60 + int(m or 0) % 60

    def en_horario(self, c: dict | None = None) -> bool:
        c = c or self.cfg()
        if not c.get("activa", True):
            return False
        t = time.localtime()
        ahora_m, a, b = t.tm_hour * 60 + t.tm_min, self._minutos(c["desde"]), self._minutos(c["hasta"])
        return a <= ahora_m < b if a <= b else (ahora_m >= a or ahora_m < b)     # 01:00-08:00 o 23:00-07:00

    def puede_correr(self) -> str:
        """'' si puede tomar un trabajo; si no, el motivo."""
        c = self.cfg()
        if not self.forzar and not self.en_horario(c):
            return f"esperando el horario ({c['desde']} a {c['hasta']})" if c.get("activa", True) else "cola apagada"
        if gestor is None:
            return "iniciando"
        if autopiloto.info().get("activo"):
            return "hay un autopiloto trabajando"
        if any(t.get("estado") in ("en cola", "trabajando") for t in estudio_trabajos):
            return "el Estudio esta trabajando"
        if gestor.turno.locked():
            return "el modelo esta ocupado"
        uso = gestor.ultimo_uso
        if uso > self.propio_hasta + 5 and time.time() - uso < float(c["minutosSinUso"]) * 60:
            return f"estas usando el chat (espero {c['minutosSinUso']} min sin uso)"
        if self.modo_juego():
            return "estas jugando (la tarjeta la usa otro programa)"
        return ""

    @staticmethod
    def modo_juego() -> bool:
        """Hay un juego abierto si otro programa (no los nuestros) usa mas de ~1,5 GB de la tarjeta. Windows no dice cuanta
        VRAM usa cada programa: ahi cuenta un juego de Steam abierto o algo en pantalla completa."""
        if WINDOWS:
            return bool(juego_de_steam()) or escritorio_win.pantalla_completa()
        try:
            r = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=10)
            nuestros = ("llama-server", "python", "pythonw", "comfyui", "freevideo", "strata", "basalt")
            for linea in (r.stdout or "").splitlines():
                partes = [x.strip() for x in linea.split(",")]
                if len(partes) >= 3 and partes[2].isdigit() and int(partes[2]) > 1500:
                    nombre = Path(partes[1]).stem.lower()
                    if not any(n in nombre for n in nuestros):
                        return True
        except Exception:
            pass
        return False

    # ------------------------------------------------------------ bucle
    async def bucle(self) -> None:
        while True:
            try:
                await asyncio.sleep(30)
                pendientes = [x for x in self.items if x["estado"] == "pendiente"]
                if not pendientes:
                    self.motivo = "nada en la cola"
                    if self.hechos_tanda:
                        await self._resumen()
                    self.forzar = False
                    continue
                self.motivo = await asyncio.to_thread(self.puede_correr)     # usa nvidia-smi: no trabar el servidor
                if self.motivo:
                    if self.hechos_tanda and not self.forzar and not self.en_horario():
                        await self._resumen()          # se acabo el horario con cosas pendientes
                    continue
                await self._correr(pendientes[0])
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.motivo = f"error: {e}"
                await asyncio.sleep(60)

    async def _correr(self, it: dict) -> None:
        self.actual = it
        it.update(estado="trabajando", inicio=ahora(), mensaje="")
        self.guardar()
        gestor.evento(f"Cola de la noche: {it['tipo']} '{it['titulo'][:50]}'")
        try:
            d = self._datos_reales(it)
            if it["tipo"] == "video":
                await self._liberar_ram()
            if it["tipo"] in ("video", "musica", "voz"):
                await self._estudio(it, d)
            elif it["tipo"] == "imagen":
                await self._imagen(it, d)
            elif it["tipo"] == "autopiloto":
                await self._autopiloto(it, d)
            elif it["tipo"] == "encargo":                   # parte 34
                await trabajo_encargo(it, d)
            elif it["tipo"] in ("afinar", "comparar"):      # parte 30
                await trabajo_motor(it, d)
            else:
                raise ValueError(f"tipo desconocido: {it['tipo']}")
        except Exception as e:
            it["estado"], it["mensaje"] = "error", str(e)[:400]
        if it["estado"] == "trabajando":
            it["estado"] = "listo"
        it["fin"] = ahora()
        self.propio_hasta = time.time()
        self._limpiar_archivos(it)
        self.hechos_tanda.append(it)
        self.actual = None
        self.guardar()
        gestor.evento(f"Cola de la noche: {it['tipo']} {it['estado']}")

    async def _liberar_ram(self) -> None:
        """FreeVideo deja fijos en la RAM los bloques del modelo que caben; el resto lo relee del disco en CADA paso
        (medido 19-10: 25 de 50 bloques fijos, ~1,7 GB del disco por paso). De noche nadie usa Open WebUI ni la voz
        para conversar: se cierran para que quepan mas bloques, y se reabren al terminar la tanda.
        "colaLiberarRam": false en orquestador.json lo apaga."""
        if not leer_config().get("colaLiberarRam", True):
            return
        for nombre, puerto in (("openwebui", PUERTO_WEBUI), ("habla", PUERTO_HABLA)):
            if puerto_abierto(puerto) and nombre not in self.reabrir:
                await asyncio.to_thread(detener_servicio, nombre)
                self.reabrir.append(nombre)
                gestor.evento(f"Cola de la noche: cierro {nombre} para dejarle RAM al video (lo reabro al final)")

    async def _reabrir_servicios(self) -> None:
        reabrir, self.reabrir = self.reabrir, []
        for nombre in reabrir:
            gestor.evento(f"{nombre}: " + await asyncio.to_thread(iniciar_servicio, nombre) + " (fin de la cola de la noche)")

    async def _estudio(self, it: dict, d: dict) -> None:
        url = f"http://127.0.0.1:{PUERTO}"
        async with httpx.AsyncClient(timeout=60) as cli:
            r = await cli.post(f"{url}/api/estudio/{it['tipo']}", json=d)
            r.raise_for_status()
            tid = r.json()["trabajo"]["id"]
            limite = time.time() + 3 * 3600
            while time.time() < limite:
                await asyncio.sleep(10)
                t = (await cli.get(f"{url}/api/estudio/trabajo/{tid}")).json()
                it["mensaje"] = str(t.get("mensaje", ""))[:300]
                if t.get("estado") in ("listo", "error", "detenido"):     # detenido a mano: antes esperaba las 3 horas
                    it["estado"] = "listo" if t["estado"] == "listo" else "error"
                    it["archivos"] = t.get("archivos", [])
                    return
            raise TimeoutError("paso de 3 horas")

    async def _imagen(self, it: dict, d: dict) -> None:
        await asyncio.to_thread(lambda: None)
        if not puerto_abierto(PUERTO_COMFY):
            gestor.evento("comfyui: " + await asyncio.to_thread(iniciar_servicio, "comfyui") + " (cola de la noche)")
        for _ in range(90):
            if puerto_abierto(PUERTO_COMFY):
                break
            await asyncio.sleep(2)
        cantidad = max(1, min(int(d.get("cantidad", 1) or 1), 20))
        malas = 0
        for i in range(cantidad):
            n = _nucleo_comfy()
            it["mensaje"] = f"imagen {i + 1} de {cantidad}"
            r = await n.generar_imagen(str(d.get("prompt", "")), str(d.get("workflow", "")),
                                       int(d.get("ancho", 0) or 0), int(d.get("alto", 0) or 0))
            if not r.startswith("TAREA COMPLETADA"):
                malas += 1
                it["mensaje"] = r[:300]
            for im in getattr(n, "ultimos", []) or []:
                q = urlencode({"filename": im["filename"], "subfolder": im.get("subfolder", ""), "type": im.get("type", "output")})
                it["archivos"].append({"nombre": im["filename"], "url": f"/comfy/view?{q}"})
        it["estado"] = "error" if malas == cantidad else "listo"
        if it["estado"] == "listo":
            it["mensaje"] = f"{cantidad - malas} imagen(es)" + (f", {malas} fallaron" if malas else "")

    async def _autopiloto(self, it: dict, d: dict) -> None:
        horas = float(d.get("horas") or self.cfg()["horasMaxAutopiloto"])
        r = autopiloto.iniciar(str(d.get("ruta") or "."), str(d.get("rol") or "constructor"), int(d.get("max_tareas") or 0))
        if r != "ok":
            raise RuntimeError(r)
        limite = time.time() + horas * 3600
        while autopiloto.info().get("activo"):
            self.propio_hasta = time.time()       # la actividad del modelo es nuestra, no del usuario
            est = autopiloto.info()
            it["mensaje"] = f"tarea {est.get('hechas', 0)}/{est.get('total', 0)}: {str(est.get('actual', ''))[:120]}"
            if time.time() > limite or (not self.forzar and not self.en_horario()):
                autopiloto.parar = True           # termina la tarea en curso y se detiene
                it["mensaje"] += " (detenido: se acabo el tiempo)"
            await asyncio.sleep(15)
        est = autopiloto.info()
        it["mensaje"] = f"{est.get('mensaje', '')} ({est.get('hechas', 0)}/{est.get('total', 0)})"
        it["estado"] = "listo"

    async def _resumen(self) -> None:
        await self._reabrir_servicios()
        hechos, self.hechos_tanda = self.hechos_tanda, []
        bien = [x for x in hechos if x["estado"] == "listo"]
        mal = [x for x in hechos if x["estado"] != "listo"]
        quedan = sum(1 for x in self.items if x["estado"] == "pendiente")
        lineas = [f"{'✅' if x['estado'] == 'listo' else '❌'} {x['tipo']}: {x['titulo'][:60]}"
                  + (f" ({x['mensaje'][:200]})" if x["tipo"] == "comparar" else "") for x in hechos[:12]]
        texto = (f"{len(bien)} listos, {len(mal)} con error" + (f", quedan {quedan}" if quedan else "") + "\n"
                 + "\n".join(lineas))
        gestor.evento("Cola de la noche: " + texto.split("\n", 1)[0])
        try:
            await avisos.avisar("Cola de la noche", texto, clave=f"cola-{time.time():.0f}")
        except Exception:
            pass


cola = ColaNoche()


@app.get("/api/cola")
async def api_cola():
    return cola.info()


@app.post("/api/cola")
async def api_cola_agregar(request: Request):
    d = await request.json()
    tipo = str(d.get("tipo", ""))
    if tipo not in COLA_TIPOS:
        return JSONResponse({"error": f"tipo desconocido (usa: {', '.join(COLA_TIPOS)})"}, status_code=400)
    datos = d.get("datos") or {}
    if tipo == "imagen" and not str(datos.get("prompt", "")).strip():
        return JSONResponse({"error": "falta el prompt"}, status_code=400)
    if tipo == "autopiloto" and not str(datos.get("ruta", "")).strip():
        return JSONResponse({"error": "falta la ruta del proyecto"}, status_code=400)
    it = cola.agregar(tipo, datos, str(d.get("titulo") or ""))
    gestor.evento(f"Cola de la noche: +{tipo} '{it['titulo'][:50]}'")
    return {"ok": True, "item": {k: v for k, v in it.items() if k != "datos"}, "info": cola.info()}


@app.post("/api/cola/config")
async def api_cola_config(request: Request):
    d = await request.json()
    c = cola.cfg()
    for k in ("desde", "hasta"):
        if re.fullmatch(r"\d{1,2}:\d{2}", str(d.get(k, ""))):
            c[k] = str(d[k])
    if "activa" in d:
        c["activa"] = bool(d["activa"])
    for k in ("minutosSinUso", "horasMaxAutopiloto"):
        if k in d:
            c[k] = max(0.0, float(d[k]))
    guardar_config({"cola": c})
    return cola.info()


@app.post("/api/cola/ahora")
async def api_cola_ahora():
    cola.forzar = True
    return cola.info()


@app.post("/api/cola/{iid}/{accion}")
async def api_cola_item(iid: str, accion: str):
    it = next((x for x in cola.items if x["id"] == iid), None)
    if it is None:
        return JSONResponse({"error": "no existe"}, status_code=404)
    if accion == "quitar":
        if it["estado"] == "trabajando":
            return JSONResponse({"error": "esta trabajando; espera a que termine"}, status_code=409)
        cola._limpiar_archivos(it)
        cola.items.remove(it)
    elif accion == "subir":
        i = cola.items.index(it)
        if i > 0:
            cola.items[i - 1], cola.items[i] = cola.items[i], cola.items[i - 1]
    elif accion == "reintentar" and it["estado"] in ("error", "listo"):
        it.update(estado="pendiente", mensaje="", archivos=[])
    elif accion == "limpiar":                     # saca de la lista los terminados (no borra archivos)
        cola.items[:] = [x for x in cola.items if x["estado"] in ("pendiente", "trabajando")]
    else:
        return JSONResponse({"error": "accion desconocida"}, status_code=400)
    cola.guardar()
    return cola.info()


_al_iniciar_sin_cola = al_iniciar


async def al_iniciar():                            # noqa: F811  (agrega la cola al arranque de la parte 10)
    await _al_iniciar_sin_cola()
    cola.tarea = asyncio.create_task(cola.bucle())
