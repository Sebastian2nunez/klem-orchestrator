"""Parte de orquestador.py: Varios intentos en codigo: el modelo escribe hasta 3 soluciones, corre la prueba y queda la que pasa.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.

Un modelo local rapido se equivoca seguido, pero equivocarse sale barato si hay una prueba que lo diga. Reglas:
- La prueba tiene que fallar ANTES: si ya pasa, no mide nada y no se intenta.
- Los intentos van de a uno y paran en el primero que pasa. Cada uno ve en que fallaron los anteriores.
- No puede tocar los archivos de la prueba: pasar cambiandola no vale.
- Si ninguno pasa, o se detiene el chat, los archivos quedan como estaban (y hay copia en .ia-respaldos).
- Lo generado corre con las mismas reglas que la terminal: encerrado en Linux; en Windows, donde no hay encierro, pregunta una
  vez antes de empezar, con los archivos, el comando y cuantas veces se va a correr.
"intentosCodigo" en orquestador.json: 1 a 5 (3 por defecto); 0 lo apaga."""

TOPE_INTENTOS = 48000             # letras de todos los archivos juntos: van enteros en el pedido y en la respuesta
RX_ES_PRUEBA = re.compile(r"(?i)(^|[\\/])(tests?|__tests__|spec)[\\/]|(^|[\\/_.-])(tests?|spec|conftest)([_.-]|$)")
RX_ARCHIVO_INTENTO = re.compile(r"^=== ARCHIVO: (.+?) ===\s*\n(`{3,})[^\n]*\n(.*?)\n\2\s*$", re.S | re.M)
ESQ_INTENTOS = _esq(
    "varios_intentos", "Resuelve un cambio de codigo dificil probando: escribe hasta 3 soluciones distintas, corre 'comprobar' con cada "
    "una y deja la primera que pasa (si ninguna pasa, deja todo como estaba). Usala cuando haya una prueba que HOY FALLA y que "
    "pasaria con el cambio; si no hay, escribela antes. No sirve para cambios de una linea ni para lo que no se puede comprobar.",
    {"tarea": {"type": "string", "description": "que tiene que quedar funcionando, con todos los detalles"},
     "archivos": {"type": "string", "description": "1 a 4 archivos que puede cambiar o crear, separados por ; (no los de la prueba)"},
     "comprobar": {"type": "string", "description": "comando que termina con codigo 0 solo si quedo bien, ej. python -m pytest -q tests/test_x.py"}},
    ["tarea", "archivos", "comprobar"])


def intentos_codigo() -> int:
    try:
        return max(0, min(5, int(leer_config().get("intentosCodigo", 3))))
    except (TypeError, ValueError):
        return 3


def paso(salida: str) -> bool:
    return salida.startswith("[codigo 0,")


def leer_intento(texto: str, permitidos: list[str]) -> dict[str, str]:
    """{archivo: contenido} de lo que contesto el modelo; solo los archivos permitidos."""
    hallados = {n.strip().strip("`").replace("\\", "/"): cuerpo for n, _, cuerpo in RX_ARCHIVO_INTENTO.findall(texto.replace("\r\n", "\n"))}
    return {n: hallados[n.replace("\\", "/")] + "\n" for n in permitidos if n.replace("\\", "/") in hallados}


async def _pedir_intento(ctx, mensajes: list, temperatura: float) -> str:
    cuerpo = {"model": ctx.chat.get("modelo") or "auto", "messages": mensajes, "stream": False, "temperature": temperatura,
              "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "xhigh"}}
    cab = {"X-Clave": str(leer_json(CONFIG, {}).get("claveRed") or "")}
    async with httpx.AsyncClient(timeout=httpx.Timeout(None, connect=10)) as cli:
        r = await cli.post(f"http://127.0.0.1:{PUERTO}/v1/chat/completions", json=cuerpo, headers=cab)
    if r.status_code != 200:
        raise RuntimeError(f"{r.status_code}: {r.text[:300]}")
    return texto_de(r.json()["choices"][0]["message"].get("content"))


async def _correr_intento(esp, comando: str, carpeta: str, encerrar: bool) -> str:
    procesos: list = []
    try:
        return await asyncio.to_thread(esp.ejecutar, comando, carpeta, procesos.append, encerrar)
    except asyncio.CancelledError:
        for pr in procesos:
            esp.matar_comando(pr)
        raise


def _problema_intentos(esp, archivos: list[str], rutas: list, comando: str, automatico: bool) -> str:
    if not 1 <= len(archivos) <= 4 or not comando:
        return "Hacen falta 1 a 4 archivos y el comando de 'comprobar'."
    for n, r in zip(archivos, rutas):
        if RX_ES_PRUEBA.search(n) or re.search(rf"(^|[\s/\\\"']){re.escape(r.name)}($|[\s\"':])", comando):
            return f"{n} es parte de la prueba: no se puede cambiar para que pase. Pon solo los archivos de la solucion."
        if r.is_dir():
            return f"{n} es una carpeta."
    if esp.comando_bloqueado(comando) or RX_SERVIDOR_SUELTO.search(comando) or esp.necesita_clave(comando) or \
            esp.pide_permiso_siempre(comando, automatico):
        return "Ese comando no sirve para comprobar: tiene que terminar solo, sin borrar nada ni cambiar el sistema."
    if sum(r.stat().st_size for r in rutas if r.is_file()) > TOPE_INTENTOS:
        return "Los archivos son muy grandes para reescribirlos enteros: usa editar_archivo."
    return ""


async def herramienta_varios_intentos(ctx, a: dict) -> str:
    esp = await asyncio.to_thread(ctx.espacio)
    n = intentos_codigo()
    crudos = a.get("archivos") or ""
    archivos = [x.strip() for x in (crudos if isinstance(crudos, list) else re.split(r"[;\n]", str(crudos))) if str(x).strip()]
    comando, tarea = str(a.get("comprobar") or "").strip(), str(a.get("tarea") or "").strip()
    carpeta = carpeta_comando(esp, {}, ctx.chat)
    try:
        cwd = esp.ruta(carpeta)
        rutas = [esp.ruta(x) for x in archivos]
        problema = _problema_intentos(esp, archivos, rutas, comando, ctx.automatico() and esp.senales_encerradas())
        originales = {r: (r.read_bytes() if r.is_file() else None) for r in rutas}
        actuales = {x: (originales[r] or b"").decode("utf-8-sig") for x, r in zip(archivos, rutas)}
    except (OSError, ValueError) as e:                       # UnicodeDecodeError es un ValueError
        return f"Error: {e}"
    if problema:
        return f"Error: {problema}"
    sin_encierro = hc_exige_permiso()
    if sin_encierro or not (ctx.automatico() or (esp.carpeta_libre(cwd) and all(esp.carpeta_libre(r) for r in rutas))):
        como = ("Aqui los comandos corren sin encierro: ese codigo tendra los mismos permisos que tu.\n" if sin_encierro else "")
        if not await ctx.pedir_permiso("Probar varias soluciones", f"Carpeta: {cwd}\nPuede cambiar: {'; '.join(archivos)}\n"
                                       f"Corre hasta {n + 1} veces, con codigo que escribe el modelo y que no veras antes de cada vez:\n"
                                       f"{comando}\n{como}"):
            return "El usuario no aprobo probar varias soluciones. Sigue por otro camino o explicale por que conviene."
    ctx.aviso(f"Reviso que la prueba falle antes: {comando[:80]}")
    antes = await _correr_intento(esp, comando, carpeta, not sin_encierro)
    if paso(antes):
        return "La prueba ya pasa sin cambiar nada: no comprueba lo que se pide. Escribe primero una que falle.\n" + antes[-1500:]
    if not antes.startswith("[codigo"):
        return antes
    mensajes = [{"role": "system", "content": "Eres un programador cuidadoso. Contesta SOLO con los archivos que cambias, ENTEROS, cada uno asi:\n"
                 "=== ARCHIVO: ruta ===\n````\n(contenido completo)\n````\nUsa las rutas tal como te las dan. No cambies la prueba."},
                {"role": "user", "content": f"{tarea}\n\nTiene que pasar: {comando}\nAhora falla asi:\n{antes[-3000:]}\n\n" + "\n\n".join(
                    f"=== ARCHIVO: {x} ===\n````\n{t}\n````" if originales[r] is not None else f"=== ARCHIVO: {x} === (no existe todavia)"
                    for (x, t), r in zip(actuales.items(), rutas))}]
    for r in rutas:
        if originales[r] is not None:
            esp.respaldar(r)
    gano, historia = False, []
    try:
        for i in range(1, n + 1):
            ctx.aviso(f"Intento {i} de {n}: escribiendo la solucion")
            texto = await _pedir_intento(ctx, mensajes, min(0.9, 0.3 + 0.3 * (i - 1)))
            nuevo = leer_intento(texto, archivos)
            if nuevo:
                for x, r in zip(archivos, rutas):
                    if x in nuevo:
                        r.parent.mkdir(parents=True, exist_ok=True)
                        fin = "\r\n" if b"\r\n" in (originales[r] or b"") else "\n"      # se respeta el fin de linea que tenia
                        r.write_bytes(nuevo[x].replace("\n", fin).encode("utf-8"))
                ctx.aviso(f"Intento {i} de {n}: corriendo la prueba")
                salida = await _correr_intento(esp, comando, carpeta, not sin_encierro)
                if paso(salida):
                    gano = True
                    return (f"Paso en el intento {i} de {n}. Quedaron cambiados: {'; '.join(nuevo)} (lo anterior esta en .ia-respaldos). "
                            f"Lee lo que quedo antes de explicarselo al usuario.\n{salida[-1500:]}")
            else:
                salida = "No contestaste con el formato pedido (=== ARCHIVO: ruta === y el contenido entero)."
            historia.append(f"Intento {i}: {salida[-700:]}")
            _devolver(originales)
            if len(mensajes) >= 6:                           # solo el ultimo intento entero; de los demas basta el resumen
                del mensajes[2:4]
            mensajes += [{"role": "assistant", "content": texto[:TOPE_INTENTOS]},
                         {"role": "user", "content": f"No paso:\n{salida[-3000:]}\n\nLos archivos volvieron a como estaban. Piensa cual era la "
                          "causa de verdad y escribe una solucion con otro enfoque, no un parche de la anterior."}]
        return (f"Ninguno de los {n} intentos paso; los archivos quedaron como estaban.\n\n" + "\n\n".join(historia)
                + "\n\nCuentale al usuario en que fallaron. Puede servir pedirle ayuda a otro modelo (consultar_a_otro_modelo).")
    except RuntimeError as e:
        return f"Error: el modelo no respondio ({e}). Los archivos quedaron como estaban."
    finally:
        if not gano:
            _devolver(originales)


def _devolver(originales: dict) -> None:
    for r, datos in originales.items():
        if datos is None:
            r.unlink(missing_ok=True)                        # lo creo un intento: antes no existia
        elif not r.is_file() or r.read_bytes() != datos:
            r.write_bytes(datos)


def _con_intentos(chat: dict) -> bool:
    return {"archivos", "terminal"} <= set(chat.get("herramientas") or []) and intentos_codigo() > 0


_esquemas_chat_sin_intentos = esquemas_chat
_ejecutar_herramienta_sin_intentos = ejecutar_herramienta_chat
_grupo_de_sin_intentos = _grupo_de


def esquemas_chat(chat: dict) -> list:                # noqa: F811
    return _esquemas_chat_sin_intentos(chat) + ([ESQ_INTENTOS] if _con_intentos(chat) else [])


def _grupo_de(nombre: str) -> str:                    # noqa: F811
    return "archivos" if nombre == "varios_intentos" else _grupo_de_sin_intentos(nombre)


async def ejecutar_herramienta_chat(ctx, nombre: str, a: dict) -> tuple[str, list]:    # noqa: F811
    if nombre == "varios_intentos" and _con_intentos(ctx.chat):
        return await herramienta_varios_intentos(ctx, a), []
    return await _ejecutar_herramienta_sin_intentos(ctx, nombre, a)
