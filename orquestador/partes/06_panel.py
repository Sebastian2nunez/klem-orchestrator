"""Parte de orquestador.py: API del panel y de la app, modo IA, puerta a ComfyUI.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

# ---------------------------------------------------------------- API del panel
@app.get("/")
async def raiz(request: Request):
    """La direccion principal abre la app (asi el celular entra directo); el panel de sistema vive en /panel."""
    if request.query_params.get("panel"):
        return FileResponse(AQUI / "panel.html", headers={"Cache-Control": "no-cache"})
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/app")


@app.get("/panel")
async def panel():
    return FileResponse(AQUI / "panel.html", headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest")
async def pwa_manifest():
    return FileResponse(AQUI / "manifest.webmanifest", media_type="application/manifest+json",
                        headers={"Cache-Control": "no-cache"})


@app.get("/sw.js")
async def pwa_sw():
    return FileResponse(AQUI / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


TIPOS_WEB = {".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2"}


@app.get("/web/{archivo}")
async def archivos_web(archivo: str):
    """Estilos y scripts de la app (orquestador/web). Solo nombres simples con extension conocida."""
    f = AQUI / "web" / Path(archivo).name
    tipo = TIPOS_WEB.get(f.suffix.lower())
    if not tipo or not f.is_file():
        return JSONResponse({"error": "no existe"}, status_code=404)
    return FileResponse(f, media_type=tipo, headers={"Cache-Control": "no-cache"})


@app.get("/icono-{n}.png")
async def pwa_icono(n: str):
    f = AQUI / f"icono-{n}.png"
    return FileResponse(f) if n in ("192", "512") and f.exists() else JSONResponse({"error": "no"}, status_code=404)


@app.post("/api/pc")
async def api_pc(request: Request):
    """Apagar el PC con 60 s de margen (se puede cancelar) o cancelar el apagado."""
    d = await request.json()
    if d.get("accion") == "apagar":
        texto = "Klem Orchestrator: el PC se apaga en 1 minuto"
        await asyncio.to_thread(subprocess.run, ["shutdown", "/s", "/t", "60", "/c", texto] if WINDOWS else
                                ["shutdown", "-h", "+1", texto], check=False)
        gestor.evento("Apagado del PC en 60 s (pedido desde la app)")
        return {"ok": True, "mensaje": "El PC se apaga en 60 segundos"}
    if d.get("accion") == "cancelar":
        await asyncio.to_thread(subprocess.run, ["shutdown", "/a" if WINDOWS else "-c"], check=False)
        gestor.evento("Apagado del PC cancelado")
        return {"ok": True, "mensaje": "Apagado cancelado"}
    return JSONResponse({"error": "accion desconocida"}, status_code=400)


@app.get("/app")
async def app_unificada():
    return FileResponse(AQUI / "app.html", headers={"Cache-Control": "no-cache"})


def abrir_app() -> None:
    """Abre la app (chat + imagenes + sistema) en una ventana propia, sin barra de navegador (Brave/Chromium/Chrome
    en modo app); si no encuentra ninguno, abre el navegador normal. Sin escritorio no hace nada."""
    url = f"http://localhost:{PUERTO}/app"
    if WINDOWS:
        if not plataforma.hay_sesion_grafica():
            return
        exe = next((e for e in map(plataforma.buscar_programa, ("brave", "chrome", "msedge")) if e), "")
        if exe:                      # perfil propio: ventana aparte, sin las extensiones ni las pestanas de siempre
            popen_libre([exe, f"--app=http://127.0.0.1:{PUERTO}/app", "--window-size=1500,950",
                         f"--user-data-dir={plataforma.carpeta_config() / 'app'}", "--no-first-run",
                         "--disable-gpu", "--disable-gpu-compositing"],              # la tarjeta es para el modelo
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            plataforma.abrir(f"http://127.0.0.1:{PUERTO}/app")
        return
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return                       # sin escritorio (modo servidor): se usa desde el navegador o el celular
    perfil = HOME / ".config" / "klem-app"
    for exe in ("brave-browser", "brave", "chromium", "chromium-browser", "google-chrome", "microsoft-edge"):
        if shutil.which(exe):
            popen_libre([exe, f"--app={url}", f"--user-data-dir={perfil}", "--window-size=1500,950",
                         "--disable-gpu", "--disable-gpu-compositing"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
    if shutil.which("xdg-open"):
        popen_libre(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


@app.get("/api/estado")
async def api_estado():
    try:
        registrar_trabajos_listos()
    except Exception:
        pass
    nombres_p = {"openwebui": PUERTO_WEBUI, "comfyui": PUERTO_COMFY, "loralab": PUERTO_LORALAB,
                 "freevideo": PUERTO_FREEVIDEO, "voz": PUERTO_VOZ, "habla": PUERTO_HABLA}
    v, r, *abiertos = await asyncio.gather(asyncio.to_thread(leer_vram), asyncio.to_thread(leer_ram),
                                           *[asyncio.to_thread(puerto_abierto, p) for p in nombres_p.values()])
    servicios_abiertos = dict(zip(nombres_p, abiertos))
    if "oido_activo" in globals():                    # control por voz (parte 19): servicio de systemd, sin puerto
        servicios_abiertos["oido"] = await asyncio.to_thread(oido_activo)
    m = gestor.modelo
    cfg = leer_config()
    roles_de = [rol for rol, mid in cfg["roles"].items() if m and mid == m["id"]]
    return {
        "modelo": {"id": m["id"], "nombre": m["nombre"], "roles": roles_de,
                   "ngram": ngram_activo(m, leer_config()["ajustes"].get(m["id"], {})),
                   "puedeNgram": not strata.externo(m)} if m else None,
        "estado": gestor.estado, "detalle": gestor.detalle,
        "segundos": int(time.time() - gestor.desde) if gestor.desde and gestor.estado in ("listo", "cargando") else 0,
        "esperando": gestor.esperando, "actual": gestor.actual, "trabajo": prestamo_visible(),
        "vram": v, "ram": r,
        "servicios": servicios_abiertos,
        "estudio": [dict(t, nucleo=None) for t in estudio_trabajos[:12]],
        "actividad": list(gestor.actividad)[:15], "eventos": list(gestor.eventos)[:15],
        "autopiloto": autopiloto.info(), "contexto": gestor.contexto, "sistema": plataforma.SECCION,
        "modo": modo_estado.get("modo", "normal"), "liberado": modo_estado.get("liberado", 0),
        "avisosConfig": AVISOS_CONFIG, "aprobaciones": [x for x in avisos.APROBACIONES.values() if x["estado"] == "pendiente"],
    }


@app.get("/api/autopiloto")
async def api_autopiloto_estado():
    return autopiloto.info()


@app.post("/api/autopiloto/iniciar")
async def api_autopiloto_iniciar(request: Request):
    d = await request.json()
    r = autopiloto.iniciar(str(d.get("ruta") or "."), str(d.get("rol") or "constructor"), int(d.get("max_tareas") or 0))
    return {"ok": r == "ok", "mensaje": r if r != "ok" else "Autopiloto iniciado", "estado": autopiloto.info()}


@app.post("/api/autopiloto/detener")
async def api_autopiloto_detener():
    return {"mensaje": autopiloto.detener(), "estado": autopiloto.info()}


# ---------------------------------------------------------------- modelos nuevos (los agrega solo al abrir Sistema)
_deteccion = {"t": 0.0}


def buscar_mmproj(archivo: str) -> str:
    d = Path(archivo).parent
    if not d.exists():
        return ""
    todos = list(d.glob("*.gguf"))
    mm = [f for f in todos if "mmproj" in f.stem.lower()]
    base = Path(archivo).stem.lower()
    for f in mm:
        pre = re.split(r"(?i)-?mmproj", f.stem)[0].lower()
        if len(pre) >= 4 and base.startswith(pre):
            return str(f)
        mt = re.match(r"(?i)^mmproj[-_](.+?)(-(bf16|f16|f32|q8_0|q6_k|q4_k_m))?$", f.stem)
        if mt and len(mt.group(1)) >= 4 and base.startswith(mt.group(1).lower()):
            return str(f)
    mods = [f for f in todos if "mmproj" not in f.stem.lower() and not re.match(r"(?i)^mtp[-_]", f.stem)]
    if len(mm) == 1 and len(mods) == 1 and mm[0].stem.lower().startswith("mmproj"):
        return str(mm[0])
    return ""


def buscar_mtp(archivo: str) -> str:
    d = Path(archivo).parent
    base = _norm(Path(archivo).stem)
    for f in d.glob("mtp*.gguf") if d.exists() else []:
        clave = re.sub(r"(it|instruct)$", "", _norm(re.sub(r"(?i)^mtp[-_]", "", f.stem)))
        if len(clave) >= 6 and clave in base:
            return str(f)
    return ""


def gguf_expertos(f: Path) -> int:
    """Cuantos expertos dice la cabecera del GGUF (<arquitectura>.expert_count; 0 = no es MoE o no se pudo leer).
    Por el nombre ("-A3B") no basta: MiroThinker y otros MoE no lo dicen. Solo lee la cabecera, antes del tokenizador."""
    import struct
    tam = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
    try:
        with open(f, "rb") as h:
            if h.read(4) != b"GGUF":
                return 0
            h.read(4 + 8)                                    # version, cantidad de tensores
            (n,) = struct.unpack("<Q", h.read(8))
            for _ in range(min(n, 200)):
                (lk,) = struct.unpack("<Q", h.read(8))
                if lk > 4096:                                # cabecera rota o hostil: pediria leer exabytes
                    return 0
                clave = h.read(lk).decode("utf-8", "replace")
                if clave.startswith("tokenizer."):
                    return 0                                 # ya paso la parte del modelo
                (tipo,) = struct.unpack("<I", h.read(4))
                if clave.endswith(".expert_count") and tipo in (4, 5):
                    return struct.unpack("<I", h.read(4))[0]
                if tipo == 8:
                    (ls,) = struct.unpack("<Q", h.read(8))
                    h.seek(ls, 1)
                elif tipo == 9:
                    (ti,) = struct.unpack("<I", h.read(4))
                    (cant,) = struct.unpack("<Q", h.read(8))
                    if ti == 8:
                        for _ in range(cant):
                            (ls,) = struct.unpack("<Q", h.read(8))
                            h.seek(ls, 1)
                    else:
                        h.seek(tam.get(ti, 0) * cant, 1)
                else:
                    h.seek(tam.get(tipo, 0), 1)
    except (OSError, struct.error, OverflowError, MemoryError):
        pass
    return 0


def detectar_modelos(forzar: bool = False) -> list[str]:
    """Agrega solo los .gguf nuevos de las carpetas de modelos. Devuelve los nombres agregados."""
    if not forzar and time.time() - _deteccion["t"] < 20:
        return []
    _deteccion["t"] = time.time()
    datos = leer_json(MODFILE, {})
    modelos = datos.get("modelos", [])
    # modelos.json puede traer rutas viejas con letra de disco: se comparan ya traducidas
    conocidos = {str(ruta_os(m.get("archivo", ""))).lower() for m in modelos}
    nombres_conocidos = {Path(str(ruta_os(m.get("archivo", "")))).name.lower() for m in modelos}
    raiz_d = carpeta_ia("carpetaModelos", "modelos-llm")
    carpetas = [raiz_d] + ([x for x in raiz_d.rglob("*") if x.is_dir() and ".cache" not in x.parts] if raiz_d.exists() else []) \
        + [KLEM / "modelos"]
    nuevos, cambio = [], False
    vistos = set()
    for d in carpetas:
        if not d.exists():
            continue
        for f in d.glob("*.gguf"):
            n = f.stem
            real = str(f.resolve()).lower()
            if (re.search(r"(?i)mmproj", n) or re.match(r"(?i)^mtp[-_]", n) or re.search(r"-0000[2-9]-of-|-000[1-9][0-9]-of-", n)
                    or str(f).lower() in conocidos or real in vistos):
                continue
            # el mismo archivo visto por otra ruta (carpeta enlazada)
            if f.name.lower() in nombres_conocidos:
                continue
            vistos.add(real)
            gb = round(f.stat().st_size / 1e9, 1)
            moe = bool(re.search(r"(?i)-A\d+(\.\d+)?B|moe", n)) or gguf_expertos(f) > 1
            e = {"id": "auto-" + re.sub(r"[^a-z0-9.]+", "-", n.lower()).strip("-"), "nombre": n[:40], "archivo": str(f),
                 "piensa": piensa_segun_plantilla(f, not re.search(r"(?i)instruct|coder", n)), "binarioRapido": bool(re.search(r"(?i)PTQ1_0", n))}
            if moe:
                e.update(cpuMoe=99, hilos=6, ctxMax=32768, ctxMaxQ4=65536,
                         nota=f"Agregado solo ({gb} GB, MoE). Expertos en RAM: funciona, pero usa Optimizar para afinarlo.")
            else:
                e.update(ctxMax=20000, nota=f"Agregado solo ({gb} GB). " + ("Es mas grande que la tarjeta: va a ir lento."
                                                                           if gb > 6.5 else "Ajustes por defecto, sin probar."))
            modelos.append(e)
            nuevos.append(n)
            cambio = True
    for m in modelos:
        if strata.externo(m) or not m.get("archivo"):
            continue
        if not m.get("mmproj"):
            mp = buscar_mmproj(m["archivo"])
            if mp:
                m["mmproj"], cambio = mp, True
        if not m.get("mtp"):
            mt = buscar_mtp(m["archivo"])
            if mt:
                m["mtp"], cambio = mt, True
    if cambio:
        datos["modelos"] = modelos
        escribir_json(MODFILE, datos)
    return nuevos


@app.get("/api/config")
async def api_config():
    try:
        nuevos = await asyncio.to_thread(detectar_modelos)
        if nuevos:
            gestor.evento("Modelos nuevos agregados: " + ", ".join(nuevos) + " (usa Optimizar para afinarlos)")
    except Exception as e:
        gestor.evento(f"No pude revisar modelos nuevos: {e}")
    cfg = leer_config()
    modelos = []
    for m in leer_modelos():
        modelos.append({
            "id": m["id"], "nombre": m.get("nombre", m["id"]), "motor": m.get("motor", "llama"), "adoptado": bool(m.get("servidor")),
            "piensa": bool(m.get("piensa")), "moe": bool(m.get("cpuMoe")),
            "tieneVision": bool(m.get("mmproj")) or strata.ve(m), "tieneMtp": bool(m.get("mtp") or m.get("servidor")) or "mtp" in Path(str(m.get("archivo", ""))).name.lower(),
            "ctxMax": m.get("ctxMax"), "ctxMaxQ4": m.get("ctxMaxQ4"),
            "optimizado": m.get("optimizado", ""), "laboratorio": m.get("laboratorio", ""), "nota": m.get("nota", ""),
        })
    return {"roles": cfg["roles"], "descripcionRoles": DESCRIPCION_ROLES, "ajustes": cfg["ajustes"],
            "autoarranque": cfg["autoarranque"], "descargarTrasMinutos": cfg["descargarTrasMinutos"],
            "consultas": cfg["consultas"], "descripcionAuto": DESCRIPCION_AUTO,
            "modelos": modelos, "puerto": PUERTO}


@app.post("/api/config")
async def api_guardar(request: Request):
    nuevo = await request.json()
    cfg = leer_json(CONFIG, {})
    for clave in ("roles", "ajustes", "autoarranque", "descargarTrasMinutos", "consultas"):
        if clave in nuevo:
            cfg[clave] = nuevo[clave]
    escribir_json(CONFIG, cfg)
    gestor.evento("Ajustes guardados")
    return {"ok": True}


@app.post("/api/cargar")
async def api_cargar(request: Request):
    datos = await request.json()
    m = gestor.resolver(datos.get("modelo"))
    if not m:
        return JSONResponse({"error": "modelo desconocido"}, status_code=404)

    async def tarea():
        async with gestor.turno:
            try:
                await gestor.asegurar(m)
            except Exception:
                pass
    asyncio.create_task(tarea())
    return {"ok": True}


@app.post("/api/ngram")
async def api_ngram(request: Request):
    """Activa o desactiva la prediccion ngram del modelo cargado y lo recarga."""
    d = await request.json()
    m = gestor.modelo
    if not m:
        return JSONResponse({"error": "no hay modelo cargado"}, status_code=400)
    cfg = leer_json(CONFIG, {})
    aj = cfg.setdefault("ajustes", {}).setdefault(m["id"], {})
    aj["ngram"], aj["ngramManual"] = bool(d.get("activo")), True
    escribir_json(CONFIG, cfg)
    gestor.evento(f"Ngram {'activado' if d.get('activo') else 'desactivado'} para {m['nombre']}: recargando")
    return await api_recargar()


@app.post("/api/recargar")
async def api_recargar():
    """Vuelve a cargar el modelo actual con los ajustes nuevos."""
    m = gestor.modelo
    if not m:
        return {"ok": False}

    async def tarea():
        async with gestor.turno:
            await gestor.descargar()
            try:
                await gestor.asegurar(m)
            except Exception:
                pass
    asyncio.create_task(tarea())
    return {"ok": True}


# ---------------------------------------------------------------- puerta a ComfyUI (SillyTavern y otras apps)
# Las apps apuntan su "ComfyUI URL" a http://127.0.0.1:8080/comfy . Al pedir una imagen, el orquestador descarga el
# modelo de texto, retiene el turno mientras ComfyUI trabaja (asi ningun chat recarga el modelo encima) y al terminar
# libera ComfyUI y vuelve a cargar el modelo que estaba.
async def _vigilar_comfy(pid: str, previo: dict | None) -> None:
    gestor.turno.dueno()                     # el pedido HTTP ya termino: el turno lo suelta esta tarea
    base = f"http://127.0.0.1:{PUERTO_COMFY}"
    try:
        async with httpx.AsyncClient(timeout=15) as cli:
            fin = time.time() + 20 * 60
            while time.time() < fin:
                await asyncio.sleep(1.5)
                try:
                    h = (await cli.get(f"{base}/history/{pid}")).json().get(pid)
                except Exception:
                    continue
                if h and (h.get("outputs") or (h.get("status") or {}).get("completed")
                          or (h.get("status") or {}).get("status_str") == "error"):
                    break
                try:          # si nadie mas espera en la cola de ComfyUI y el trabajo desaparecio, terminar
                    q = (await cli.get(f"{base}/queue")).json()
                    if not h and not q.get("queue_running") and not q.get("queue_pending"):
                        break
                except Exception:
                    pass
            await asyncio.sleep(1)      # la app descarga la imagen justo despues
            try:
                await cli.post(f"{base}/free", json={"unload_models": True, "free_memory": False})
            except Exception:
                pass
            for _ in range(20):
                await asyncio.sleep(1)
                try:
                    dev = (await cli.get(f"{base}/system_stats", timeout=5)).json()["devices"][0]
                    if dev.get("torch_vram_total", 0) < 1.0e9:
                        break
                except Exception:
                    break
        gestor.evento("Imagen externa lista; ComfyUI libero la tarjeta")
        if previo:
            try:
                await gestor.asegurar(previo)
            except Exception:
                pass
    finally:
        gestor.turno.soltar()


@app.api_route("/comfy/{ruta:path}", methods=["GET", "POST"])
async def puerta_comfy(ruta: str, request: Request):
    base = f"http://127.0.0.1:{PUERTO_COMFY}"
    url = f"{base}/{ruta}" + (f"?{request.url.query}" if request.url.query else "")
    cuerpo = await request.body()
    cab = {k: v for k, v in request.headers.items() if k.lower() in ("content-type", "accept")}
    es_trabajo = request.method == "POST" and ruta.strip("/") == "prompt"
    previo = None
    if es_trabajo:
        if not puerto_abierto(PUERTO_COMFY):
            try:                         # ComfyUI se abre solo cuando se necesita (no ocupa RAM el resto del tiempo)
                await asegurar_comfy()
            except Exception as e:
                return JSONResponse({"error": f"ComfyUI no arranco: {e}"}, status_code=503)
        await gestor.turno.tomar("comfyui")
        previo = gestor.modelo
        try:
            if previo:
                gestor.evento(f"Imagen pedida por otra app: descargo {previo['nombre']}")
                await gestor.descargar()
        except Exception:
            pass
    try:
        async with httpx.AsyncClient(timeout=120) as cli:
            r = await cli.request(request.method, url, content=cuerpo, headers=cab)
    except Exception as e:
        if es_trabajo:
            gestor.turno.soltar()
        return JSONResponse({"error": f"ComfyUI no responde: {e}"}, status_code=502)
    if es_trabajo:
        pid = ""
        try:
            pid = r.json().get("prompt_id", "") if r.status_code == 200 else ""
        except Exception:
            pass
        if pid:
            asyncio.create_task(_vigilar_comfy(pid, previo))
        else:
            gestor.turno.soltar()
            if previo:
                asyncio.create_task(api_cargar_interno(previo))
    tipo = r.headers.get("content-type", "application/octet-stream")
    return Response(content=r.content, status_code=r.status_code, media_type=tipo.split(";")[0],
                    headers={"Cache-Control": "no-cache"})


async def api_cargar_interno(m: dict) -> None:
    async with gestor.turno:
        try:
            await gestor.asegurar(m)
        except Exception:
            pass


# ---------------------------------------------------------------- opciones simples (interruptores de la app)
OPCIONES = {   # clave en orquestador.json -> (valor por defecto, descripcion)
    "memoriaEntreCambios": (True, "Guardar la memoria del chat al cambiar a imagen/voz/video (no relee la conversacion)"),
    "pensamientoEnHistorial": (True, "Devolver el razonamiento en el historial: los modelos que piensan no releen el chat al volver (usa mas contexto)"),
    "ramInteligente": (True, "Dejar en RAM los modelos que mas usas y el que viene en la cola (cargan en segundos, no desde el disco)"),
    "convivirImagen": (True, "Si sobra VRAM (ej. Bonsai 9B + WAI), no descargar el modelo de texto para hacer imagenes"),
    "precalentar": (True, "Precalentar modelos con expertos en RAM al cargarlos"),
    "supervisor": (True, "Supervisor: consultar al revisor si un modelo repite el mismo error"),
    "contextoSistema": (True, "Contarle a cada modelo en que sistema esta (PC, rol, herramientas)"),
    "memoria": (True, "Memoria entre chats: la IA recuerda datos tuyos (los ves y borras en Chat > Memoria)"),
    "mantenerFreeVideo": (False, "Dejar FreeVideo abierto entre videos (mas rapido; ocupa RAM y algo de VRAM)"),
}


@app.get("/api/opciones")
async def api_opciones():
    cfg = leer_config()
    return [{"clave": k, "valor": bool(cfg.get(k, d)), "texto": t} for k, (d, t) in OPCIONES.items()]


@app.post("/api/opciones")
async def api_opciones_cambiar(request: Request):
    d = await request.json()
    clave = str(d.get("clave", ""))
    if clave not in OPCIONES:
        return JSONResponse({"error": "opcion desconocida"}, status_code=400)
    guardar_config({clave: bool(d.get("valor"))})
    gestor.evento(f"Opcion {clave}: {'si' if d.get('valor') else 'no'}")
    return {"ok": True}
