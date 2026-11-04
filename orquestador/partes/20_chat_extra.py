"""Parte de orquestador.py: chat propio, regenerar y editar mensajes, y adjuntos (subir imagenes, texto, audio y video).

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.
Antes estaba al final de la parte 14 (se separo para dejarle lugar al chat)."""


@app.post("/api/chats/{cid}/regenerar")
async def api_chat_regenerar(cid: str):
    """Quita la ultima respuesta (desde el ultimo mensaje del usuario) y responde de nuevo."""
    gen = GENERACIONES.get(cid)
    if gen and not gen.terminada:
        return JSONResponse({"error": "todavia estoy respondiendo"}, status_code=409)
    filas = chat_mensajes(cid)
    ultimo = max((f["id"] for f in filas if f["rol"] == "user"), default=None)
    if ultimo is None:
        return JSONResponse({"error": "no hay nada que regenerar"}, status_code=400)
    with _db() as con:
        con.execute("DELETE FROM mensajes WHERE chat=? AND id>?", (cid, ultimo))
    gen = GENERACIONES[cid] = Generacion(cid)
    gen.tarea = asyncio.create_task(responder(gen, cid))
    return _respuesta_sse(gen, 0)


@app.post("/api/chats/{cid}/editar")
async def api_chat_editar(cid: str, request: Request):
    """Cambia un mensaje del usuario y responde de nuevo desde ahi (lo que venia despues se reemplaza)."""
    d = await request.json()
    try:
        mid, texto = int(d.get("id") or 0), str(d.get("texto") or "").strip()
    except (TypeError, ValueError):
        return JSONResponse({"error": "id de mensaje invalido"}, status_code=400)
    gen = GENERACIONES.get(cid)
    if gen and not gen.terminada:
        return JSONResponse({"error": "todavia estoy respondiendo"}, status_code=409)
    with _db() as con:
        f = con.execute("SELECT rol FROM mensajes WHERE chat=? AND id=?", (cid, mid)).fetchone()
        if not f or f["rol"] != "user" or not texto:
            return JSONResponse({"error": "solo se pueden editar mensajes tuyos"}, status_code=400)
        con.execute("UPDATE mensajes SET contenido=? WHERE id=?", (texto, mid))
        con.execute("DELETE FROM mensajes WHERE chat=? AND id>?", (cid, mid))
    gen = GENERACIONES[cid] = Generacion(cid)
    gen.tarea = asyncio.create_task(responder(gen, cid))
    return _respuesta_sse(gen, 0)


@app.post("/api/chat-adjuntos")
async def api_chat_subir(request: Request):
    """Sube un adjunto (base64). Imagenes quedan en mediosDir/subidas; texto se devuelve para pegarlo al mensaje."""
    d = await request.json()
    nombre = re.sub(r"[^\w.\-]+", "_", Path(str(d.get("nombre") or "archivo")).name)
    nombre = re.sub(r"\.{2,}", ".", nombre).strip("._")[:80] or "archivo"
    try:
        datos = base64.b64decode(str(d.get("datos") or "").split(",", 1)[-1])
    except Exception:
        return JSONResponse({"error": "no pude leer el archivo"}, status_code=400)
    ext = Path(nombre).suffix.lower()
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        carpeta = carpeta_ia("mediosDir", "medios") / "subidas"
        carpeta.mkdir(parents=True, exist_ok=True)
        archivo = f"{time.strftime('%Y%m%d-%H%M%S')}_{uuid.uuid4().hex[:6]}_{nombre}"
        (carpeta / archivo).write_bytes(datos)
        return {"tipo": "imagen", "nombre": nombre, "archivo": archivo, "url": f"/api/chat-adjuntos/{archivo}"}
    if len(datos) > 2_000_000:
        return JSONResponse({"error": "archivo muy grande para pegarlo al chat (max 2 MB de texto)"}, status_code=400)
    return {"tipo": "texto", "nombre": nombre, "texto": datos.decode("utf-8", "replace")}


@app.post("/api/chat-adjuntos-medio")
async def api_chat_adjunto_medio(request: Request, nombre: str = "archivo"):
    """Audio o video para el chat (cuerpo crudo: pueden pesar cientos de MB). Queda donde lo buscan las acciones de medios."""
    nombre = re.sub(r"[^\w.\-]+", "_", Path(nombre).name)[-80:].strip("._") or "archivo"
    ext = Path(nombre).suffix.lower()
    tipo = "video" if ext in medios.EXT_VIDEO else "audio" if ext in medios.EXT_AUDIO else ""
    if not tipo:
        return JSONResponse({"error": f"no es audio ni video ({ext or 'sin extension'})"}, status_code=400)
    carpeta = carpeta_ia("mediosDir", "medios") / "_subidos"
    carpeta.mkdir(parents=True, exist_ok=True)
    archivo = f"{uuid.uuid4().hex[:6]}_{nombre}"
    with open(carpeta / archivo, "wb") as fh:
        async for trozo in request.stream():
            fh.write(trozo)
    return {"tipo": tipo, "nombre": nombre, "archivo": archivo, "url": f"/medios/archivo/{archivo}"}


@app.get("/api/chat-adjuntos/{archivo}")
async def api_chat_archivo(archivo: str):
    f = carpeta_ia("mediosDir", "medios") / "subidas" / Path(archivo).name
    return FileResponse(f) if f.is_file() else JSONResponse({"error": "no existe"}, status_code=404)
