"""Parte de orquestador.py: prueba corta de un modelo recien instalado, propuesta de cambiar de rol y vista en la app.

01-11: "haz todo". La prueba evita perder una noche afinando un modelo roto; la propuesta cierra el ciclo de la parte 30.
- tras_instalar: espera a que nadie use el PC, carga el modelo, le hace dos preguntas (texto y herramientas) y vuelve a
  cargar el que estaba. Si falla, avisa y no ofrece afinarlo. "probarModelos": false la apaga.
- Propuestas: si el comparador dice que el nuevo no es peor que el constructor, de dia (con el usuario presente) pregunta
  si cambiarlo. Sin respuesta, repregunta al dia siguiente. El cambio es de un toque y se puede volver atras igual.
- /api/curador: lo que muestra la pestana Trabajos.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

RX_MARCAS_PLANTILLA = re.compile(r"<\|[a-z_]+\|>|</?think>|\[/?INST\]")
_preguntando_propuesta: set = set()


def motivo_ocupado() -> str:
    """'' si se puede usar la tarjeta sin molestar. Como cola.puede_correr, pero sin mirar el horario."""
    if not gestor:
        return "iniciando"
    if globals().get("modo_estado", {}).get("modo") == "juego" or cola.modo_juego():
        return "jugando"
    if cola.actual or autopiloto.info().get("activo") or gestor.turno.locked():
        return "trabajando"
    if any(t.get("estado") in ("en cola", "trabajando") for t in estudio_trabajos):
        return "Estudio"
    if time.time() - gestor.ultimo_uso < float(cola.cfg()["minutosSinUso"]) * 60:
        return "en uso"
    return ""


async def probar_modelo(mid: str) -> dict:
    """Pasa por el proxy, igual que un chat real: si carga, responde y sabe usar herramientas."""
    url = f"http://127.0.0.1:{PUERTO}/v1/chat/completions"
    base = {"model": mid, "stream": False, "max_tokens": 300, "chat_template_kwargs": {"enable_thinking": False}}
    res = {"ok": False, "fecha": ahora(), "tps": 0, "herramientas": False, "problema": ""}
    async with httpx.AsyncClient(timeout=900) as cli:
        try:
            r = await cli.post(url, json={**base, "messages": [{"role": "user", "content": "Responde solo con la palabra: listo"}]})
            if r.status_code != 200:
                res["problema"] = f"no cargo o no respondio (HTTP {r.status_code}): {r.text[:160]}"
                return res
            d = r.json()
            texto = str((d["choices"][0].get("message") or {}).get("content") or "")
            res["tps"] = round(float((d.get("timings") or {}).get("predicted_per_second") or 0), 1)
            if not texto.strip():
                res["problema"] = "respondio vacio"
                return res
            if RX_MARCAS_PLANTILLA.search(texto):
                res["problema"] = "la plantilla deja ver sus marcas en la respuesta"
                return res
            res["ok"] = True
            sumar = {"type": "function", "function": {"name": "sumar", "description": "Suma dos numeros", "parameters": {
                "type": "object", "properties": {"a": {"type": "number"}, "b": {"type": "number"}}, "required": ["a", "b"]}}}
            r = await cli.post(url, json={**base, "tools": [sumar], "messages": [
                {"role": "user", "content": "Usa la herramienta sumar para sumar 2 y 3."}]})
            if r.status_code == 200:
                llamadas = (r.json()["choices"][0].get("message") or {}).get("tool_calls") or []
                res["herramientas"] = any((x.get("function") or {}).get("name") == "sumar" for x in llamadas)
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
            if not res["ok"]:
                res["problema"] = f"fallo la prueba: {e}"[:200]
    return res


def _anotar_prueba(mid: str, res: dict) -> None:
    datos = leer_json(MODFILE, {})
    for m in datos.get("modelos", []):
        if m.get("id") == mid:
            m["prueba"] = res
            escribir_json(MODFILE, datos)
            return


async def _volver_al_previo(previo: dict | None, mid: str) -> None:
    if previo and previo.get("id") != mid:
        async with gestor.turno:
            await gestor.asegurar(previo)


async def tras_instalar(mid: str, nombre: str) -> None:
    """Prueba corta cuando la tarjeta este libre y, si anda, pregunta si afinarlo."""
    if not leer_config().get("probarModelos", True):
        return await preguntar_afinar(mid, nombre)
    fin = time.time() + 12 * 3600
    while await asyncio.to_thread(motivo_ocupado):
        if time.time() > fin:
            gestor.evento(f"{nombre}: no hubo un momento libre para probarlo")
            return await preguntar_afinar(mid, nombre)
        await asyncio.sleep(60)
    previo = gestor.modelo
    res = await probar_modelo(mid)
    cola.propio_hasta = time.time()
    await asyncio.to_thread(_anotar_prueba, mid, res)
    try:
        await _volver_al_previo(previo, mid)
    except Exception as e:
        gestor.evento(f"No pude volver a cargar {previo.get('id')}: {e}")
    if not res["ok"]:
        texto = f"{nombre} no paso la prueba: {res['problema']}"
        gestor.evento(texto)
        await avisos.avisar("Klem Orchestrator: modelo con problemas", texto, 3, "warning")
        return
    gestor.evento(f"{nombre} paso la prueba: {res['tps']} t/s, herramientas: {'si' if res['herramientas'] else 'no'}")
    await preguntar_afinar(mid, nombre)


# ---------------------------------------------------------------- proponer un cambio de rol
def conviene_cambiar(categoria: str, mid: str, rival: str) -> bool:
    """El nuevo no es peor en las verificaciones y no es mas de dos veces mas lento."""
    a, b = resumen_resultado(_archivo_resultado(categoria, mid)), resumen_resultado(_archivo_resultado(categoria, rival))
    if not a["total"]:
        return False
    tasa_b = b["bien"] / b["total"] if b["total"] else 0
    return a["bien"] / a["total"] >= tasa_b and a["tps"] >= b["tps"] * 0.5


def anotar_propuesta(mid: str, rol: str, texto: str) -> None:
    est = _curador()
    est.setdefault("propuestas", {})[mid] = {"rol": rol, "texto": texto[:600], "proxima": 0}
    _guardar_curador(est)


def cambiar_rol(rol: str, mid: str) -> None:
    if mid not in {m["id"] for m in leer_modelos()}:
        raise RuntimeError(f"ya no esta el modelo {mid}")
    roles = dict(leer_json(CONFIG, {}).get("roles") or leer_config().get("roles") or {})
    anterior = roles.get(rol, "")
    roles[rol] = mid
    guardar_config({"roles": roles})
    est = _curador()
    est["rolAnterior"] = {"rol": rol, "anterior": anterior, "nuevo": mid, "fecha": ahora()}
    _guardar_curador(est)
    gestor.evento(f"Rol {rol}: {anterior} -> {mid}")


def volver_rol() -> str:
    est = _curador()
    r = est.get("rolAnterior")
    if not r or not r.get("anterior"):
        return "No hay un cambio de rol que deshacer."
    roles = dict(leer_json(CONFIG, {}).get("roles") or {})
    if roles.get(r["rol"]) != r["nuevo"]:
        return f"El rol {r['rol']} ya cambio despues de eso: no lo toco."
    roles[r["rol"]] = r["anterior"]
    guardar_config({"roles": roles})
    est.pop("rolAnterior")
    _guardar_curador(est)
    gestor.evento(f"Rol {r['rol']}: de vuelta a {r['anterior']}")
    return f"El rol {r['rol']} volvio a {r['anterior']}."


async def preguntar_propuesta(mid: str, p: dict) -> None:
    try:
        ap = avisos.nueva_aprobacion(f"Usar {mid} como {p['rol']}?", p["texto"] + "\nSe puede deshacer en Trabajos > Modelos.")
        resp = await _esperar_respuesta(ap["id"])
        if resp == "sin respuesta":
            return                                   # se repregunta manana
        est = _curador()
        (est.get("propuestas") or {}).pop(mid, None)
        _guardar_curador(est)
        if resp == "si":
            cambiar_rol(p["rol"], mid)
    finally:
        _preguntando_propuesta.discard(mid)


def revisar_propuestas() -> None:
    """De dia y con el usuario presente: de noche nadie alcanzaria a responder antes de que venza la aprobacion."""
    est = _curador()
    if cola.en_horario() or time.time() - gestor.ultimo_uso > 1800:
        return
    for mid, p in (est.get("propuestas") or {}).items():
        if mid not in _preguntando_propuesta and time.time() >= float(p.get("proxima") or 0):
            p["proxima"] = time.time() + 86400
            _guardar_curador(est)
            _preguntando_propuesta.add(mid)
            _en_fondo(preguntar_propuesta(mid, p))
            return


# ---------------------------------------------------------------- vista de la app
@app.get("/api/curador")
async def api_curador():
    est = _curador()
    raiz = carpeta_ia("carpetaModelos", "modelos-llm")
    try:
        libre = round(shutil.disk_usage(raiz).free / 1e9, 1)
    except OSError:
        libre = 0
    return {"descargas": list(_descargas_modelos.values()), "novedades": est.get("novedades") or [],
            "propuestas": est.get("propuestas") or {}, "rolAnterior": est.get("rolAnterior"), "discoLibreGB": libre,
            "pruebas": [{"id": m["id"], "nombre": m.get("nombre", m["id"]), **m["prueba"]} for m in leer_modelos() if m.get("prueba")]}


@app.post("/api/curador/volver-rol")
async def api_volver_rol():
    return {"mensaje": volver_rol()}
