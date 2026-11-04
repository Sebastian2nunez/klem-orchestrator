"""Parte de orquestador.py: serie de tomas. Una historia en varias tomas: hace un borrador de cada una, eliges o rehaces,
y al terminar remasteriza todas y las une en un video. Usa la misma cola de video del Estudio (parte 09).

Para que el personaje no cambie: `personaje` y `estilo` se repiten con las mismas palabras en cada toma y, si hay imagen, es
el primer cuadro de cada toma. Estado en registros/series.json. Si el orquestador se reinicia, la serie queda interrumpida
y se sigue con un boton: no vuelve a ocupar la tarjeta sola al arrancar.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

SERIES_MAX_TOMAS = 12
_series_vivas: dict = {}


def _series_archivo() -> Path:
    return LOGDIR / "series.json"


def leer_series() -> dict:
    return leer_json(_series_archivo(), {})


def guardar_serie(s: dict) -> None:
    todas = leer_series()
    todas[s["id"]] = s
    escribir_json(_series_archivo(), todas)


def prompt_toma(s: dict, toma: dict) -> str:
    return " ".join(x.strip().rstrip(".") + "." for x in (s.get("estilo"), s.get("personaje"), toma["texto"]) if str(x or "").strip())


def crear_serie(titulo: str, tomas: list[str], estilo: str = "", personaje: str = "", segundos: float = 5,
                calidad: str = "normal", imagen: bytes = b"") -> dict:
    tomas = [str(t).strip() for t in tomas if str(t).strip()]
    if not tomas or len(tomas) > SERIES_MAX_TOMAS:
        raise ValueError(f"una serie lleva de 1 a {SERIES_MAX_TOMAS} tomas")
    if any(len(t.split()) < 3 for t in tomas):
        raise ValueError("cada toma necesita una descripcion real (al menos 3 palabras)")
    sid = uuid.uuid4().hex[:8]
    s = {"id": sid, "titulo": titulo[:120] or "Serie", "estilo": estilo, "personaje": personaje, "creado": ahora(),
         "segundos": max(2.0, min(float(segundos or 5), 15.0)), "calidad": calidad if calidad in ("normal", "alta") else "normal",
         "estado": "borradores", "final": None, "mensaje": "", "imagen": "",
         "tomas": [{"texto": t, "estado": "pendiente", "borrador": "", "remaster": "", "url": "", "mensaje": ""} for t in tomas]}
    if imagen:
        carpeta = carpeta_ia("mediosDir", "medios") / "series"
        carpeta.mkdir(parents=True, exist_ok=True)
        (carpeta / f"{sid}.png").write_bytes(imagen)
        s["imagen"] = f"{sid}.png"
    guardar_serie(s)
    return s


async def _pedir_video(cuerpo: dict) -> dict:
    """Pide un video al Estudio y espera. Devuelve el trabajo terminado."""
    url = f"http://127.0.0.1:{PUERTO}"
    async with httpx.AsyncClient(timeout=60) as cli:
        r = await cli.post(f"{url}/api/estudio/video", json={"motor": "h3", **cuerpo})
        r.raise_for_status()
        tid = r.json()["trabajo"]["id"]
        limite = time.time() + 2 * 3600
        while time.time() < limite:
            await asyncio.sleep(8)
            t = (await cli.get(f"{url}/api/estudio/trabajo/{tid}")).json()
            if t.get("estado") in ("listo", "error", "detenido"):
                return t
    raise TimeoutError("paso de 2 horas")


def _imagen_b64(s: dict) -> str:
    f = carpeta_ia("mediosDir", "medios") / "series" / str(s.get("imagen") or "?")
    return base64.b64encode(f.read_bytes()).decode() if s.get("imagen") and f.is_file() else ""


def _ruta_salida(url: str) -> Path:
    from urllib.parse import parse_qs, urlparse
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    return carpeta_ia("freevideoDir", "FreeVideo") / "ComfyUI" / "output" / q.get("subfolder", "") / q["filename"]


def unir_tomas(rutas: list[Path], destino: Path) -> None:
    ff = ffmpeg_exe()
    if not ff:
        raise RuntimeError("falta ffmpeg")
    entradas = [x for r in rutas for x in ("-i", str(r))]
    for audio in (True, False):      # si alguna toma no trae audio, se une sin audio en vez de fallar
        pads = "".join(f"[{i}:v:0]" + (f"[{i}:a:0]" if audio else "") for i in range(len(rutas)))
        filtro = f"{pads}concat=n={len(rutas)}:v=1:a={1 if audio else 0}[v]" + ("[a]" if audio else "")
        r = subprocess.run([ff, "-y", "-loglevel", "error", *entradas, "-filter_complex", filtro, "-map", "[v]",
                            *(["-map", "[a]", "-c:a", "aac"] if audio else []), "-c:v", "libx264", "-crf", "16", "-preset", "medium",
                            str(destino)], capture_output=True, text=True)
        if r.returncode == 0 and destino.exists():
            return
    raise RuntimeError(f"no pude unir las tomas: {r.stderr[-300:]}")


async def trabajar_serie(sid: str) -> None:
    """Hace lo que falte: los borradores pendientes o, si se pidio terminar, remasterizar y unir."""
    s = leer_series()[sid]
    try:
        if s["estado"] == "borradores":
            for i, t in enumerate(s["tomas"]):
                if t["estado"] != "pendiente":
                    continue
                t.update(estado="trabajando", mensaje="")
                s["mensaje"] = f"borrador {i + 1} de {len(s['tomas'])}"
                guardar_serie(s)
                cuerpo = {"prompt": prompt_toma(s, t), "segundos": s["segundos"], "calidad": s["calidad"], "borrador": True}
                img = await asyncio.to_thread(_imagen_b64, s)
                if img:
                    cuerpo["imagen_b64"] = img
                r = await _pedir_video(cuerpo)
                if r.get("estado") == "listo" and r.get("archivos"):
                    t.update(estado="borrador", borrador=r["archivos"][0]["url"], remaster=r["archivos"][0].get("remaster", ""))
                else:
                    t.update(estado="error", mensaje=str(r.get("mensaje"))[:300])
                guardar_serie(s)
            s["estado"], s["mensaje"] = "eligiendo", "Revisa los borradores: rehaz los que no te gusten y termina la serie"
            guardar_serie(s)
            await avisos.avisar("Borradores listos", f"{s['titulo'][:60]}: elige en el Estudio", clave=f"serie-{sid}")
        elif s["estado"] == "remasterizando":
            for i, t in enumerate(s["tomas"]):
                if t["estado"] != "borrador":
                    continue
                t["estado"] = "refinando"
                s["mensaje"] = f"remasterizando {i + 1} de {len(s['tomas'])}"
                guardar_serie(s)
                r = await _pedir_video({"prompt": prompt_toma(s, t), "segundos": s["segundos"], "remasterizar": t["remaster"]})
                if r.get("estado") == "listo" and r.get("archivos"):
                    t.update(estado="lista", url=r["archivos"][0]["url"])
                else:
                    t.update(estado="borrador", mensaje=str(r.get("mensaje"))[:300])
                    raise RuntimeError(f"la toma {i + 1} fallo: {t['mensaje']}")
                guardar_serie(s)
            s["mensaje"] = "uniendo las tomas"
            guardar_serie(s)
            carpeta = carpeta_ia("mediosDir", "medios")
            await asyncio.to_thread(unir_tomas, [_ruta_salida(t["url"]) for t in s["tomas"]], carpeta / f"serie_{sid}.mp4")
            s.update(estado="lista", final=f"/medios/archivo/serie_{sid}.mp4", mensaje="")
            guardar_serie(s)
            await avisos.avisar("Serie terminada", s["titulo"][:80], clave=f"serie-fin-{sid}")
    except Exception as e:
        s["mensaje"] = f"Se detuvo: {e}"[:400]
        s["interrumpida"] = True
        guardar_serie(s)
        gestor.evento(f"Serie {s['titulo'][:40]}: {s['mensaje']}"[:200])


def lanzar_serie(sid: str) -> bool:
    actual = _series_vivas.get(sid)
    if actual and not actual.done():
        return False
    s = leer_series()[sid]
    s.pop("interrumpida", None)
    for t in s["tomas"]:
        if t["estado"] == "trabajando":
            t["estado"] = "pendiente"
        elif t["estado"] == "refinando":
            t["estado"] = "borrador"
    guardar_serie(s)
    _series_vivas[sid] = _en_fondo(trabajar_serie(sid))
    return True


def _serie_para_app(s: dict) -> dict:
    viva = _series_vivas.get(s["id"])
    trabajando = bool(viva and not viva.done())
    # tras reiniciar no hay tarea viva ni marca de error: sin esto la serie quedaba sin el boton Seguir
    cortada = s.get("interrumpida") or (not trabajando and s["estado"] in ("borradores", "remasterizando"))
    return {**s, "trabajando": trabajando, "interrumpida": bool(cortada)}


@app.get("/api/series")
async def api_series():
    todas = [x for x in leer_series().values() if not x.get("oculta")]
    return {"series": [_serie_para_app(x) for x in reversed(todas)][:20]}


@app.post("/api/series")
async def api_serie_nueva(request: Request):
    d = await request.json()
    tomas = d.get("tomas") or []
    if isinstance(tomas, str):
        tomas = tomas.splitlines()
    try:
        img = base64.b64decode(str(d.get("imagen_b64") or "").split(",", 1)[-1]) if d.get("imagen_b64") else b""
        s = await asyncio.to_thread(crear_serie, str(d.get("titulo") or ""), tomas, str(d.get("estilo") or ""),
                                    str(d.get("personaje") or ""), float(d.get("segundos") or 5), str(d.get("calidad") or "normal"), img)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    lanzar_serie(s["id"])
    return {"ok": True, "serie": s}


@app.post("/api/series/{sid}/{accion}")
async def api_serie_accion(sid: str, accion: str, toma: int = -1):
    s = leer_series().get(sid)
    if not s:
        return JSONResponse({"error": "no existe"}, status_code=404)
    viva = _series_vivas.get(sid)
    if viva and not viva.done():                 # tambien "quitar": la tarea guardaria su copia encima y volveria a aparecer
        return JSONResponse({"error": "espera a que termine lo que esta haciendo"}, status_code=409)
    if accion == "quitar":                       # la saca de la lista; los videos quedan en la galeria
        s["oculta"] = True
        guardar_serie(s)
        return {"ok": True}
    if accion == "rehacer":
        if not 0 <= toma < len(s["tomas"]) or s["estado"] not in ("eligiendo", "borradores"):
            return JSONResponse({"error": "esa toma no se puede rehacer ahora"}, status_code=400)
        s["tomas"][toma].update(estado="pendiente", borrador="", remaster="", mensaje="")
        s["estado"] = "borradores"
    elif accion == "terminar":
        malas = [i + 1 for i, t in enumerate(s["tomas"]) if t["estado"] not in ("borrador", "lista")]
        if malas:
            return JSONResponse({"error": f"faltan borradores buenos en las tomas {malas}"}, status_code=400)
        s["estado"] = "remasterizando"
    elif accion != "seguir":
        return JSONResponse({"error": "accion desconocida"}, status_code=400)
    guardar_serie(s)
    lanzar_serie(sid)
    return {"ok": True}


ESQ_SERIE = _esq(
    "serie_de_tomas", "Hace un video de varias tomas: primero borradores que el usuario revisa en Estudio > Serie de tomas; "
    "despues se remasterizan y se unen. Usala para historias de mas de una toma; lee antes la skill prompts-videos. "
    "No espera a que termine.",
    {"titulo": _S, "tomas": {"type": "string", "description": "una toma por linea, en ingles: la accion y la camara de esa toma"},
     "estilo": {"type": "string", "description": "estilo comun a todas, en ingles"},
     "personaje": {"type": "string", "description": "aspecto fijo del personaje, en ingles; se repite en cada toma"},
     "segundos": {"type": "integer", "description": "duracion de cada toma"},
     "desde_imagen": {"type": "boolean", "description": "usar la ultima imagen del chat como primer cuadro de cada toma"}},
    ["titulo", "tomas"])
HERRAMIENTAS_SIN_CODIGO.add("serie_de_tomas")
_esquemas_chat_sin_serie = esquemas_chat
_grupo_de_sin_serie = _grupo_de
_ejecutar_herramienta_sin_serie = ejecutar_herramienta_chat


def esquemas_chat(chat: dict) -> list:                # noqa: F811
    esq = _esquemas_chat_sin_serie(chat)
    return esq + [ESQ_SERIE] if "video" in (chat.get("herramientas") or []) else esq


def _grupo_de(nombre: str) -> str:                    # noqa: F811
    return "video" if nombre == "serie_de_tomas" else _grupo_de_sin_serie(nombre)


async def ejecutar_herramienta_chat(ctx, nombre: str, a: dict) -> tuple[str, list]:    # noqa: F811
    if nombre != "serie_de_tomas":
        return await _ejecutar_herramienta_sin_serie(ctx, nombre, a)
    img = b""
    if a.get("desde_imagen"):
        ruta = ultima_imagen_chat(chat_mensajes(ctx.chat["id"]))
        if not ruta:
            return SIN_IMAGEN, []
        img = ruta.read_bytes()
    tomas = a.get("tomas") or ""                 # a veces el modelo manda una lista aunque se le pida texto
    try:
        s = await asyncio.to_thread(crear_serie, str(a.get("titulo") or ""), tomas if isinstance(tomas, list) else str(tomas).splitlines(),
                                    str(a.get("estilo") or ""), str(a.get("personaje") or ""), float(a.get("segundos") or 5), "normal", img)
    except ValueError as e:
        return f"Error: {e}", []
    lanzar_serie(s["id"])
    return (f"Empezo la serie con {len(s['tomas'])} tomas. Todavia no hay video: los borradores salen de a uno y se revisan en "
            "Estudio > Serie de tomas."), []
