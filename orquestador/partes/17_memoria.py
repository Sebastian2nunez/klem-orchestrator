"""Parte de orquestador.py: Memoria entre chats. Datos duraderos sobre el usuario (nombre, proyectos, preferencias) que
el modelo guarda con la herramienta "recordar" y recibe en el sistema de cada chat propio. El usuario los ve, edita y
borra desde la app (boton Memoria en la lista de chats). Se apaga con la opcion "memoria" (Trabajos > Opciones).

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.
Vive en la misma base que los chats (orquestador/datos/chats.sqlite3), tabla "memoria"."""
MEMORIA_MAX_TEXTO = 300          # letras por recuerdo: una frase
MEMORIA_MAX_BLOQUE = 3000        # letras que se mandan al modelo (va en cada mensaje: corto)


def _db_memoria() -> sqlite3.Connection:
    con = _db()
    con.execute("CREATE TABLE IF NOT EXISTS memoria (id INTEGER PRIMARY KEY AUTOINCREMENT, texto TEXT NOT NULL, "
                "origen TEXT DEFAULT '', creado REAL, actualizado REAL)")
    return con


def memoria_activa() -> bool:
    return bool(leer_config().get("memoria", True))


def memoria_lista() -> list[dict]:
    with _db_memoria() as con:
        return [dict(f) for f in con.execute("SELECT * FROM memoria ORDER BY id")]


def _limpiar_recuerdo(texto: str) -> str:
    return " ".join(str(texto or "").split())[:MEMORIA_MAX_TEXTO]


def memoria_agregar(texto: str, origen: str = "") -> tuple[dict | None, str]:
    """Guarda un recuerdo. Devuelve (recuerdo, mensaje). Si ya existe uno igual (sin mirar mayusculas) no lo repite."""
    texto = _limpiar_recuerdo(texto)
    if not texto:
        return None, "Falta el texto."
    with _db_memoria() as con:
        igual = con.execute("SELECT * FROM memoria WHERE lower(texto) = lower(?)", (texto,)).fetchone()
        if igual:
            return dict(igual), f"Ya lo recordaba [{igual['id']}]."
        t = time.time()
        cur = con.execute("INSERT INTO memoria (texto, origen, creado, actualizado) VALUES (?,?,?,?)", (texto, origen, t, t))
        return dict(con.execute("SELECT * FROM memoria WHERE id=?", (cur.lastrowid,)).fetchone()), f"Guardado [{cur.lastrowid}]."


def memoria_cambiar(mid: int, texto: str) -> dict | None:
    texto = _limpiar_recuerdo(texto)
    with _db_memoria() as con:
        if not texto or not con.execute("SELECT 1 FROM memoria WHERE id=?", (mid,)).fetchone():
            return None
        con.execute("UPDATE memoria SET texto=?, actualizado=? WHERE id=?", (texto, time.time(), mid))
        return dict(con.execute("SELECT * FROM memoria WHERE id=?", (mid,)).fetchone())


def memoria_borrar(mid: int) -> bool:
    with _db_memoria() as con:
        return con.execute("DELETE FROM memoria WHERE id=?", (mid,)).rowcount > 0


def bloque_memoria() -> str:
    """Lo que se agrega al sistema de cada chat: los recuerdos (los mas nuevos si no caben) y como usar la memoria."""
    if not memoria_activa():
        return ""
    lineas, total = [], 0
    for r in reversed(memoria_lista()):          # de los mas nuevos a los mas viejos, hasta llenar el tope
        linea = f"- [{r['id']}] {r['texto']}"
        if total + len(linea) > MEMORIA_MAX_BLOQUE:
            break
        lineas.insert(0, linea)
        total += len(linea) + 1
    usuario = str(leer_config().get("nombreUsuario") or HOME.name)
    return ("[Memoria: lo que sabes de " + usuario + " por chats anteriores]\n"
            + ("\n".join(lineas) if lineas else "(todavia nada)") + "\n"
            "- Usalo con naturalidad cuando venga al caso; no lo recites ni digas \"segun mi memoria\".\n"
            "- recordar: SOLO datos duraderos y utiles que el usuario te cuente o confirme (nombre, proyectos, su equipo, "
            "gustos, como quiere que le respondas). Una frase en tercera persona. Nada de un solo chat, nada que adivines, "
            "y nada sensible (salud, claves, datos de otros) salvo que te pida guardarlo.\n"
            "- Si algo cambio o el usuario dice que no lo recuerdes: olvidar [id] (y recordar lo nuevo si corresponde).")


ESQ_MEMORIA = [
    _esq("recordar", "Guarda en la memoria entre chats un dato duradero sobre el usuario (ej: 'el usuario trabaja en un "
         "juego de Godot llamado X', 'Prefiere respuestas cortas'). Solo si lo dijo o lo confirmo y sirve a futuro.",
         {"texto": {"type": "string", "description": "una frase, en tercera persona"}}, ["texto"]),
    _esq("olvidar", "Borra un recuerdo de la memoria (si ya no es cierto o el usuario lo pide). Usa el [id] de la lista.",
         {"id": {"type": "integer"}}, ["id"]),
]


async def herramienta_memoria(ctx, nombre: str, a: dict) -> str:
    if nombre == "recordar":
        r, msg = await asyncio.to_thread(memoria_agregar, a.get("texto", ""), f"chat {ctx.chat.get('id', '')}")
        if r and msg.startswith("Guardado"):
            ctx.aviso(f"Recordare: {r['texto'][:80]}")
        return msg
    try:
        mid = int(a.get("id"))
    except (TypeError, ValueError):
        return "Falta el id del recuerdo (el numero entre corchetes)."
    return "Borrado de la memoria." if await asyncio.to_thread(memoria_borrar, mid) else f"No existe el recuerdo [{mid}]."


# ---------------------------------------------------------------- API (la app)
@app.get("/api/memoria")
async def api_memoria():
    return {"activa": memoria_activa(), "recuerdos": await asyncio.to_thread(memoria_lista)}


@app.post("/api/memoria")
async def api_memoria_agregar(request: Request):
    r, msg = await asyncio.to_thread(memoria_agregar, (await request.json()).get("texto", ""), "usuario")
    return {"ok": r is not None, "mensaje": msg, "recuerdo": r} if r else JSONResponse({"error": msg}, status_code=400)


@app.post("/api/memoria/{mid}")
async def api_memoria_cambiar(mid: int, request: Request):
    r = await asyncio.to_thread(memoria_cambiar, mid, (await request.json()).get("texto", ""))
    return r or JSONResponse({"error": "no existe o el texto esta vacio"}, status_code=404)


@app.delete("/api/memoria/{mid}")
async def api_memoria_borrar(mid: int):
    if not await asyncio.to_thread(memoria_borrar, mid):
        return JSONResponse({"error": "no existe"}, status_code=404)
    return {"ok": True}
