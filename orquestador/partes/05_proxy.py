"""Parte de orquestador.py: Consultas entre modelos (herramienta, guardar/restaurar KV) y el proxy _proxy() con streaming.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""


def herramienta_consulta(m: dict, con_archivos: bool = False) -> dict | None:
    """Herramienta que se agrega al pedido para que el modelo m pueda consultar a los otros roles.
    con_archivos: el chat trae la herramienta Programador, asi que el consultado puede trabajar en los archivos."""
    roles = leer_config()["roles"]
    otros = [r for r, mid in roles.items() if mid != m["id"]]
    if not otros:
        return None
    modelos = {x["id"]: x for x in leer_modelos()}
    lineas = [f"- {r} ({modelos.get(roles[r], {}).get('nombre', roles[r])}): {QUE_SABE.get(r, DESCRIPCION_ROLES.get(r, ''))}" for r in otros]
    props = {
        "rol": {"type": "string", "enum": otros, "description": "A quien consultar"},
        "pregunta": {"type": "string", "description": "La pregunta concreta, o la tarea si trabajar=true"},
        "contexto": {"type": "string", "description": "Codigo, datos o detalles que el otro necesita para responder"},
    }
    extra = ""
    if con_archivos:
        props["trabajar"] = {"type": "boolean", "description": "true = el otro modelo trabaja el mismo en los archivos del proyecto"}
        extra = ("\nCon trabajar=true el otro modelo puede leer, buscar y EDITAR los archivos del proyecto el mismo "
                 "(sin terminal) y te devuelve un resumen de lo que hizo y que archivos cambio. Usalo para delegar una "
                 "parte concreta y acotada (ej: 'agrega validacion a X en archivo Y'); despues revisa o compila tu.")
    return {"type": "function", "function": {
        "name": NOMBRE_HERRAMIENTA,
        "description": ("Hace una pregunta a otro modelo de IA local especializado y devuelve su respuesta. "
                        "Usala solo cuando de verdad te sirva una segunda opinion o algo que el otro hace mejor "
                        "(cada consulta tarda cerca de un minuto). El otro modelo NO ve esta conversacion: "
                        "pon en 'contexto' todo lo que necesita (codigo, error, objetivo). Modelos disponibles:\n"
                        + "\n".join(lineas) + extra),
        "parameters": {"type": "object", "properties": props, "required": ["rol", "pregunta"]},
    }}


def trae_programador(cuerpo: dict) -> bool:
    nombres = {(t.get("function") or {}).get("name", "") for t in cuerpo.get("tools") or []}
    return bool(nombres & {"editar_archivo", "contexto_proyecto"})


def puede_consultar(ruta: str, m: dict, cuerpo: dict) -> bool:
    if ruta != "/v1/chat/completions" or not usa_herramientas(m):
        return False
    if not leer_config()["consultas"].get("activo"):
        return False
    tc = cuerpo.get("tool_choice")
    if tc == "none" or (isinstance(tc, dict) and tc.get("function", {}).get("name") not in (None, NOMBRE_HERRAMIENTA)):
        return False
    return True


def kv_dir() -> Path:
    return carpeta_ia("kvDir", "kv-cache")


async def slot_accion(accion: str, archivo: str, intentos: int = 3, segundos: float = 180) -> dict | None:
    """Guarda (save) o restaura (restore) la cache del modelo cargado. Asi, al volver de una consulta,
    el modelo no tiene que releer toda la conversacion (con chats largos eso son minutos)."""
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(segundos, connect=5)) as cli:
            for intento in range(intentos):
                r = await cli.post(f"http://127.0.0.1:{PUERTO_MODELO}/slots/0?action={accion}", json={"filename": archivo},
                                 headers=AUTH_MODELO)
                if r.status_code == 200:
                    return r.json()
                gestor.evento(f"No pude {'guardar' if accion == 'save' else 'restaurar'} la memoria "
                              f"(intento {intento + 1}): {r.status_code} {r.text[:200]}")
                if intento + 1 < intentos:
                    await asyncio.sleep(2)
        return None
    except Exception as e:
        gestor.evento(f"No pude {'guardar' if accion == 'save' else 'restaurar'} la memoria: {type(e).__name__} {e}")
        return None


async def hacer_consulta(quien: dict, args_json: str, con_archivos: bool = False, avisos: list | None = None) -> str:
    """Descarga al que pregunta, carga al consultado, le pregunta y vuelve a cargar al primero."""
    try:
        args = json.loads(args_json or "{}")
    except Exception:
        return "No se pudo consultar: los argumentos no eran JSON valido."
    rol = str(args.get("rol", "")).strip()
    pregunta = str(args.get("pregunta", "")).strip()
    contexto = str(args.get("contexto", "") or "").strip()
    trabajar = bool(args.get("trabajar")) and con_archivos
    roles = leer_config()["roles"]
    if rol not in roles:
        return f"No existe el rol '{rol}'. Roles: {', '.join(roles)}."
    if not pregunta:
        return "Falta la pregunta."
    otro = gestor.resolver(rol)
    if otro is None:
        return f"El rol '{rol}' no tiene un modelo disponible."
    if otro["id"] == quien["id"]:
        return "Ese rol eres tu mismo; responde tu."
    t0 = time.time()
    reg = {"hora": ahora(), "pide": f"consulta: {rol}", "modelo": otro["nombre"], "ruta": "consulta",
           "estado": "cargando", "segundos": 0, "pregunta": pregunta[:300]}
    gestor.actividad.appendleft(reg)
    gestor.evento(f"{quien['nombre']} consulta a {rol}: {pregunta[:120]}")
    respuesta = ""
    guardado = ""
    if guarda_memoria(quien) and gestor.modelo and gestor.modelo["id"] == quien["id"]:
        archivo = "consulta-" + re.sub(r"[^A-Za-z0-9._-]", "_", quien["id"])[:60] + ".bin"
        t1 = time.time()
        res = await slot_accion("save", archivo)
        gestor.memoria_reciente = time.time()
        if res and res.get("n_saved"):
            guardado = archivo
            gestor.evento(f"Guarde la memoria de {quien['nombre']} ({res['n_saved']} tokens, {time.time() - t1:.1f} s)")
    try:
        await gestor.asegurar(otro)
        reg["estado"] = "atendiendo"
        if trabajar and usa_herramientas(otro):
            gestor.evento(f"{otro['nombre']} trabaja en los archivos: {pregunta[:100]}")
            respuesta = await delegar(otro, rol, quien, pregunta, contexto, reg, avisos if avisos is not None else [])
            reg["estado"] = "listo"
            return f"Trabajo de {rol} ({otro['nombre']}):\n{respuesta}"
        roles_de_quien = [r for r, mid in roles.items() if mid == quien["id"]]
        sistema = (f"Eres el {rol} de un equipo de modelos de IA locales. Otro modelo del equipo "
                   f"({quien['nombre']}, rol {', '.join(roles_de_quien) or 'sin rol'}) te hace una consulta mientras trabaja "
                   "para un usuario. Responde directo y concreto, en el idioma de la pregunta, sin rodeos. "
                   "Si algo no se puede saber con lo que te dio, dilo."
                   + ("\n\n" + prompt_rol(rol) if prompt_rol(rol) else ""))
        usuario = pregunta + (f"\n\nContexto:\n{contexto}" if contexto else "")
        cuerpo = {"model": gestor.id_servidor(), "stream": False,
                  "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}]}
        # Antes max_tokens=4000 y el modelo (con --reasoning-budget -1) gastaba los 4000 PENSANDO: el contenido final
        # volvia vacio y el que consultaba recibia "(no respondio nada)". Ahora: tope mas alto (consultas.maxTokens)
        # y, si aun asi no hay respuesta, se repite la pregunta con el pensamiento apagado.
        tope = int(leer_config()["consultas"].get("maxTokens", 12000))

        async def preguntar(extra: dict) -> tuple[str, str]:
            async with httpx.AsyncClient(timeout=httpx.Timeout(900, connect=10)) as cli:
                r = await cli.post(f"http://127.0.0.1:{PUERTO_MODELO}/v1/chat/completions",
                                   json=dict(cuerpo, max_tokens=tope, **extra), headers=AUTH_MODELO)
            if r.status_code >= 400:
                raise RuntimeError(f"el modelo respondio HTTP {r.status_code}: {r.text[:200]}")
            ch = r.json()["choices"][0]
            return texto_de(ch["message"].get("content")).strip(), str(ch.get("finish_reason") or "")

        texto, motivo = await preguntar({})
        if not texto:
            gestor.evento(f"{otro['nombre']} no dio respuesta final ({motivo or 'sin motivo'}; casi seguro se le fue el tope "
                          "pensando); repito la consulta sin pensar")
            texto, motivo = await preguntar({"chat_template_kwargs": {"enable_thinking": False, "reasoning_effort": "low"}})
        respuesta = texto or f"(el modelo no escribio respuesta; motivo: {motivo or 'desconocido'})"
        reg["estado"] = "listo"
    except Exception as e:
        reg["estado"] = "error"
        respuesta = f"No se pudo consultar a {rol}: {e}"
    finally:
        reg["segundos"] = round(time.time() - t0, 1)
        gestor.evento(f"Respuesta de {rol} ({reg['segundos']} s); vuelvo a {quien['nombre']}")
        await gestor.asegurar(quien)       # si esto falla, el pedido termina con error
        if guardado:
            t1 = time.time()
            res = await slot_accion("restore", guardado)
            if res and res.get("n_restored"):
                gestor.evento(f"{quien['nombre']} recupero su memoria ({res['n_restored']} tokens, {time.time() - t1:.1f} s): "
                              "no relee la conversacion")
            try:
                (kv_dir() / guardado).unlink(missing_ok=True)
            except Exception:
                pass
    return f"Respuesta de {rol} ({otro['nombre']}):\n{respuesta}"


class Acumulador:
    """Junta los trozos de un stream para separar nuestras llamadas a la herramienta de las del cliente."""
    def __init__(self) -> None:
        self.texto = ""
        self.nuestras: dict[int, dict] = {}
        self.indices_nuestros: set[int] = set()
        self.del_cliente = False

    def procesar(self, d: dict) -> None:
        for ch in d.get("choices") or []:
            delta = ch.get("delta") or {}
            if isinstance(delta.get("content"), str):
                self.texto += delta["content"]
            tcs = delta.get("tool_calls")
            if not tcs:
                continue
            quedan = []
            for tc in tcs:
                i = tc.get("index", 0)
                fn = tc.get("function") or {}
                if fn.get("name") == NOMBRE_HERRAMIENTA:
                    self.indices_nuestros.add(i)
                if i in self.indices_nuestros:
                    n = self.nuestras.setdefault(i, {"id": "", "args": ""})
                    n["id"] = tc.get("id") or n["id"]
                    n["args"] += fn.get("arguments") or ""
                else:
                    quedan.append(tc)
                    self.del_cliente = True
            if quedan:
                delta["tool_calls"] = quedan
            else:
                delta.pop("tool_calls", None)


def mensajes_tras_consulta(texto: str, llamadas: list[tuple[str, str]], respuestas: list[str]) -> list[dict]:
    tcs = [{"id": cid, "type": "function", "function": {"name": NOMBRE_HERRAMIENTA, "arguments": args}}
           for cid, args in llamadas]
    salida = [{"role": "assistant", "content": texto or "", "tool_calls": tcs}]
    for (cid, _), resp in zip(llamadas, respuestas):
        salida.append({"role": "tool", "tool_call_id": cid, "content": resp})
    return salida


@contextlib.asynccontextmanager
async def abrir_stream(cli: httpx.AsyncClient, url: str, datos: bytes, cabeceras: dict):
    """Abre el stream hacia llama-server. A veces la conexion se cierra antes de que llegue la respuesta
    (ReadError, sin que llama alcance a ver el pedido): como no se mando nada al cliente aun, se reintenta."""
    for intento in range(3):
        cm = cli.stream("POST", url, content=datos, headers=cabeceras)
        try:
            r = await cm.__aenter__()
        except (httpx.ReadError, httpx.RemoteProtocolError, httpx.WriteError) as e:
            if intento == 2:
                raise
            gestor.evento(f"Conexion con el modelo cortada ({type(e).__name__}); reintento {intento + 1}")
            await asyncio.sleep(1)
            continue
        try:
            yield r
        finally:
            await cm.__aexit__(None, None, None)
        return


async def _proxy(request: Request, ruta: str):
    crudo = await request.body()
    try:
        cuerpo = json.loads(crudo) if crudo else {}
    except Exception:
        cuerpo = {}
    if not isinstance(cuerpo, dict):
        return JSONResponse({"error": {"message": "el cuerpo del pedido tiene que ser un objeto JSON"}}, status_code=400)
    pedido = cuerpo.get("model")
    etiqueta = pedido or "(sin modelo)"
    if pedido == "auto":
        rol, motivo = elegir_rol(cuerpo)
        etiqueta = f"auto → {rol} ({motivo})"
        pedido = rol
    m, etiqueta = desviar_si_delicado(gestor.resolver(pedido), cuerpo, etiqueta)   # parte 27: nada delicado al sin filtros
    if m is None:
        return JSONResponse({"error": {"message": "Klem todavia no tiene modelos. Agrega uno en Sistema, o con el instalador: --modelos CARPETA."}}, status_code=404)
    stream = bool(cuerpo.get("stream"))
    registro = {"hora": ahora(), "pide": etiqueta, "modelo": m["nombre"], "ruta": ruta,
                "estado": "en cola", "segundos": 0}
    # tiempos por etapa ("_..."): los guarda guardar_traza (parte 21) en registros/pedidos.jsonl
    traza = {"_llego": time.time(), "_stream": stream, "_msgs": len(cuerpo.get("messages") or []),
             "_tools": len(cuerpo.get("tools") or []), "_antes": globals()["causa_carga"]()}

    def cerrar_traza():
        if globals().get("guardar_traza"):
            try:
                guardar_traza(registro, traza)
            except Exception:
                pass
    gestor.actividad.appendleft(registro)
    gestor.esperando += 1

    async def preparar():
        """Toma el turno y deja cargado el modelo. Devuelve None o un texto de error."""
        await gestor.turno.tomar(m["id"])
        traza["_turno"] = time.time()
        gestor.esperando -= 1
        registro["estado"] = "cargando" if not (gestor.modelo and gestor.modelo["id"] == m["id"]) else "atendiendo"
        try:
            await gestor.asegurar(m)
        except Exception as e:
            gestor.turno.soltar()
            registro["estado"] = "error"
            cerrar_traza()
            return str(e)
        traza["_cargado"] = time.time()
        registro["estado"] = "atendiendo"
        gestor.actual = registro
        try:
            await _preparar_cuerpo()
        except Exception as e:
            # ya tiene el turno: si algo de aqui falla (ej. "messages": ["hola"]) hay que soltarlo, si no TODOS los
            # pedidos siguientes quedaban esperando para siempre
            gestor.actual = None
            gestor.turno.soltar()
            registro["estado"] = "error"
            gestor.evento(f"Pedido invalido para {m['nombre']}: {type(e).__name__}: {e}"[:200])
            cerrar_traza()
            return f"pedido invalido ({type(e).__name__}: {e})"
        traza["_listo"] = time.time()
        return None

    async def _preparar_cuerpo():
        """Ajusta el pedido para el modelo ya cargado (imagenes, bucles, supervisor, sistema, recorte)."""
        cuerpo["model"] = gestor.id_servidor()
        if ruta == "/v1/chat/completions":
            quitar_imagenes_si_no_ve(cuerpo, m)
            aviso = avisar_si_bucle(cuerpo)
            if aviso:
                gestor.evento(aviso[:160])
            rep_err = error_repetido(cuerpo)
            if rep_err and rep_err[1] >= 4 and leer_config().get("supervisor", True) and puede_consultar(ruta, m, cuerpo):
                registro["estado"] = "supervisor"
                try:
                    await supervisar(cuerpo, m, rep_err[0], rep_err[1])
                except Exception as e:
                    gestor.evento(f"Supervisor: no pude consultar ({e})")
                registro["estado"] = "atendiendo"
            if es_tarea_interna(cuerpo):
                # titulo/etiquetas/sugerencias de Open WebUI: sin pensar y cortas (si no, pueden pensar miles de tokens)
                kw = dict(cuerpo.get("chat_template_kwargs") or {})
                kw.update(enable_thinking=False, reasoning_effort="low")
                cuerpo["chat_template_kwargs"] = kw
                cuerpo["max_tokens"] = min(int(cuerpo.get("max_tokens") or 600), 600)
                registro["pide"] += " · tarea interna" 
            else:
                try:
                    esfuerzo = aplicar_esfuerzo(cuerpo, m, rol_de_pedido(m, pedido))         # parte 39
                    registro["pide"] += f" · esfuerzo {esfuerzo}" if esfuerzo else ""
                    agregar_contexto_sistema(cuerpo, m, rol_de_pedido(m, pedido))
                except Exception as e:
                    gestor.evento(f"No pude agregar el contexto del sistema: {e}")
            # el razonamiento de turnos anteriores (chat propio) solo sirve si este modelo lo conserva; si no, la
            # plantilla lo mete igual y llenaba el contexto sin contarlo (26-10: 20k -> 30k tokens, "exceeds context")
            aj_m = leer_config()["ajustes"].get(m["id"]) or {}
            if not aj_m.get("pensamientoEnHistorial", leer_config().get("pensamientoEnHistorial", True)):
                for msg in cuerpo.get("messages") or []:
                    msg.pop("reasoning_content", None)
            try:
                await ajustar_contexto(cuerpo, m, registro)
            except Exception as e:
                gestor.evento(f"No pude medir el contexto: {e}")

    def tomar_turno():
        """Lanza preparar() protegida: si el cliente se va a mitad de la espera o de la carga,
        el turno se libera solo cuando termine (asi la cola nunca queda trabada)."""
        tarea = asyncio.ensure_future(preparar())

        def soltar_si_abandonado(t):
            if getattr(tarea, "_abandonada", False) and not t.cancelled() and t.result() is None:
                terminar(t0)
        tarea.add_done_callback(soltar_si_abandonado)
        return tarea

    def terminar(t0):
        registro["segundos"] = round(time.time() - t0, 1)
        if registro["estado"] == "atendiendo":
            registro["estado"] = "listo"
        cerrar_traza()
        gestor.actual = None
        gestor.ultimo_uso = time.time()
        gestor.turno.soltar()

    url = f"http://127.0.0.1:{PUERTO_MODELO}{ruta}"
    cabeceras = {"Content-Type": "application/json", **AUTH_MODELO}
    t0 = time.time()
    maximo = int(leer_config()["consultas"].get("maxPorPedido", 3))
    con_archivos = trae_programador(cuerpo)

    def cuerpo_con_herramienta(hechas: int) -> dict:
        c = dict(cuerpo)
        c["model"] = gestor.id_servidor()
        h = herramienta_consulta(m, con_archivos) if hechas < maximo else None
        if h:
            c["tools"] = list(cuerpo.get("tools") or []) + [h]
        return c

    consultas_vivas: list[asyncio.Task] = []

    def error_sse(codigo: int, crudo: bytes) -> bytes:
        """Un error de llama-server en medio de un stream, como evento SSE (antes iba el JSON crudo sin 'data:' y el
        chat lo ignoraba: parecia una respuesta en blanco)."""
        txt = crudo.decode("utf-8", "replace")
        try:
            e = json.loads(txt).get("error")
            txt = (e.get("message") if isinstance(e, dict) else e) or txt
        except Exception:
            pass
        d = {"error": {"message": f"llama-server respondio {codigo}: {str(txt)[:500]}"}}
        return ("data: " + json.dumps(d, ensure_ascii=False) + "\n\ndata: [DONE]\n\n").encode()

    async def consultar_con_espera(llamadas):
        """Hace las consultas mandando comentarios SSE para que el cliente no corte. Rinde bytes; deja las respuestas en una lista."""
        respuestas = []
        for _cid, args in llamadas:
            try:
                rol = json.loads(args or "{}").get("rol", "?")
            except Exception:
                rol = "?"
            aviso = {"choices": [{"index": 0, "delta": {"reasoning_content": f"\n[Consultando a {rol}...]\n"}}]}
            yield ("data: " + json.dumps(aviso, ensure_ascii=False) + "\n\n").encode()
            avisos: list[str] = []
            t = asyncio.ensure_future(hacer_consulta(m, args, con_archivos, avisos))
            consultas_vivas.append(t)      # si el cliente se va, el turno espera a que termine (ver generar)
            while not t.done():
                if avisos:
                    txt = "".join(f"[{a}]\n" for a in avisos)
                    avisos.clear()
                    d = {"choices": [{"index": 0, "delta": {"reasoning_content": txt}}]}
                    yield ("data: " + json.dumps(d, ensure_ascii=False) + "\n\n").encode()
                else:
                    yield f": consultando a {rol}...\n\n".encode()
                await asyncio.wait({t}, timeout=3)
            respuestas.append(t.result())
        consultar_con_espera.respuestas = respuestas

    async def stream_con_consultas():
        mensajes = list(cuerpo.get("messages") or [])
        hechas = 0
        async with httpx.AsyncClient(timeout=httpx.Timeout(None, connect=10)) as cli:
            while True:
                c = cuerpo_con_herramienta(hechas)
                c["messages"] = mensajes
                acu = Acumulador()
                retenidos = []
                try:        # para diagnosticar cortes: el ultimo pedido con consultas queda guardado
                    (LOGDIR / "ultimo_pedido_consulta.json").write_text(json.dumps(c, ensure_ascii=False, indent=1)[:2_000_000],
                                                                       encoding="utf-8")
                except Exception:
                    pass
                async with abrir_stream(cli, url, json.dumps(c).encode(), cabeceras) as r:
                    if r.status_code != 200:
                        yield error_sse(r.status_code, await r.aread())
                        return
                    async for linea in r.aiter_lines():
                        if not linea.startswith("data: "):
                            continue
                        if linea.strip() == "data: [DONE]":
                            continue
                        try:
                            d = json.loads(linea[6:])
                        except Exception:
                            yield (linea + "\n\n").encode()
                            continue
                        acu.procesar(d)
                        if d.get("timings") or d.get("usage"):
                            anotar_contexto(m, d, registro)
                        fin = any((ch or {}).get("finish_reason") for ch in d.get("choices") or [])
                        if fin or retenidos or (acu.nuestras and not d.get("choices")):
                            retenidos.append(d)       # el cierre se decide al final
                            continue
                        if not d.get("choices") or any((ch.get("delta") or {}) for ch in d["choices"]):
                            yield ("data: " + json.dumps(d, ensure_ascii=False) + "\n\n").encode()
                if acu.nuestras and not acu.del_cliente:
                    llamadas = [(n["id"] or f"consulta{hechas}_{i}", n["args"]) for i, n in sorted(acu.nuestras.items())]
                    async for b in consultar_con_espera(llamadas):
                        yield b
                    mensajes += mensajes_tras_consulta(acu.texto, llamadas, consultar_con_espera.respuestas)
                    hechas += len(llamadas)
                    continue
                retenidos = rescatar_en_stream(acu, retenidos, c.get("tools"))   # parte 24: <tools>{...} como texto
                for d in retenidos:
                    for ch in d.get("choices") or []:
                        if ch.get("finish_reason") == "tool_calls" and not acu.del_cliente:
                            ch["finish_reason"] = "stop"
                    yield ("data: " + json.dumps(d, ensure_ascii=False) + "\n\n").encode()
                yield b"data: [DONE]\n\n"
                return

    async def normal_con_consultas():
        mensajes = list(cuerpo.get("messages") or [])
        hechas = 0
        async with httpx.AsyncClient(timeout=httpx.Timeout(None, connect=10)) as cli:
            while True:
                c = cuerpo_con_herramienta(hechas)
                c["messages"] = mensajes
                r = await cli.post(url, content=json.dumps(c).encode(), headers=cabeceras)
                if r.status_code != 200:
                    return r.status_code, r.content
                d = r.json()
                anotar_contexto(m, d, registro)
                ch = (d.get("choices") or [{}])[0]
                msg = ch.get("message") or {}
                tcs = msg.get("tool_calls") or []
                nuestras = [t for t in tcs if (t.get("function") or {}).get("name") == NOMBRE_HERRAMIENTA]
                ajenas = [t for t in tcs if t not in nuestras]
                if nuestras and not ajenas:
                    llamadas = [(t.get("id") or f"consulta{hechas}_{i}", (t.get("function") or {}).get("arguments") or "{}")
                                for i, t in enumerate(nuestras)]
                    respuestas = [await hacer_consulta(m, a, con_archivos) for _, a in llamadas]
                    mensajes += mensajes_tras_consulta(texto_de(msg.get("content")), llamadas, respuestas)
                    hechas += len(llamadas)
                    continue
                if nuestras:
                    msg["tool_calls"] = ajenas
                elif "tool_calls" in msg and not tcs:
                    msg.pop("tool_calls")
                if not msg.get("tool_calls") and ch.get("finish_reason") == "tool_calls":
                    ch["finish_reason"] = "stop"
                return 200, json.dumps(d, ensure_ascii=False).encode()

    if stream:
        async def generar():
            tarea = tomar_turno()
            servido = False
            try:
                # Mientras espera turno o carga el modelo, manda comentarios SSE para que el cliente no corte
                # (y sepa que pasa: "en cola" o "cargando"). Si el modelo ya estaba listo no manda nada.
                await asyncio.wait({tarea}, timeout=0.5)
                while not tarea.done():
                    yield f": {registro['estado']}...\n\n".encode()
                    await asyncio.wait({tarea}, timeout=3)
                err = tarea.result()
                if err:
                    yield ("data: " + json.dumps({"error": {"message": err}}, ensure_ascii=False) + "\n\n").encode()
                    yield b"data: [DONE]\n\n"
                    return
                servido = True
                gestor.turno.dueno()               # lo suelta esta respuesta (preparar() ya termino)
                if puede_consultar(ruta, m, cuerpo):
                    async for trozo in stream_con_consultas():
                        if trozo.startswith(b"data:"):
                            traza.setdefault("_primer", time.time())
                        yield trozo
                    return
                async with httpx.AsyncClient(timeout=httpx.Timeout(None, connect=10)) as cli:
                    async with abrir_stream(cli, url, json.dumps(cuerpo).encode(), cabeceras) as r:
                        if r.status_code != 200:
                            yield error_sse(r.status_code, await r.aread())
                            return
                        cola = ""
                        async for trozo in r.aiter_raw():
                            traza.setdefault("_primer", time.time())
                            yield trozo
                            cola = (cola + trozo.decode("utf-8", "ignore"))[-3000:]
                        anotar_contexto(m, cola, registro)
            except (asyncio.CancelledError, GeneratorExit):
                raise
            except Exception as e:
                registro["estado"] = "error"
                detalle = f"{type(e).__name__}: {e}".strip(": ")
                gestor.evento(f"{m['nombre']}: se corto la respuesta ({detalle[:200]})")
                try:
                    import traceback
                    with open(LOGDIR / "errores.log", "a", encoding="utf-8") as fe:
                        fe.write(f"\n[{ahora()}] {m['nombre']} (a los {time.time() - t0:.1f} s; stream; "
                                 f"herramientas: {len(cuerpo.get('tools') or [])}; mensajes: {len(cuerpo.get('messages') or [])})\n"
                                 + traceback.format_exc())
                        fe.write(diagnostico_modelo())
                except Exception:
                    pass
                try:
                    (LOGDIR / "pedido_fallido.json").write_text(json.dumps(cuerpo, ensure_ascii=False), encoding="utf-8")
                except Exception:
                    pass
                yield ("data: " + json.dumps({"error": {"message": f"el modelo se corto ({detalle[:300]}). "
                       "Si la conversacion es muy larga, abre un chat nuevo."}}, ensure_ascii=False) + "\n\n").encode()
                yield b"data: [DONE]\n\n"
            finally:
                vivas = [t for t in consultas_vivas if not t.done()]
                if servido and vivas:
                    # el cliente se fue en plena consulta: hacer_consulta sigue cargando modelos y al final recarga al
                    # que pregunto. Soltar el turno ahora dejaba que otro pedido usara la tarjeta en medio de eso.
                    gestor.evento("El cliente se fue durante una consulta: suelto el turno cuando termine")

                    async def soltar_al_terminar():
                        gestor.turno.dueno()
                        await asyncio.gather(*vivas, return_exceptions=True)
                        terminar(t0)
                    asyncio.ensure_future(soltar_al_terminar())
                elif servido:
                    terminar(t0)
                elif not tarea.done():
                    tarea._abandonada = True       # el cliente se fue mientras esperaba
                elif not tarea.cancelled() and tarea.exception() is None and tarea.result() is None:
                    # el turno y la carga terminaron mientras el cliente no leia, y se fue antes de que lo atendieran:
                    # nadie mas lo suelta (el aviso de abandonada ya paso) y la cola quedaba trabada para siempre
                    terminar(t0)

        return StreamingResponse(generar(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    tarea = tomar_turno()
    try:
        err = await asyncio.shield(tarea)
    except asyncio.CancelledError:
        if tarea.done() and not tarea.cancelled() and tarea.result() is None:
            terminar(t0)                 # justo termino de cargar cuando el cliente se fue
        else:
            tarea._abandonada = True
        raise
    if err:
        return JSONResponse({"error": {"message": err}}, status_code=503)
    gestor.turno.dueno()
    try:
        if puede_consultar(ruta, m, cuerpo):
            codigo, contenido = await normal_con_consultas()
            return Response(content=contenido, status_code=codigo, media_type="application/json")
        async with httpx.AsyncClient(timeout=httpx.Timeout(None, connect=10)) as cli:
            r = await cli.post(url, content=json.dumps(cuerpo).encode(), headers=cabeceras)
        return Response(content=r.content, status_code=r.status_code,
                        media_type=r.headers.get("content-type", "application/json"))
    except Exception as e:
        registro["estado"] = "error"
        return JSONResponse({"error": {"message": f"el modelo se corto: {e}"}}, status_code=502)
    finally:
        terminar(t0)


for _ruta in RUTAS_MODELO:
    async def _h(request: Request, _r=_ruta):
        return await _proxy(request, _r if _r.startswith("/v1") or _r == "/completion" else "/v1" + _r)
    app.add_api_route(_ruta, _h, methods=["POST"])
