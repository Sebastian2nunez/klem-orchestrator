"""Parte de orquestador.py: una sola cola para la tarjeta, tambien para los trabajos de otros programas (una cola propia como gpu.py,
con Blender, ComfyUI o scripts de Python).

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.

Klem no corre esos trabajos ni recibe sus comandos: PRESTA la tarjeta. El otro programa la pide, espera su turno en la misma cola del chat,
corre lo suyo como siempre y la devuelve (motor/klem_gpu.py es ese lado). Asi el chat no gana una forma de correr comandos sin preguntar.

- Un trabajo que ya empezo no se corta nunca.
- Los trabajos van en el orden en que se pidieron: uno puede usar lo que hizo el anterior. Los seguidos comparten el prestamo: el modelo de
  texto no vuelve entre uno y otro, y ComfyUI conserva los suyos.
- Si alguien espera en el chat, el siguiente trabajo pasa antes solo si se sabe que es corto ("esperaMaxChat"); si no, contesta el chat.
- El modelo se descarga solo si hace falta: lo que ocupa cada tipo de trabajo se mide, y si cabe al lado corren los dos.
- Al final el modelo vuelve cuando hay RAM: Basalt con poca RAM lee del disco y se arrastra.
"trabajosGpu": {"modo": "simple"} hace lo de antes (descargar y volver a cargar en cada trabajo): sirve para comparar midiendo."""

TARJETA_MEDIDO = LOGDIR / "trabajos_medidos.json"     # tipo -> {"vram": [MiB...], "ram": [MiB...], "seg": [...], "sigue": [...]}, los ultimos 5
TARJETA_VIVO = LOGDIR / "prestamo.json"               # el prestamo en curso, por si Klem se reinicia a la mitad
MARGEN_VRAM, MARGEN_RAM = 400, 2048                   # MiB que tienen que sobrar para correr al lado del modelo
prestamos: list[dict] = []                            # el primero es el que corre o el que sigue
tarjeta_estado = {"tarea": None, "tras": "", "ultimo": ("", 0.0)}


def ajustes_trabajos() -> dict:
    d = {"modo": "afinado", "esperaMaxChat": 90, "colchon": 25, "ramModeloGB": 0, **(leer_config().get("trabajosGpu") or {})}
    return d


def _vive(pid) -> bool:
    if not pid:
        return False
    if WINDOWS:
        return any(p == int(pid) for p, _, _ in plataforma.procesos())
    try:
        return Path(f"/proc/{int(pid)}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def _ram_libre() -> int:
    return plataforma.memoria()[1] // 2**20


def medido(tipo: str, parecido: bool = False) -> dict:
    """Lo que ocupo ese tipo de trabajo las ultimas veces: el maximo de memoria y la mitad de los tiempos ({} = no se sabe).
    parecido: si no se conoce "material.py roble", vale lo de "material.py"."""
    todo = leer_json(TARJETA_MEDIDO, {})
    d = todo.get(tipo) or {}
    if parecido and len(d.get("seg") or []) < 2:
        d = todo.get(tipo.split(" ")[0]) or {}
    if len(d.get("seg") or []) < 2:
        return {}
    return {"vram": max(d["vram"]) if d.get("vram") else None, "ram": max(d.get("ram") or [0]), "seg": sorted(d["seg"])[len(d["seg"]) // 2]}


def _aprender(p: dict) -> None:
    todo = leer_json(TARJETA_MEDIDO, {})
    for tipo in {p["tipo"], p["tipo"].split(" ")[0]}:
        d = todo.setdefault(tipo, {})
        for k, v in (("vram", p.get("pico")), ("ram", p.get("ram")), ("seg", p.get("seg"))):
            if v is not None:
                d[k] = [*(d.get(k) or []), v][-5:]
    try:
        escribir_json(TARJETA_MEDIDO, todo)
    except OSError:
        pass


def _anotar_si_sigue(tipo: str, sigue: bool, corregir: bool = False) -> None:
    """Si despues de ese tipo de trabajo vino otro. Si nunca vienen juntos, no vale la pena guardarles lugar."""
    todo = leer_json(TARJETA_MEDIDO, {})
    d = todo.setdefault(tipo.split(" ")[0], {})
    antes = d.get("sigue") or []
    d["sigue"] = [*(antes[:-1] if corregir else antes), sigue][-3:]
    with contextlib.suppress(OSError):
        escribir_json(TARJETA_MEDIDO, todo)


def _ram_para(m: dict | None, liberado: int = 0) -> int:
    """MiB que tienen que estar libres antes de volver a cargar ese modelo: lo mas que devolvio al salir. Basalt y Strata guardan los
    expertos en la RAM: cargados con menos de ~22 GB (medido en un PC de 32) dejan una parte en el disco, y asi se quedan."""
    if not m:
        return 0
    if ajustes_trabajos()["ramModeloGB"]:
        return int(ajustes_trabajos()["ramModeloGB"] * 1024)
    todo = leer_json(TARJETA_MEDIDO, {})
    visto = max(liberado, int((todo.get("modelos") or {}).get(m["id"]) or 0))
    if liberado and visto == liberado:
        todo.setdefault("modelos", {})[m["id"]] = visto
        with contextlib.suppress(OSError):
            escribir_json(TARJETA_MEDIDO, todo)
    return max(visto, min(22 * 1024, int(plataforma.memoria()[0] / 2**20 * 0.7))) if strata.externo(m) else visto


def cabe_al_lado(p: dict) -> bool:
    """Si el trabajo puede correr sin sacar al modelo: solo con medidas de antes, y nunca con ComfyUI (sus modelos llenan la tarjeta)."""
    if ajustes_trabajos()["modo"] == "simple" or p["comfy"] or not gestor.modelo or gestor.estado != "listo":
        return False
    m, v = medido(p["tipo"]), _vram_nvml()
    return bool(m and v and m["vram"] is not None and m["vram"] + MARGEN_VRAM <= v["total"] - v["usado"] and m["ram"] + MARGEN_RAM <= _ram_libre())


def sigue_el_trabajo(siguiente: dict, esperando: float) -> bool:
    """Con alguien esperando en el chat hace `esperando` segundos: si el trabajo que viene pasa antes."""
    m = medido(siguiente["tipo"], parecido=True)
    return bool(m) and esperando + m["seg"] <= ajustes_trabajos()["esperaMaxChat"]


def prestamo_visible() -> dict | None:
    p = prestamos[0] if prestamos else None
    return {"nombre": p["nombre"], "corre": p["estado"] == "tuya", "alLado": p["alLado"], "enCola": len(prestamos) - 1,
            "segundos": int(time.time() - (p["desde"] or p["pedido"]))} if p else None


def _anotar_vivo(p: dict | None) -> None:
    try:
        escribir_json(TARJETA_VIVO, {k: p[k] for k in ("id", "tipo", "nombre", "clase", "comfy", "pid", "pidCola")} if p else {})
    except OSError:
        pass


def _nuevo_prestamo(d: dict) -> dict:
    return {"id": str(d["id"])[:80], "tipo": str(d.get("tipo") or "?")[:80], "nombre": str(d.get("nombre") or d.get("tipo") or "?")[:80],
            "clase": d["clase"] if d.get("clase") in ("3D", "imagen") else "otro", "comfy": bool(d.get("comfy")), "pid": int(d.get("pid") or 0), "pidCola": int(d.get("pidCola") or 0), "pedido": time.time(),
            "desde": 0.0, "estado": "espera", "alLado": False, "cedio": False, "sigueDeOtro": False, "quedan": 0, "codigo": None}


async def _correr_prestamo(p: dict) -> None:
    """Le da la tarjeta y espera a que la devuelva. Mientras, mide cuanta VRAM y RAM usa. Si el otro programa muere, se recupera sola."""
    v, ram0 = _vram_nvml(), _ram_libre()
    base = v["usado"] if v else None
    pico, ram_min, muerto = base, ram0, 0
    p.update(estado="tuya", desde=time.time())
    _anotar_vivo(p)
    gestor.evento(f"Tarjeta prestada a {p['nombre']}" + (" (cabe al lado del modelo)" if p["alLado"] else ""))
    while p["estado"] == "tuya":
        await asyncio.sleep(1)
        v = _vram_nvml()
        if v and pico is not None:
            pico = max(pico, v["usado"])
        ram_min = min(ram_min, _ram_libre())
        # con el trabajo terminado, su programa tarda unos segundos en avisar; si tambien murio, no va a avisar nadie
        duenos = [x for x in (p["pid"], p["pidCola"]) if x]
        vivos = [await asyncio.to_thread(_vive, x) for x in duenos] if muerto or int(time.time()) % 5 == 0 else [True]
        muerto = 0 if any(vivos) else muerto + 1
        if muerto >= 5:
            gestor.evento(f"{p['nombre']} se cerro sin devolver la tarjeta: la recupero")
            break
    p.update(estado="listo", seg=round(time.time() - p["desde"], 1), pico=pico - base if pico is not None else None, ram=max(0, ram0 - ram_min))
    if p in prestamos:
        prestamos.remove(p)
    _anotar_vivo(None)
    tarjeta_estado["ultimo"] = (p["tipo"], time.time())
    _anotar_si_sigue(p["tipo"], False)                     # si llega otro enseguida, api_tarjeta_pedir lo corrige
    if p["codigo"] == 0:                                   # uno que fallo no dice cuanto ocupa
        _aprender(p)
    # en la misma bitacora que los pedidos (parte 21): el nombre del script, nunca sus argumentos
    script = p["tipo"].split(" ")[0]
    guardar_fila({"inicio": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(p["pedido"])), "fecha": time.strftime("%Y-%m-%d"), "hora": ahora(),
                  "clase": p["clase"], "pide": f"trabajo: {script}", "trabajo": script, "modo": ajustes_trabajos()["modo"],
                  "cola": round(p["desde"] - p["pedido"], 1), "duro": p["seg"], "total": round(time.time() - p["pedido"], 1), "vramMiB": p["pico"],
                  "ramMiB": p["ram"], "alLado": p["alLado"], "sigueDeOtro": p["sigueDeOtro"], "codigo": p["codigo"]})


async def _vaciar_comfy(hace_falta: int) -> None:
    """Saca los modelos de ComfyUI de la tarjeta. Se quedan en la RAM (el proximo trabajo parte antes) solo si le alcanza al de texto."""
    if not await asyncio.to_thread(puerto_abierto, PUERTO_COMFY):
        return
    with contextlib.suppress(Exception):
        async with httpx.AsyncClient(timeout=30) as cli:
            await cli.post(f"http://127.0.0.1:{PUERTO_COMFY}/free", json={"unload_models": True, "free_memory": False})
            await asyncio.sleep(1)
            if ajustes_trabajos()["modo"] == "simple" or _ram_libre() < hace_falta + MARGEN_RAM:
                await cli.post(f"http://127.0.0.1:{PUERTO_COMFY}/free", json={"unload_models": True, "free_memory": True})


async def _esperar_ram(hace_falta: int, limite: float = 120) -> None:
    """Un programa que termina tarda en devolver su RAM. Cargar antes de tiempo deja al modelo con partes en el disco."""
    fin = time.time() + limite
    while hace_falta and _ram_libre() < hace_falta and time.time() < fin:
        await asyncio.sleep(1)
    if hace_falta and _ram_libre() < hace_falta:
        gestor.evento(f"Vuelve el modelo con menos RAM libre que antes ({_ram_libre() / 1024:.1f} GB): puede ir mas lento")


def _colchon(tipo: str) -> float:
    sigue = (leer_json(TARJETA_MEDIDO, {}).get(tipo.split(" ")[0]) or {}).get("sigue") or []
    return 0 if len(sigue) == 3 and not any(sigue) else float(ajustes_trabajos()["colchon"])


async def _siguiente_trabajo(p: dict) -> dict | None:
    """El trabajo que sigue dentro del mismo prestamo, o None si le toca al chat o no hay mas. Un programa que lanza varios de a uno
    tarda unos segundos entre uno y otro: con nadie esperando, el modelo no vuelve antes de eso."""
    if ajustes_trabajos()["modo"] == "simple":
        return None
    fin = time.time() + (10 if p["quedan"] else _colchon(p["tipo"]))
    while True:
        cola = gestor.turno.cola
        if prestamos:
            if cola and not sigue_el_trabajo(prestamos[0], time.time() - min(x[2] for x in cola)):
                prestamos[0]["cedio"] = True
                return None
            return prestamos[0]
        if time.time() >= fin or cola and not p["quedan"]:
            return None
        await asyncio.sleep(0.5)


async def _dejar_conversar() -> None:
    """Un trabajo que le dio el paso al chat espera una pausa: un agente manda un pedido tras otro, y volver a sacar el modelo entre
    cada uno costaria una recarga por paso. Maximo 5 minutos."""
    fin, quieto = time.time() + 300, 0
    while quieto < 10 and time.time() < fin:
        await asyncio.sleep(1)
        ocupado = gestor.turno.ocupado or gestor.turno.cola or gestor.estado == "cargando" or time.time() - gestor.ultimo_uso < 5
        quieto = 0 if ocupado else quieto + 1


async def atender_trabajos() -> None:
    while prestamos:
        p = prestamos[0]
        if cabe_al_lado(p):
            p["alLado"] = True
            await _correr_prestamo(p)
            continue
        if p["cedio"]:
            await _dejar_conversar()
        await gestor.turno.tomar(f"trabajo {p['nombre']}")
        previo, hace_falta = None, 0
        try:
            if p not in prestamos:                         # se arrepintio mientras esperaba
                continue
            previo = gestor.modelo
            if previo:
                gestor.evento(f"{p['nombre']}: descargo {previo['nombre']}")
                ram = _ram_libre()
                await gestor.descargar()
                await asyncio.sleep(1)
                hace_falta = _ram_para(previo, max(0, _ram_libre() - ram))
            while p:
                await _correr_prestamo(p)
                p = await _siguiente_trabajo(p)
                if p:
                    p["sigueDeOtro"] = True
            await _vaciar_comfy(hace_falta)
            await _esperar_ram(hace_falta)
            tarjeta_estado["tras"] = ajustes_trabajos()["modo"]
        finally:
            otros = bool(gestor.turno.cola)                # el que espera carga el modelo que pide
            gestor.turno.soltar()
        if previo and not otros:
            await api_cargar_interno(previo)


def _atender() -> None:
    t = tarjeta_estado["tarea"]
    if t is None or t.done():
        tarjeta_estado["tarea"] = asyncio.create_task(atender_trabajos())


def _solo_este_pc(request: Request) -> bool:
    return bool(request.client) and request.client.host in ("127.0.0.1", "::1", "localhost", "testclient")


@app.post("/api/tarjeta/pedir")
async def api_tarjeta_pedir(request: Request):
    """Pide la tarjeta, o pregunta si ya le toca (mismo id). pid: el trabajo, si ya corre. pidCola: el programa que lo va a lanzar."""
    d = await request.json()
    if not _solo_este_pc(request):
        return JSONResponse({"error": "solo desde este PC"}, status_code=403)
    if not d.get("id") or not (_vive(d.get("pid")) or _vive(d.get("pidCola"))):
        return JSONResponse({"error": "faltan id y el proceso que la pide"}, status_code=400)
    p = next((x for x in prestamos if x["id"] == str(d["id"])[:80]), None)
    if p is None:
        p = _nuevo_prestamo(d)
        tipo, fin = tarjeta_estado["ultimo"]
        if tipo and time.time() - fin < 40:
            _anotar_si_sigue(tipo, True, corregir=True)
        tarjeta_estado["ultimo"] = ("", 0.0)
        prestamos.append(p)
        _atender()
    elif d.get("pid"):
        p["pid"] = int(d["pid"])
        if p["estado"] == "tuya":
            _anotar_vivo(p)
    return {"tuya": p["estado"] == "tuya", "alLado": p["alLado"], "delante": prestamos.index(p), "espera": gestor.turno.motivo}


@app.post("/api/tarjeta/devolver")
async def api_tarjeta_devolver(request: Request):
    """El trabajo termino (codigo) o ya no se va a correr. quedan: cuantos mas tiene en su cola ese programa."""
    d = await request.json()
    p = next((x for x in prestamos if x["id"] == str(d.get("id") or "")[:80]), None)
    if p is None or not _solo_este_pc(request):
        return {"ok": False}
    p["codigo"] = d.get("codigo")
    p["quedan"] = int(d.get("quedan") or 0)
    if p["estado"] == "espera":
        prestamos.remove(p)
    p["estado"] = "devuelta"
    return {"ok": True}


@app.get("/api/tarjeta")
async def api_tarjeta():
    return {"prestamo": prestamo_visible(), "medido": {t: medido(t) for t in leer_json(TARJETA_MEDIDO, {}) if t != "modelos" and medido(t)}, **ajustes_trabajos()}


_asegurar_sin_trabajos = Gestor.asegurar


async def _asegurar_con_trabajos(self, m: dict) -> None:
    """Con un trabajo corriendo al lado, cambiar a OTRO modelo espera a que termine: le mediria mal la tarjeta y podrian caerse los dos."""
    while prestamos and prestamos[0]["alLado"] and prestamos[0]["estado"] == "tuya" and not (self.modelo and self.modelo["id"] == m["id"]):
        await asyncio.sleep(0.5)
    await _asegurar_sin_trabajos(self, m)


Gestor.asegurar = _asegurar_con_trabajos

_fila_traza_sin_trabajos = fila_traza


def fila_traza(reg: dict, t: dict) -> dict:                # noqa: F811  (marca el primer pedido despues de un trabajo)
    fila = _fila_traza_sin_trabajos(reg, t)
    if tarjeta_estado["tras"] and fila.get("primerToken") is not None:
        fila["trasTrabajo"], tarjeta_estado["tras"] = tarjeta_estado["tras"], ""
    return fila


_al_iniciar_sin_prestamo = al_iniciar


async def al_iniciar():                                    # noqa: F811  (recupera el prestamo que estaba en curso)
    await _al_iniciar_sin_prestamo()
    d = leer_json(TARJETA_VIVO, {})
    if d.get("id") and await asyncio.to_thread(_vive, d.get("pid")):
        prestamos.append(_nuevo_prestamo(d))
        _atender()
