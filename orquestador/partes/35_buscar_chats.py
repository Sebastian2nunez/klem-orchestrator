"""Parte de orquestador.py: buscar en todo el historial ("que decidimos sobre X?"). Indice FTS5 en la misma base de chats.

Busca por PALABRAS (ignora tildes y mayusculas, y "instal" encuentra "instalar"), no por significado: eso necesitaria un
modelo de embeddings. El indice se mantiene solo con triggers. Los archivos se buscan con buscar_mis_archivos.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

_INDICES_LISTOS: set = set()


def preparar_indice(con) -> None:
    if str(CHAT_DB) in _INDICES_LISTOS and CHAT_DB.exists():
        return
    nuevo = not con.execute("SELECT 1 FROM sqlite_master WHERE name='mensajes_fts'").fetchone()
    con.executescript("""
        CREATE VIRTUAL TABLE IF NOT EXISTS mensajes_fts USING fts5(contenido, tokenize="unicode61 remove_diacritics 2");
        CREATE TRIGGER IF NOT EXISTS mensajes_fts_nuevo AFTER INSERT ON mensajes WHEN new.rol IN ('user','assistant') BEGIN
            INSERT INTO mensajes_fts(rowid, contenido) VALUES (new.id, new.contenido); END;
        CREATE TRIGGER IF NOT EXISTS mensajes_fts_borra AFTER DELETE ON mensajes BEGIN
            DELETE FROM mensajes_fts WHERE rowid = old.id; END;
        CREATE TRIGGER IF NOT EXISTS mensajes_fts_cambia AFTER UPDATE OF contenido ON mensajes WHEN new.rol IN ('user','assistant') BEGIN
            DELETE FROM mensajes_fts WHERE rowid = old.id;
            INSERT INTO mensajes_fts(rowid, contenido) VALUES (new.id, new.contenido); END;
    """)
    if nuevo:
        con.execute("INSERT INTO mensajes_fts(rowid, contenido) SELECT id, contenido FROM mensajes WHERE rol IN ('user','assistant')")
        con.commit()
    _INDICES_LISTOS.add(str(CHAT_DB))


def buscar_en_chats(consulta: str, sin_chat: str = "", limite: int = 8) -> list[dict]:
    palabras = re.findall(r"\w{2,}", consulta or "")[:12]
    if not palabras:
        return []
    con = _db()
    preparar_indice(con)
    sql = ("SELECT c.id, c.titulo, m.rol, m.creado, snippet(mensajes_fts, 0, '[', ']', ' ... ', 30) AS trozo "
           "FROM mensajes_fts JOIN mensajes m ON m.id = mensajes_fts.rowid JOIN chats c ON c.id = m.chat "
           "WHERE mensajes_fts MATCH ? AND c.id != ? ORDER BY bm25(mensajes_fts) LIMIT ?")
    salida: list[dict] = []
    for union in (" AND ", " OR "):              # primero las que tienen todas las palabras
        expresion = union.join(f'"{p}"*' for p in palabras)
        for f in con.execute(sql, (expresion, sin_chat, limite * 3)):
            if len(salida) < limite and not any(x["chat"] == f["id"] and x["trozo"] == f["trozo"] for x in salida):
                salida.append({"chat": f["id"], "titulo": f["titulo"], "rol": f["rol"], "trozo": f["trozo"],
                               "fecha": time.strftime("%Y-%m-%d", time.localtime(f["creado"]))})
        if salida or len(palabras) == 1:
            break
    return salida


def sin_delicados(filas: list[dict]) -> tuple[list[dict], int]:
    """Regla del usuario (parte 27): lo delicado no pasa por modelos sin filtros, tampoco como resultado de una busqueda."""
    if not es_sin_filtros(gestor.modelo):
        return filas, 0
    limpias = [x for x in filas if not any(re.search(rx, x["trozo"].lower()) for rx in TEMAS_DELICADOS.values())]
    return limpias, len(filas) - len(limpias)


ESQ_BUSCAR_CHATS = _esq(
    "buscar_en_chats", "Busca en las conversaciones anteriores del usuario (no en este chat), para preguntas como 'que "
    "decidimos sobre X' o 'como arreglamos Y'. Busca por palabras exactas, no por significado: si no hay resultados prueba "
    "con sinonimos o menos palabras. Cita el chat y la fecha, y di si no encontraste nada: no lo inventes.",
    {"consulta": {"type": "string", "description": "palabras clave"}}, ["consulta"])
HERRAMIENTAS_SIN_CODIGO.add("buscar_en_chats")
_esquemas_chat_sin_buscar = esquemas_chat
_ejecutar_herramienta_sin_buscar = ejecutar_herramienta_chat


def esquemas_chat(chat: dict) -> list:                # noqa: F811
    return _esquemas_chat_sin_buscar(chat) + [ESQ_BUSCAR_CHATS]


async def ejecutar_herramienta_chat(ctx, nombre: str, a: dict) -> tuple[str, list]:    # noqa: F811
    if nombre != "buscar_en_chats":
        return await _ejecutar_herramienta_sin_buscar(ctx, nombre, a)
    filas = await asyncio.to_thread(buscar_en_chats, str(a.get("consulta") or ""), str(ctx.chat.get("id") or ""))
    filas, ocultas = sin_delicados(filas)
    nota = (f"\n[{ocultas} resultado(s) omitidos por tocar plata, salud, temas legales o datos sensibles: este modelo no los "
            "recibe. Dile al usuario que pregunte eso en un chat con un modelo normal.]") if ocultas else ""
    if not filas:
        return (nota.strip() or "Sin resultados en otros chats. Prueba con otras palabras antes de concluir que no se hablo de eso."), []
    return "\n".join(f"- {x['fecha']}, chat \"{x['titulo']}\" ({x['rol']}): {x['trozo']}" for x in filas) + nota, []
