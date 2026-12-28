"""Parte de orquestador.py: Chat propio (sin Open WebUI). Historial en SQLite, herramientas del lado del servidor y
streaming que sigue aunque el celular se desconecte.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.

Como funciona: cada mensaje del usuario lanza una TAREA en segundo plano que conversa con el propio orquestador
(/v1/chat/completions: asi pasa por los turnos, la carga de modelos, el recorte de contexto, el supervisor y las
consultas entre modelos) y ejecuta aqui las herramientas que el modelo pida. Los eventos de esa tarea (texto,
razonamiento, herramientas, aprobaciones) quedan en un bufer: la app, la TUI o "klem chat" se conectan por SSE y
pueden reconectarse a mitad de una respuesta sin perder nada. Las herramientas estan en la parte 15."""
import sqlite3

CHAT_DB = AQUI / "datos" / "chats.sqlite3"
CHAT_PASOS = 40                         # maximo de llamadas a herramientas por mensaje


# ---------------------------------------------------------------- base de datos
_DB_LISTAS: set = set()                 # bases con el esquema ya revisado en este arranque


class _Conexion(sqlite3.Connection):
    """'with _db() as con' guarda (commit) Y cierra: antes la conexion quedaba abierta hasta que la juntara la basura."""
    def __exit__(self, *exc):
        try:
            return super().__exit__(*exc)
        finally:
            self.close()


def _db() -> sqlite3.Connection:
    CHAT_DB.parent.mkdir(exist_ok=True)
    nueva = str(CHAT_DB) not in _DB_LISTAS or not CHAT_DB.exists()
    con = sqlite3.connect(CHAT_DB, timeout=10, factory=_Conexion)
    con.row_factory = sqlite3.Row
    if not nueva:            # antes cada lectura (y cada herramienta en modo automatico) volvia a crear tablas e indices
        return con
    _DB_LISTAS.add(str(CHAT_DB))
    con.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS chats (
            id TEXT PRIMARY KEY, titulo TEXT, modelo TEXT DEFAULT 'auto', herramientas TEXT DEFAULT '[]',
            carpeta TEXT DEFAULT '', sistema TEXT DEFAULT '', pensar INTEGER DEFAULT 1, archivado INTEGER DEFAULT 0,
            creado REAL, actualizado REAL);
        CREATE TABLE IF NOT EXISTS mensajes (
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat TEXT, rol TEXT, contenido TEXT, extra TEXT DEFAULT '{}',
            creado REAL);
        CREATE INDEX IF NOT EXISTS mensajes_chat ON mensajes(chat, id);
    """)
    if "auto" not in {f[1] for f in con.execute("PRAGMA table_info(chats)")}:      # bases de antes del modo automatico
        con.execute("ALTER TABLE chats ADD COLUMN auto INTEGER DEFAULT 0")
    return con


def _fila_chat(f: sqlite3.Row) -> dict:
    d = dict(f)
    d["herramientas"] = json.loads(d.get("herramientas") or "[]")
    d["pensar"], d["aFondo"], d["auto"] = bool(d.get("pensar")), d.get("pensar") == 2, bool(d.get("auto"))   # 2 = pensar a fondo
    return d


def chat_leer(cid: str, con: sqlite3.Connection | None = None) -> dict | None:
    if con is None:
        with _db() as con:
            return chat_leer(cid, con)
    f = con.execute("SELECT * FROM chats WHERE id=?", (cid,)).fetchone()
    return _fila_chat(f) if f else None


def chat_mensajes(cid: str, con: sqlite3.Connection | None = None) -> list[dict]:
    if con is None:
        with _db() as con:
            return chat_mensajes(cid, con)
    salida = []
    for f in con.execute("SELECT * FROM mensajes WHERE chat=? ORDER BY id", (cid,)):
        d = dict(f)
        d["extra"] = json.loads(d.get("extra") or "{}")
        salida.append(d)
    return salida


def chat_crear(datos: dict) -> dict:
    cid = uuid.uuid4().hex[:12]
    t = time.time()
    with _db() as con:
        con.execute("INSERT INTO chats (id, titulo, modelo, herramientas, carpeta, sistema, pensar, auto, creado, actualizado) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (cid, str(datos.get("titulo") or "Chat nuevo")[:120], str(datos.get("modelo") or "auto"),
                     json.dumps(datos.get("herramientas") or ["auto"]), str(datos.get("carpeta") or ""),
                     str(datos.get("sistema") or ""), 1 if datos.get("pensar", True) else 0,
                     # 28-10: el usuario quiere que "deje todo listo solo": los chats nuevos parten en automatico (lo
                     # que corre sin preguntar va encerrado; sudo, borrar, git push... siguen preguntando)
                     1 if datos.get("auto", leer_config().get("chatAutomatico", True)) else 0,
                     t, t))
        return chat_leer(cid, con)


def chat_cambiar(cid: str, datos: dict) -> dict | None:
    campos = {"titulo": str, "modelo": str, "carpeta": str, "sistema": str}
    with _db() as con:
        for k, tipo in campos.items():
            if k in datos:
                con.execute(f"UPDATE chats SET {k}=? WHERE id=?", (tipo(datos[k])[:4000], cid))
        if "herramientas" in datos:
            con.execute("UPDATE chats SET herramientas=? WHERE id=?", (json.dumps(list(datos["herramientas"] or [])), cid))
        for k in ("pensar", "auto", "archivado"):           # interruptores (0/1)
            if k in datos:
                con.execute(f"UPDATE chats SET {k}=? WHERE id=?", (2 if k == "pensar" and datos[k] and datos.get("aFondo") else 1 if datos[k] else 0, cid))
        return chat_leer(cid, con)


def mensaje_guardar(cid: str, rol: str, contenido: str, extra: dict | None = None) -> int:
    with _db() as con:
        cur = con.execute("INSERT INTO mensajes (chat, rol, contenido, extra, creado) VALUES (?,?,?,?,?)",
                          (cid, rol, contenido, json.dumps(extra or {}, ensure_ascii=False), time.time()))
        con.execute("UPDATE chats SET actualizado=? WHERE id=?", (time.time(), cid))
        return int(cur.lastrowid)


# ---------------------------------------------------------------- de la base de datos a mensajes para el modelo
def ruta_adjunto(a: dict) -> str:
    """Ruta en el PC de un audio/video subido al chat (quedan en mediosDir/_subidos, como los de la app)."""
    return str(carpeta_ia("mediosDir", "medios") / "_subidos" / Path(str(a.get("archivo") or "")).name)


def _contenido_usuario(texto: str, adjuntos: list[dict]) -> str | list:
    """Texto + adjuntos (imagenes como image_url; archivos de texto pegados al final)."""
    partes: list = []
    extra_txt = ""
    for a in adjuntos or []:
        if a.get("tipo") == "imagen" and a.get("archivo"):
            f = carpeta_ia("mediosDir", "medios") / "subidas" / Path(a["archivo"]).name
            try:
                datos = base64.b64encode(f.read_bytes()).decode()
                mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(f.suffix.lower(), "image/png")
                partes.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{datos}"}})
            except OSError:
                extra_txt += f"\n[imagen {a['archivo']} ya no esta]"
        elif a.get("tipo") in ("audio", "video") and a.get("archivo"):
            extra_txt += (f"\n[Adjunto {a['tipo']}: {a.get('nombre', '')} -> {ruta_adjunto(a)} (herramienta medios: "
                          "transcribir, clonar_voz, recortar...)]")
        elif a.get("tipo") == "texto":
            extra_txt += f"\n\nArchivo adjunto {a.get('nombre', '')}:\n```\n{str(a.get('texto', ''))[:60000]}\n```"
    texto = (texto or "") + extra_txt
    if not partes:
        return texto
    return [{"type": "text", "text": texto}] + partes


def _args_validos(args: str) -> bool:
    try:
        json.loads(args or "{}")
        return True
    except ValueError:
        return False


def _llamada_valida(tc: dict) -> dict:
    """Una llamada del historial con argumentos que no son JSON (26-10: se detuvo la respuesta a mitad de la llamada y
    quedo '..."workflow":"wai') hacia que llama-server rechazara TODO pedido de ese chat con error 500. Se manda con {}."""
    fn = tc.get("function") or {}
    if _args_validos(fn.get("arguments")):
        return tc
    return dict(tc, function=dict(fn, arguments="{}"))


def mensajes_para_modelo(chat: dict, filas: list[dict]) -> list[dict]:
    msgs: list[dict] = []
    sistema = (chat.get("sistema") or "").strip()
    try:
        mem = bloque_memoria()                           # parte 17: lo que la IA recuerda del usuario entre chats
    except Exception:
        mem = ""
    if mem:
        sistema = (sistema + "\n\n" + mem).strip()
    if chat.get("carpeta") and "archivos" in chat.get("herramientas", []):
        sistema = (sistema + f"\n\nCarpeta del proyecto de este chat: {chat['carpeta']}. Las herramientas y los comandos ya "
                   "trabajan ahi: usa rutas relativas (ej. src/main.py) y no hagas cd.").strip()
    if sistema:
        msgs.append({"role": "system", "content": sistema})
    preservar = leer_config().get("pensamientoEnHistorial", True)
    for f in filas:
        ex = f["extra"]
        if f["rol"] == "user":
            msgs.append({"role": "user", "content": _contenido_usuario(f["contenido"], ex.get("adjuntos") or [])})
        elif f["rol"] == "assistant":
            m = {"role": "assistant", "content": f["contenido"] or ""}
            if ex.get("razonamiento") and preservar:
                m["reasoning_content"] = ex["razonamiento"]       # con preserve_thinking (parte 01) no relee el chat
            if ex.get("tool_calls"):
                m["tool_calls"] = [_llamada_valida(tc) for tc in ex["tool_calls"]]
            msgs.append(m)
        elif f["rol"] == "tool":
            msgs.append({"role": "tool", "tool_call_id": ex.get("tool_call_id", ""), "content": f["contenido"] or ""})
    return _completar_llamadas(msgs)


SIN_RESULTADO = "(sin resultado: el usuario detuvo la respuesta antes de que terminara esta herramienta)"


def _completar_llamadas(msgs: list[dict]) -> list[dict]:
    """Cada llamada a herramienta tiene que tener su resultado justo despues. Los chats detenidos a mitad de una
    herramienta (antes de 26-10) quedaron con llamadas sueltas: se completan aqui para que la plantilla no se confunda."""
    salida, i = [], 0
    while i < len(msgs):
        m, i = msgs[i], i + 1
        salida.append(m)
        if m.get("role") == "assistant" and m.get("tool_calls"):
            vistos = set()
            while i < len(msgs) and msgs[i].get("role") == "tool":
                vistos.add(msgs[i].get("tool_call_id"))
                salida.append(msgs[i])
                i += 1
            salida += [{"role": "tool", "tool_call_id": tc.get("id", ""), "content": SIN_RESULTADO}
                       for tc in m["tool_calls"] if tc.get("id") not in vistos]
    return salida


# ---------------------------------------------------------------- generacion en segundo plano
class Generacion:
    """Una respuesta en curso: guarda todos sus eventos para que cualquiera se conecte (o reconecte) y los vea."""

    def __init__(self, cid: str) -> None:
        self.cid = cid
        self.eventos: list[dict] = []
        self.cambio = asyncio.Event()
        self.tarea: asyncio.Task | None = None
        self.terminada = False
        self.parcial: list[str] = []    # texto de la llamada al modelo en curso (se guarda si el usuario la detiene)
        self._bufer: dict | None = None  # texto/razonamiento que todavia no se publico (ver emitir)
        self._reloj = None

    JUNTAR = ("texto", "pensando")
    MS_JUNTAR = 0.08

    def emitir(self, ev: dict) -> None:
        """Los trozos de texto y razonamiento se juntan ~80 ms antes de publicarse: antes era un evento por token (15k
        objetos en una respuesta que piensa mucho, y reconectar desde el celular los reenviaba de a uno)."""
        if ev.get("t") in self.JUNTAR:
            if self._bufer and self._bufer["t"] == ev["t"]:
                self._bufer["texto"] += ev.get("texto") or ""
                return
            self._vaciar()
            self._bufer = dict(ev, texto=ev.get("texto") or "")
            try:
                self._reloj = asyncio.get_running_loop().call_later(self.MS_JUNTAR, self._vaciar)
            except RuntimeError:
                self._vaciar()                      # sin bucle de eventos (pruebas): se publica ya
            return
        self._vaciar()
        self._publicar(ev)

    def _vaciar(self) -> None:
        if self._reloj:
            self._reloj.cancel()
            self._reloj = None
        if self._bufer:
            ev, self._bufer = self._bufer, None
            self._publicar(ev)

    def _publicar(self, ev: dict) -> None:
        ev["n"] = len(self.eventos)
        self.eventos.append(ev)
        self.cambio.set()
        self.cambio = asyncio.Event()

    async def seguir(self, desde: int = 0):
        i = desde
        while True:
            while i < len(self.eventos):
                yield self.eventos[i]
                i += 1
            if self.terminada:
                return
            espera = self.cambio
            try:
                await asyncio.wait_for(espera.wait(), timeout=15)
            except asyncio.TimeoutError:
                yield {"t": "latido"}


GENERACIONES: dict[str, Generacion] = {}


def _acumular_tool_calls(acu: dict, deltas: list) -> None:
    for tc in deltas or []:
        i = tc.get("index", 0)
        d = acu.setdefault(i, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
        d["id"] = tc.get("id") or d["id"]
        fn = tc.get("function") or {}
        d["function"]["name"] += fn.get("name") or ""
        d["function"]["arguments"] += fn.get("arguments") or ""


def chat_largo(mensajes: list) -> bool:
    return sum(len(texto_mensaje(x, True)) for x in mensajes) // 3 > 100000


async def _un_turno(gen: Generacion, chat: dict, mensajes: list, herramientas: list) -> tuple[str, str, list, dict]:
    """Una llamada al modelo por el propio orquestador, en streaming. Devuelve (texto, razonamiento, tool_calls, stats)."""
    cuerpo = {"model": chat.get("modelo") or "auto", "messages": mensajes, "stream": True}
    if herramientas:
        cuerpo["tools"] = herramientas
    if chat.get("aFondo") or not chat.get("pensar", True):       # si no, lo decide aplicar_esfuerzo (parte 39)
        cuerpo["chat_template_kwargs"] = {"enable_thinking": True, "reasoning_effort": "xhigh"} if chat.get("pensar", True) else {"enable_thinking": False, "reasoning_effort": "low"}
    texto, razon, acu, stats = [], [], {}, {}
    gen.parcial = texto
    url = f"http://127.0.0.1:{PUERTO}/v1/chat/completions"
    cab = {"X-Clave": str(leer_json(CONFIG, {}).get("claveRed") or "")}
    async with httpx.AsyncClient(timeout=httpx.Timeout(None, connect=10)) as cli:
        async with cli.stream("POST", url, json=cuerpo, headers=cab) as r:
            if r.status_code != 200:
                raise RuntimeError(f"{r.status_code}: {(await r.aread())[:300].decode('utf-8', 'replace')}")
            async for linea in r.aiter_lines():
                if linea.startswith(":"):
                    gen.emitir({"t": "aviso", "texto": linea[1:].strip()})
                    continue
                if not linea.startswith("data: ") or linea.strip() == "data: [DONE]":
                    continue
                try:
                    d = json.loads(linea[6:])
                except ValueError:
                    continue
                if d.get("error"):
                    e = d["error"]
                    raise RuntimeError(e.get("message", str(e)) if isinstance(e, dict) else str(e))
                if d.get("timings"):
                    stats = {k: d["timings"].get(k) for k in ("predicted_per_second", "predicted_n", "prompt_n", "prompt_ms")}
                for ch in d.get("choices") or []:
                    delta = ch.get("delta") or {}
                    if delta.get("reasoning_content"):
                        razon.append(delta["reasoning_content"])
                        gen.emitir({"t": "pensando", "texto": delta["reasoning_content"]})
                    if delta.get("content"):
                        texto.append(delta["content"])
                        gen.emitir({"t": "texto", "texto": delta["content"]})
                    if delta.get("tool_calls"):
                        _acumular_tool_calls(acu, delta["tool_calls"])
    # una llamada cortada a medias (se detuvo la respuesta mientras se escribia) no se guarda ni se ejecuta
    llamadas = [acu[i] for i in sorted(acu) if _args_validos(acu[i]["function"]["arguments"])]
    for i, tc in enumerate(llamadas):
        tc["id"] = tc["id"] or f"llamada_{uuid.uuid4().hex[:8]}_{i}"
    return "".join(texto), "".join(razon), llamadas, stats


async def responder(gen: Generacion, cid: str) -> None:
    """Bucle del agente: modelo -> herramientas -> modelo... hasta una respuesta sin herramientas."""
    t0 = time.time()
    pendientes: list[dict] = []          # llamadas guardadas que todavia no tienen su resultado
    respondido = False                   # la respuesta final ya quedo guardada (solo falta el titulo)
    try:
        chat = chat_leer(cid)
        if chat is None:
            raise RuntimeError("ese chat no existe")
        ctx = ContextoChat(chat, gen)
        auto = "auto" in (chat.get("herramientas") or [])
        avisados = None
        empujones = 0                    # veces que se le pidio hacer lo que anuncio (ver ANUNCIA_SIN_HACER)
        revisado, reclamo = False, ""    # parte 33: una vez por mensaje, enlaces o acciones sin respaldo
        # 28-10: 40 cortaba proyectos de verdad (una app web son 80-120 pasos); contra los bucles estan la nota de errores
        # repetidos y el supervisor (partes 03/05). En automatico: "chatPasosAuto" (120)
        tope = int(leer_config().get("chatPasosAuto", 120)) if chat.get("auto") else CHAT_PASOS
        for paso in range(tope):
            filas = chat_mensajes(cid)
            # herramientas de este paso (con "auto" se eligen segun el pedido y lo que pida el modelo; parte 15)
            efectivo = dict(chat, herramientas=sorted(grupos_efectivos(chat, filas, ctx.extra)), auto_herr=auto)
            ctx.chat = efectivo
            if auto and efectivo["herramientas"] != avisados:
                avisados = efectivo["herramientas"]
                gen.emitir({"t": "aviso", "texto": "Herramientas: " + (", ".join(avisados) or "ninguna (solo conversar)")})
            herramientas = esquemas_chat(efectivo)
            mensajes = mensajes_para_modelo(efectivo, filas)
            if paso == 0:
                pista_skills(mensajes, filas)          # parte 25: "lee la guia X" al final (no se guarda)
                if chat_largo(mensajes):
                    gen.emitir({"t": "aviso", "texto": "Este chat ya pasa de 100k tokens: cada recorte tarda, conviene seguir en uno nuevo"})
            if reclamo and filas and filas[-1]["rol"] == "assistant":
                mensajes.append({"role": "user", "content": reclamo})   # no se guarda: es solo para este paso
            elif empujones and filas and filas[-1]["rol"] == "assistant":
                mensajes.append({"role": "user", "content": EMPUJON})   # no se guarda: es solo para este paso
            texto, razon, llamadas, stats = await _un_turno(gen, efectivo, mensajes, herramientas)
            if not texto.strip() and not llamadas and not razon.strip():
                # nada de nada: llama-server corto la respuesta (26-10: Bonsai armo mal el JSON de una herramienta,
                # "Failed to parse tool call arguments", y el chat guardaba una respuesta en blanco). Se reintenta una vez
                gen.emitir({"t": "aviso", "texto": "El modelo no termino la respuesta (llamada a herramienta mal armada); reintento"})
                texto, razon, llamadas, stats = await _un_turno(gen, efectivo, mensajes, herramientas)
                if not texto.strip() and not llamadas and not razon.strip():
                    raise RuntimeError("el modelo no respondio dos veces: llama-server rechazo el pedido (mira "
                                       "orquestador/registros/modelo.log: 'got exception'). Prueba de nuevo o con otro modelo")
            if not texto.strip() and not llamadas and razon and efectivo.get("pensar", True):
                # penso hasta llenar el contexto o el tope y no escribio la respuesta (26-10: Bonsai sin filtros, 16k
                # tokens pensando): se repite una vez sin pensar, como en las consultas entre modelos (parte 05)
                gen.emitir({"t": "aviso", "texto": "Penso sin llegar a responder; repito sin pensar"})
                texto, _, llamadas, stats = await _un_turno(gen, dict(efectivo, pensar=False), mensajes, herramientas)
            texto_sin, rescatadas = rescatar_llamadas(texto, herramientas)   # parte 24: llamada escrita como texto
            if rescatadas:                                    # (si ya la rescato el proxy, igual se limpia el texto)
                texto, llamadas = texto_sin, llamadas or rescatadas
            extra = {"modelo": (gestor.modelo or {}).get("nombre", ""), "razonamiento": razon, "stats": stats}
            if llamadas:
                extra["tool_calls"] = llamadas
            mid = mensaje_guardar(cid, "assistant", texto, extra)
            gen.parcial = []
            pendientes = list(llamadas)
            if not llamadas and herramientas and empujones < 2 and anuncia_sin_hacer(texto):
                empujones += 1
                gen.emitir({"t": "aviso", "texto": "Dijo que lo iba a hacer y paro: le pido que lo haga"})
                continue
            if not llamadas:
                reclamo = revisar_respaldo(texto, filas)
                if reclamo and not revisado:
                    revisado = True
                    gen.emitir({"t": "aviso", "texto": "Revisando: dijo algo que no calza con lo que paso; le pido corregirlo"})
                    continue
                if reclamo:
                    gen.emitir({"t": "aviso", "texto": "Ojo: esta respuesta dice algo que las herramientas no respaldan"})
                respondido = True
                try:
                    titulo = await _titular(cid, texto)
                    if titulo:
                        gen.emitir({"t": "titulo", "titulo": titulo})
                except Exception:
                    pass                                      # el titulo es un extra: nunca corta la respuesta
                gen.emitir({"t": "fin", "id": mid, "segundos": round(time.time() - t0, 1), "stats": stats,
                            "modelo": extra["modelo"]})
                if time.time() - t0 > float(leer_config().get("avisoTerminoSegundos", 180)):   # 28-10: trabajo largo
                    avisos.aviso_pc("Klem termino", f"{chat.get('titulo') or 'Chat'}: listo en "
                                    f"{round((time.time() - t0) / 60)} min", urgente=False)
                return
            for tc in llamadas:
                fn = tc["function"]
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {}
                gen.emitir({"t": "herramienta", "id": tc["id"], "nombre": fn["name"], "args": args})
                try:
                    res, adjuntos = await ejecutar_herramienta_chat(ctx, fn["name"], args if isinstance(args, dict) else {})
                except Exception as e:
                    res, adjuntos = f"Error: {type(e).__name__}: {e}", []
                mensaje_guardar(cid, "tool", res, {"tool_call_id": tc["id"], "nombre": fn["name"], "adjuntos": adjuntos})
                pendientes.remove(tc)
                gen.emitir({"t": "resultado", "id": tc["id"], "nombre": fn["name"], "texto": res[:4000],
                            "adjuntos": adjuntos})
        mensaje_guardar(cid, "assistant", "(se acabaron los pasos permitidos para este mensaje: pideme que siga)", {})
        gen.emitir({"t": "fin", "segundos": round(time.time() - t0, 1)})
    except asyncio.CancelledError:
        if respondido:                   # detenido mientras se escribia el titulo: la respuesta ya esta completa
            gen.emitir({"t": "fin", "segundos": round(time.time() - t0, 1)})
            raise
        # detenido a mitad de una herramienta: cada llamada queda con su resultado (si no, el historial queda roto);
        # detenido mientras escribia: se guarda lo que alcanzo a escribir
        for tc in pendientes:
            mensaje_guardar(cid, "tool", SIN_RESULTADO, {"tool_call_id": tc["id"], "nombre": tc["function"]["name"]})
        parcial = "".join(gen.parcial).strip()
        mensaje_guardar(cid, "assistant", (parcial + "\n\n(detenido)") if parcial else "(detenido)", {"detenido": True})
        gen.emitir({"t": "fin", "detenido": True, "segundos": round(time.time() - t0, 1)})
        raise
    except Exception as e:
        gen.emitir({"t": "error", "texto": f"{type(e).__name__}: {e}"[:600]})
        mensaje_guardar(cid, "assistant", "", {"error": str(e)[:600]})
    finally:
        gen._vaciar()
        gen.terminada = True
        gen.cambio.set()
        # 10 min para reengancharse (celular que vuelve); despues se suelta (todo quedo guardado en la base)
        asyncio.get_running_loop().call_later(600, lambda: GENERACIONES.pop(cid, None) if GENERACIONES.get(cid) is gen else None)


async def _titular(cid: str, respuesta: str) -> str:
    """Titulo corto para un chat nuevo, al terminar la primera respuesta. Lo escribe el modelo que YA esta cargado (como
    tarea interna: sin pensar y corto); si no hay modelo cargado, o el usuario ya le puso nombre, no hace nada."""
    chat = chat_leer(cid)
    usuarios = [f for f in chat_mensajes(cid) if f["rol"] == "user"]
    if not chat or len(usuarios) != 1 or chat["titulo"] != _titulo_de(usuarios[0]["contenido"] or "Archivo adjunto"):
        return ""
    if not gestor or not gestor.modelo or gestor.estado != "listo":
        return ""
    pedido = ("### Task:\nEscribe un titulo corto (3 a 6 palabras, en espanol) para esta conversacion. Solo el titulo, sin "
              "comillas ni punto final.\n### Conversacion:\nUsuario: " + (usuarios[0]["contenido"] or "")[:800]
              + "\nAsistente: " + (respuesta or "")[:600])
    cab = {"X-Clave": str(leer_json(CONFIG, {}).get("claveRed") or "")}
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=5)) as cli:
        r = await cli.post(f"http://127.0.0.1:{PUERTO}/v1/chat/completions", headers=cab,
                           json={"model": "auto", "max_tokens": 30, "messages": [{"role": "user", "content": pedido}]})
    t = texto_de(r.json()["choices"][0]["message"].get("content")) if r.status_code == 200 else ""
    t = re.sub(r"<think>.*?</think>", "", t, flags=re.S)
    t = re.sub(r"^(titulo|título)\s*:\s*", "", t.strip().splitlines()[0] if t.strip() else "", flags=re.I)
    t = t.strip(" \"'«»*#.`")[:60]
    if len(t) < 3:
        return ""
    chat_cambiar(cid, {"titulo": t})
    return t


def _titulo_de(texto: str) -> str:
    t = re.sub(r"```.*?(```|$)", " ", texto or "", flags=re.S)          # sin bloques de codigo ni simbolos de markdown
    t = re.sub(r"[#*_`>~|\[\]]+", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return (t[:60] + "…") if len(t) > 60 else (t or "Chat nuevo")


def _sse(ev: dict) -> bytes:
    return ("data: " + json.dumps(ev, ensure_ascii=False) + "\n\n").encode()


# ---------------------------------------------------------------- API
@app.get("/api/chats")
async def api_chats(archivados: bool = False, q: str = ""):
    con = _db()
    sql = "SELECT id, titulo, modelo, actualizado, archivado FROM chats WHERE archivado=?"
    args: list = [1 if archivados else 0]
    if q:
        sql += " AND (titulo LIKE ? OR id IN (SELECT chat FROM mensajes WHERE contenido LIKE ?))"
        args += [f"%{q}%", f"%{q}%"]
    filas = [dict(f) for f in con.execute(sql + " ORDER BY actualizado DESC LIMIT 300", args)]
    for f in filas:
        f["generando"] = f["id"] in GENERACIONES and not GENERACIONES[f["id"]].terminada
    return {"chats": filas}


@app.post("/api/chats")
async def api_chat_nuevo(request: Request):
    try:
        d = await request.json()
    except Exception:
        d = {}
    return chat_crear(d)


@app.get("/api/chats/{cid}")
async def api_chat(cid: str):
    chat = chat_leer(cid)
    if chat is None:
        return JSONResponse({"error": "no existe"}, status_code=404)
    gen = GENERACIONES.get(cid)
    chat["generando"] = bool(gen and not gen.terminada)
    chat["mensajes"] = chat_mensajes(cid)
    return chat


@app.post("/api/chats/{cid}")
async def api_chat_cambiar(cid: str, request: Request):
    chat = chat_cambiar(cid, await request.json())
    return chat or JSONResponse({"error": "no existe"}, status_code=404)


@app.post("/api/chats/{cid}/enviar")
async def api_chat_enviar(cid: str, request: Request):
    """Agrega el mensaje del usuario y empieza a responder. Devuelve el stream (SSE) de la respuesta."""
    d = await request.json()
    chat = chat_leer(cid)
    if chat is None:
        return JSONResponse({"error": "no existe"}, status_code=404)
    gen = GENERACIONES.get(cid)
    if gen and not gen.terminada:
        return JSONResponse({"error": "ya estoy respondiendo en este chat (detenlo o espera)"}, status_code=409)
    texto = str(d.get("texto") or "").strip()
    adjuntos = [a for a in d.get("adjuntos") or [] if isinstance(a, dict)]
    if not texto and not adjuntos and not d.get("seguir"):
        return JSONResponse({"error": "mensaje vacio"}, status_code=400)
    if texto or adjuntos:
        if not chat_mensajes(cid) and chat["titulo"] in ("", "Chat nuevo"):
            chat_cambiar(cid, {"titulo": _titulo_de(texto or "Archivo adjunto")})
        mensaje_guardar(cid, "user", texto, {"adjuntos": adjuntos})
    gen = GENERACIONES[cid] = Generacion(cid)
    gen.tarea = asyncio.create_task(responder(gen, cid))
    return _respuesta_sse(gen, 0)


def _respuesta_sse(gen: Generacion, desde: int) -> StreamingResponse:
    async def flujo():
        async for ev in gen.seguir(desde):
            yield _sse(ev)
        yield b"data: [DONE]\n\n"
    return StreamingResponse(flujo(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/chats/{cid}/seguir")
async def api_chat_seguir(cid: str, desde: int = 0):
    """Reconectarse a una respuesta en curso (o ver la ultima completa) desde el evento 'desde'."""
    gen = GENERACIONES.get(cid)
    if gen is None:
        return JSONResponse({"error": "no hay respuesta en curso"}, status_code=404)
    return _respuesta_sse(gen, max(0, desde))


@app.delete("/api/chats/{cid}")
async def api_chat_borrar(cid: str):
    """Borra el chat y sus mensajes para siempre (archivar es lo reversible)."""
    gen = GENERACIONES.get(cid)
    if gen and not gen.terminada:
        return JSONResponse({"error": "esta respondiendo: detenlo primero"}, status_code=409)
    with _db() as con:
        if not con.execute("SELECT 1 FROM chats WHERE id=?", (cid,)).fetchone():
            return JSONResponse({"error": "no existe"}, status_code=404)
        con.execute("DELETE FROM mensajes WHERE chat=?", (cid,))
        con.execute("DELETE FROM chats WHERE id=?", (cid,))
    GENERACIONES.pop(cid, None)
    return {"ok": True}


@app.post("/api/chats/{cid}/detener")
async def api_chat_detener(cid: str):
    gen = GENERACIONES.get(cid)
    if gen and gen.tarea and not gen.terminada:
        gen.tarea.cancel()
        return {"ok": True}
    return {"ok": False, "mensaje": "no estaba respondiendo"}
