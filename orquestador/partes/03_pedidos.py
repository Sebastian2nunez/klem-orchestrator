"""Parte de orquestador.py: Proxy OpenAI: contexto usado, rol 'auto', contexto del sistema, supervisor, recorte de contexto y herramienta de consultas.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

# ---------------------------------------------------------------- proxy OpenAI
RUTAS_MODELO = ("/v1/chat/completions", "/v1/completions", "/v1/embeddings", "/completion", "/completions",
                "/chat/completions", "/v1/responses")


@app.get("/v1/models")
@app.get("/models")
async def listar_modelos():
    cfg = leer_config()
    datos = [{"id": "auto", "object": "model", "owned_by": "orquestador", "created": 0, "description": DESCRIPCION_AUTO}]
    for rol, mid in cfg["roles"].items():
        datos.append({"id": rol, "object": "model", "owned_by": "orquestador", "created": 0,
                      "description": f"Rol -> {mid}"})
    for m in leer_modelos():
        datos.append({"id": m["id"], "object": "model", "owned_by": "local", "created": 0,
                      "description": m.get("nombre", m["id"])})
    return {"object": "list", "data": datos}


@app.get("/health")
async def salud():
    return {"status": "ok", "app": "klem"}       # Open WebUI y llama-server tambien contestan /health


# ---------------------------------------------------------------- contexto usado (lo informa llama-server en "timings")
RE_TIMINGS = {k: re.compile(rf'"{k}"\s*:\s*(\d+)') for k in ("cache_n", "prompt_n", "predicted_n")}


def anotar_contexto(m: dict, datos, reg: dict | None = None) -> None:
    """Guarda cuantos tokens de contexto ocupa la conversacion (dict con 'timings'/'usage' o texto crudo del stream)."""
    try:
        if isinstance(datos, dict):
            t = datos.get("timings") or {}
            u = datos.get("usage") or {}
            if t:
                usado = int(t.get("cache_n", 0)) + int(t.get("prompt_n", 0)) + int(t.get("predicted_n", 0))
            elif u:
                usado = int(u.get("total_tokens") or 0)
            else:
                return
        else:
            i = datos.rfind('"timings"')
            if i < 0:
                return
            trozo = datos[i:i + 600]
            vals = {k: int(x.group(1)) for k, r in RE_TIMINGS.items() if (x := r.search(trozo))}
            if "prompt_n" not in vals:
                return
            usado = sum(vals.values())
        if usado <= 0:
            return
        # releer muchos tokens = la cache no sirvio (cambio de modelo sin memoria, o chat recortado): se anota
        leidos = int((datos.get("timings") or {}).get("prompt_n", 0)) if isinstance(datos, dict) else int(vals.get("prompt_n", 0))
        ms = float((datos.get("timings") or {}).get("prompt_ms", 0)) if isinstance(datos, dict) else 0.0
        if leidos >= 4000:
            gestor.evento(f"{m['nombre']} releyo {leidos} tokens" + (f" en {ms / 1000:.1f} s" if ms else ""))
            if reg is not None:
                reg["releyo"] = leidos
        aj = leer_config()["ajustes"].get(m["id"]) or {}
        ctx = int(aj.get("ctx") or 0)
        gestor.contexto = {"usado": usado, "ctx": ctx, "modelo": m["nombre"], "hora": ahora()}
        if reg is not None:
            reg["usado"] = usado
    except Exception:
        pass


# ---------------------------------------------------------------- rol "auto"
EXT_CODIGO = re.compile(r"\b[\w\-/]+\.(py|js|ts|tsx|jsx|java|cs|cpp|c|h|hpp|rs|go|gd|sh|html|css|json|lua|kt|sql|yml|yaml|toml)\b", re.I)
MARCAS_TAREA_INTERNA = ("### task:", "<chat_history>", "### guidelines:", "### output:")
PAL_REVISAR = ("revisa", "revisar", "review", "diff", "encuentra errores", "busca errores", "audita", "hay algun error", "hay errores")
# 28-10: "revisa como se ve la app y arregla lo que este mal" iba al revisor (Swift) y daba vueltas sin tocar nada:
# si ademas pide hacer cambios, es trabajo del constructor
RX_HACER = re.compile(r"\b(arregl\w*|corrig\w*|cambi\w*|mejor\w*|implement\w*|haz(lo|la)?|agreg\w*|crea\w*|modific\w*|"
                      r"soluciona\w*|programa\w*|escribe\w*|funcion[ea]\w*|se vea\w*|pantallazos?|captur\w*|"
                      r"pru[eé]ba\w*|test\w*)\b", re.I)
PAL_PLAN = ("planifica", "planificar", "un plan", "el plan", "arquitectura", "disena", "diseña", "diseñar", "disenar",
            "como estructuro", "cómo estructuro", "estructura del proyecto", "por donde empiezo", "por dónde empiezo")
# herramientas que traen los chats sin ser de programacion: tenerlas no hace que el pedido sea "de codigo"
HERRAMIENTAS_SIN_CODIGO = {"investigar", "leer_pagina", "generar_imagen", "editar_imagen", "ver_guias_imagen", "generar_video",
                           "leer_en_voz_alta", "consultar_a_otro_modelo", "medios", "recordar", "olvidar",
                           "activar_herramientas", "ver_skill", "buscar_mis_archivos", "leer_mi_archivo",
                           "calcular", "instalar_lora", "instalar_modelo"}
HERRAMIENTAS_DE_TRABAJO = {"contexto_proyecto", "editar_archivo", "escribir_archivo", "ejecutar_comando", "leer_archivo",
                           "ejecutar_verificacion"}
# las que son palabras se buscan enteras ("terapia " contiene "api ", "debugear" si es codigo: bug\w* lo cubre)
RE_PAL_CODIGO = re.compile(r"\b(codigo|código|programa|programar|programacion|programación|script|funcion|función|traceback|"
                           r"exception|compila\w*|bug\w*|debug\w*|refactor\w*|variables?|endpoints?|api)\b")


MARCAS_CODIGO = ("```", "def ", "function ", "class ", "import ", "error:")     # trozos de codigo: se buscan tal cual


def es_de_codigo(texto: str) -> bool:
    return any(p in texto for p in MARCAS_CODIGO) or bool(RE_PAL_CODIGO.search(texto))


def texto_de(contenido) -> str:
    if isinstance(contenido, str):
        return contenido
    if isinstance(contenido, list):
        return " ".join(p.get("text", "") for p in contenido if isinstance(p, dict))
    return ""


def nombres_herramientas(cuerpo: dict) -> set:
    return {str((t.get("function") or {}).get("name") or "") for t in cuerpo.get("tools") or [] if isinstance(t, dict)} - {""}


def tiene_imagen(cuerpo: dict) -> bool:
    for msg in cuerpo.get("messages") or []:
        c = msg.get("content")
        if isinstance(c, list) and any(isinstance(p, dict) and p.get("type") in ("image_url", "input_image") for p in c):
            return True
    return False


NOTA_IMAGEN = ("[El usuario adjunto una imagen. Tu no puedes verla (vision desactivada), pero las herramientas de "
               "imagen (editar_imagen) si la reciben: si pide cambiarla, usa editar_imagen describiendo el cambio.]")


def quitar_imagenes_si_no_ve(cuerpo: dict, m: dict) -> None:
    """Si el modelo cargado no tiene la vision activa, cambia las imagenes del mensaje por una nota
    (si no, llama.cpp devuelve error). Las herramientas de Open WebUI igual reciben la imagen original."""
    aj = leer_config()["ajustes"].get(m["id"], {})
    if aj.get("vision") and (strata.ve(m) or not strata.externo(m) and m.get("mmproj") and Path(m["mmproj"]).exists()):
        return
    for msg in cuerpo.get("messages") or []:
        c = msg.get("content")
        if isinstance(c, list) and any(isinstance(p, dict) and p.get("type") in ("image_url", "input_image") for p in c):
            partes = [p for p in c if not (isinstance(p, dict) and p.get("type") in ("image_url", "input_image"))]
            partes.append({"type": "text", "text": NOTA_IMAGEN})
            msg["content"] = partes


RE_ERROR_LINEA = re.compile(r"(?im)^.*(?:\b(?:SCRIPT ERROR|Parse Error|Traceback|error CS\d+|FAILED|Exception)\b|"
                            r"\b(?:ERROR|\w*Error|\w*Exception):).*$")   # 28-10: el \b despues de ":" no calzaba nunca
# 28-10: lineas que salen en CUALQUIER error de Python: si fueran la "clave", tres errores distintos (NameError, TypeError...)
# contaban como "el mismo error 3 veces" y el supervisor consultaba a otro modelo sin motivo (app de inversiones)
RE_ERROR_GENERICO = re.compile(r"(?i)^\s*(Traceback \(most recent call last\):?|During handling of the above exception.*|"
                               r"The above exception was the direct cause.*|ERROR:\s+Exception in ASGI application)\s*$")


RE_LINEA_OK = re.compile(r"(?i)\b0 (failed|errors?|fallos?)\b|\b(passed|ok)\b.*\b0 (failed|errors?)\b|raise \w*(Error|Exception)|except\b.*(Error|Exception)|^\s*(def|class|import|from|#)\b")
VENTANA_ERRORES = 8      # solo cuentan los ultimos N resultados de herramientas: un error de hace 30 pasos ya no es "el mismo"


def errores_vigentes(msgs: list) -> collections.Counter:
    """Cuenta errores repetidos SOLO si siguen vigentes: se miran los ultimos VENTANA_ERRORES resultados de
    herramientas y el error tiene que aparecer en el ULTIMO (si el ultimo resultado salio limpio, el error
    ya se corrigio y no se avisa). Ignora lineas que mencionan errores sin serlo (\"0 failed\", codigo con
    'raise Exception', defs/imports leidos con cat)."""
    ultimo_user = max((i for i, m in enumerate(msgs) if m.get("role") == "user"), default=-1)
    resultados = [m for m in msgs[ultimo_user + 1:] if m.get("role") == "tool"][-VENTANA_ERRORES:]
    if not resultados:
        return collections.Counter()

    def claves(m: dict) -> list:
        out = []
        for linea in RE_ERROR_LINEA.finditer(texto_de(m.get("content"))):
            txt = linea.group(0).strip()
            if not RE_LINEA_OK.search(txt) and not RE_ERROR_GENERICO.match(txt):
                out.append(re.sub(r"\d+", "#", txt)[:160])
        return out

    en_ultimo = set(claves(resultados[-1]))
    if not en_ultimo:
        return collections.Counter()
    cuenta = collections.Counter()
    for m in resultados:
        for k in set(claves(m)):          # un resultado cuenta una vez por error
            if k in en_ultimo:
                cuenta[k] += 1
    return cuenta


def avisar_si_bucle(cuerpo: dict, puede_consultar: bool = True) -> str | None:
    """Si el modelo lleva muchos pasos con herramientas o choca con el mismo error una y otra vez,
    agrega una nota al ultimo resultado de herramienta para que pare, consulte o cambie de enfoque."""
    msgs = cuerpo.get("messages") or []
    if not cuerpo.get("tools") or not msgs or msgs[-1].get("role") != "tool":
        return None
    ultimo_user = max((i for i, m in enumerate(msgs) if m.get("role") == "user"), default=-1)
    tramo = msgs[ultimo_user + 1:]
    pasos = sum(len(m.get("tool_calls") or []) for m in tramo if m.get("role") == "assistant")
    errores = errores_vigentes(msgs)
    repetido = next((e for e, n in errores.most_common(1) if n >= 3), None)
    puede = puede_consultar and bool(leer_config()["consultas"].get("activo"))
    nota = ""
    if pasos >= 40 and pasos % 10 == 0 and errores:     # 28-10: si va avanzando sin errores, que siga (no frenarlo)
        nota = (f"[Nota del orquestador: llevas {pasos} pasos con herramientas en este pedido. Haz una pausa corta: "
                "resume al usuario lo que funciona, lo que falta y si hay un error real pendiente, y pregunta como seguir. "
                "Si todo lo que verificaste salio bien, solo avisalo y continua. No crees carpetas de prueba nuevas.]")
    elif repetido:
        nota = (f"[Nota del orquestador: el mismo error aparecio {errores[repetido]} veces: \"{repetido[:120]}\". "
                "Lo que estas probando no lo arregla. Cambia de enfoque: lee la skill correspondiente (ver_skill) y "
                "la documentacion (doc_godot si es Godot)"
                + (f", y consulta con {NOMBRE_HERRAMIENTA} (rol revisor o arquitecto) pasandole el error y el archivo"
                   if puede else "")
                + ". No crees carpetas o proyectos de prueba para aislarlo.]")
    elif pasos >= 25 and pasos % 5 == 0 and errores:
        nota = (f"[Nota del orquestador: llevas {pasos} pasos. Si estas atascado, consulta a otro modelo o pregunta "
                "al usuario en vez de seguir probando.]")
    if not nota:
        return None
    m = msgs[-1]
    if isinstance(m.get("content"), str):
        m["content"] = m["content"] + "\n\n" + nota
    elif isinstance(m.get("content"), list):
        m["content"] = list(m["content"]) + [{"type": "text", "text": nota}]
    return nota


SUPERVISADOS: set = set()


def error_repetido(cuerpo: dict) -> tuple[str, int] | None:
    """(error, veces) si en este pedido el mismo error aparecio 3 o mas veces en los resultados de herramientas."""
    msgs = cuerpo.get("messages") or []
    if not cuerpo.get("tools") or not msgs or msgs[-1].get("role") != "tool":
        return None
    errores = errores_vigentes(msgs)
    e = errores.most_common(1)
    return (e[0][0], e[0][1]) if e and e[0][1] >= 3 else None


async def supervisar(cuerpo: dict, m: dict, error: str, veces: int) -> None:
    """Supervisor: si un modelo choca 4+ veces con el mismo error, el orquestador consulta solo al revisor (o al
    arquitecto) con el error y los ultimos resultados, y le agrega la respuesta al modelo atascado. Una vez por
    error y pedido. Se apaga con "supervisor": false en orquestador.json."""
    msgs = cuerpo.get("messages") or []
    ultimo_user = max((i for i, x in enumerate(msgs) if x.get("role") == "user"), default=-1)
    pedido = texto_mensaje(msgs[ultimo_user])[:600] if ultimo_user >= 0 else ""
    clave = str(hash((pedido, error)))
    if clave in SUPERVISADOS:
        return
    SUPERVISADOS.add(clave)
    roles = leer_config()["roles"]
    rol = "revisor" if roles.get("revisor") != m["id"] else "arquitecto"
    if rol not in roles or roles.get(rol) == m["id"]:
        return
    tramo = [x for x in msgs[ultimo_user + 1:] if x.get("role") == "tool"][-5:]
    contexto = (f"Pedido del usuario: {pedido}\n\nError repetido {veces} veces: {error}\n\nUltimos resultados de "
                "herramientas (lo mas reciente al final):\n" + "\n---\n".join(texto_de(x.get("content"))[-1500:] for x in tramo))
    gestor.evento(f"Supervisor: {m['nombre']} lleva {veces} veces el mismo error; consulto al {rol}")
    resp = await hacer_consulta(m, json.dumps({"rol": rol, "contexto": contexto[:9000], "pregunta": (
        "Otro modelo esta atascado: intenta arreglar esto y el mismo error vuelve. Di en pocas lineas la causa mas "
        "probable y el cambio concreto que debe hacer (archivo, que linea o que bloque, que poner). Si la salida que "
        "lee parece vieja o el error esta en otro archivo, dilo.")}))
    nota = f"\n\n[Supervisor del orquestador: consulte al {rol} por el error repetido. Dice:]\n{resp[:3000]}"
    ult = msgs[-1]
    if isinstance(ult.get("content"), str):
        ult["content"] += nota
    elif isinstance(ult.get("content"), list):
        ult["content"] = list(ult["content"]) + [{"type": "text", "text": nota}]
    gestor.evento(f"Supervisor: el {rol} respondio ({len(resp)} letras)")


def es_tarea_interna(cuerpo: dict) -> bool:
    for msg in reversed(cuerpo.get("messages") or []):
        if msg.get("role") == "user":
            t = texto_de(msg.get("content")).lower()
            return any(mk in t for mk in MARCAS_TAREA_INTERNA)
    return False


def elegir_rol(cuerpo: dict) -> tuple[str, str]:
    """Decide a que rol mandar un pedido hecho al modelo "auto". Devuelve (rol, motivo)."""
    cfg = leer_config()
    roles = cfg["roles"]
    if tiene_imagen(cuerpo):
        modelos = {m["id"]: m for m in leer_modelos()}
        # 28-10: tras mirar_web, las capturas mandaban un trabajo de Tiel al de chat (Bonsai sin filtros, 32k): recarga,
        # recorte 46k -> 6k y miraba otro modelo. Trabajo de codigo -> constructor primero; si no, el que esta cargado
        orden = ["chat", "arquitecto", "constructor", "revisor"]
        if nombres_herramientas(cuerpo) - HERRAMIENTAS_SIN_CODIGO:
            orden.remove("constructor"); orden.insert(0, "constructor")
        actual = gestor.modelo["id"] if gestor and gestor.modelo else None
        rol_actual = next((r for r in orden if roles.get(r) == actual), None)
        if rol_actual:
            orden.remove(rol_actual); orden.insert(0, rol_actual)
        for rol in orden:
            mid = roles.get(rol)
            if mid in modelos and cfg["ajustes"].get(mid, {}).get("vision") and (modelos[mid].get("mmproj") or strata.ve(modelos[mid])):
                return rol, "trae imagen"
        return "chat", "trae imagen (ojo: ningun rol tiene la vision activada)"
    ultimo = ""
    for msg in reversed(cuerpo.get("messages") or []):
        if msg.get("role") == "user":
            ultimo = texto_de(msg.get("content")).lower()
            break
    # Pedidos internos de Open WebUI (titulo, etiquetas, sugerencias, prompt de imagen, busqueda...):
    # los hace el modelo que ya esta cargado, para no cambiar de modelo por algo tan chico.
    if any(m in ultimo for m in MARCAS_TAREA_INTERNA):
        actual = gestor.modelo["id"] if gestor and gestor.modelo else None
        for rol, mid in roles.items():
            if mid == actual:
                return rol, "tarea interna (titulo, etiquetas...)"
        return "chat", "tarea interna (titulo, etiquetas...)"
    hacer = bool(RX_HACER.search(ultimo))
    # 02-11: un "revisa" a mitad de un trabajo sacaba a Tiel de la tarjeta (recarga ~40 s y relectura al volver: 134 s)
    def sigue_trabajando():
        return bool(nombres_herramientas(cuerpo) - HERRAMIENTAS_SIN_CODIGO and gestor and gestor.modelo
                    and gestor.modelo["id"] == roles.get("constructor"))
    if any(p in ultimo for p in PAL_REVISAR) and not hacer and not sigue_trabajando():
        return "revisor", "pide revision"
    if any(p in ultimo for p in PAL_PLAN) and not hacer and not sigue_trabajando():
        return "arquitecto", "pide un plan"
    # antes bastaba con traer herramientas: como los chats de la app traen "web", hasta un "hola" iba al constructor
    if nombres_herramientas(cuerpo) - HERRAMIENTAS_SIN_CODIGO:
        return "constructor", "trae herramientas de programacion"
    if es_de_codigo(ultimo) or EXT_CODIGO.search(ultimo):
        return "constructor", "es de codigo"
    if roles.get("constructor") and re.search(PISTAS_SKILLS["letras-y-rap"], ultimo):      # parte 25; Bonsai inventaba palabras
        return "constructor", "escribir una letra"
    if roles.get("constructor") and re.search(PISTAS_SKILLS["orquestador"], ultimo):    # parte 25: leer codigo no es para el de chat
        return "constructor", "pregunta sobre este sistema"
    # con la web disponible nunca el de chat (sin filtros): inventa datos y cita mal. Va despues de codigo: instalar un
    # mod con terminal + web sigue siendo del constructor
    if nombres_herramientas(cuerpo) & {"investigar", "leer_pagina"} and roles.get("investigador"):
        return "investigador", "trae la web"
    return "chat", "conversacion"


# ---------------------------------------------------------------- ajustar al contexto de cada modelo
CONTEXTO_SISTEMA = AQUI / "contexto-sistema.md"
MARCA_SISTEMA = "[Sistema Klem Orchestrator]"


def bloque_sistema(m: dict, cuerpo: dict) -> str:
    """Texto corto que le cuenta al modelo donde esta corriendo (plantilla editable: orquestador/contexto-sistema.md)."""
    try:
        plantilla = CONTEXTO_SISTEMA.read_text(encoding="utf-8")
    except OSError:
        return ""
    cfg = leer_config()
    nombres = {x["id"]: x["nombre"] for x in leer_modelos()}
    herr = [str((t.get("function") or {}).get("name") or "") for t in cuerpo.get("tools") or [] if isinstance(t, dict)]
    herr = [h for h in herr if h and h != NOMBRE_HERRAMIENTA]
    datos = {
        "usuario": str(cfg.get("nombreUsuario") or HOME.name),
        "fecha": time.strftime("%d-%m-%Y"),
        "sistema": plataforma.SISTEMA if WINDOWS else "Pop!_OS 24.04 (base Ubuntu) con escritorio COSMIC (Wayland)",
        "modelo": m["nombre"],
        "rol": ", ".join(r for r, i in cfg["roles"].items() if i == m["id"]) or "sin rol fijo",
        "roles": "; ".join(f"{r}: {nombres.get(i, i)}" for r, i in cfg["roles"].items()),
        "herramientas": ", ".join(herr) or "ninguna activa (se activan en la cabecera del chat de la app)",
        "klem": str(KLEM),
        "instalar": plataforma.COMO_INSTALAR if WINDOWS else (
                    ("- Instalar programas de los repositorios: sudo -n klem-instalar apt|snap|snap-clasico|flatpak PAQUETE... "
                      "(no pide contrasena; busca antes el nombre exacto con apt-cache search o snap find).\n"
                      if Path("/usr/local/sbin/klem-instalar").exists() else "")
                     + "- Lo que necesita root y no es eso (un .deb descargado, un script de instalacion, configurar el "
                       "sistema): descargalo primero, dile al usuario que es y de donde viene, y corre el comando con sudo: "
                       "se le abre una terminal en el PC para que lo revise y ponga su contrasena; recibes la salida."),
    }
    texto = re.sub(r"^\s*<!--.*?-->\s*", "", plantilla, flags=re.S)
    for k, v in datos.items():
        texto = texto.replace("{" + k + "}", v)
    return re.sub(r"\n\s*\n(?=\s*\n)", "\n", texto).strip()       # una variable vacia no deja lineas en blanco de mas


CARPETA_ROLES = AQUI / "roles"


def prompt_rol(rol: str) -> str:
    """Instrucciones propias de un rol (orquestador/roles/<rol>.md, sin el comentario del inicio). '' si no hay."""
    if not rol or not re.fullmatch(r"[\w-]+", rol):
        return ""
    try:
        texto = (CARPETA_ROLES / f"{rol}.md").read_text(encoding="utf-8")
    except OSError:
        return ""
    return re.sub(r"^\s*<!--.*?-->\s*", "", texto, flags=re.S).strip()


def rol_de_pedido(m: dict, pedido: str | None) -> str:
    """El rol con que se atiende: el pedido si fue un rol; si no, el unico rol del modelo (si tiene uno solo)."""
    roles = leer_config()["roles"]
    if pedido in roles:
        return pedido
    propios = [r for r, mid in roles.items() if mid == m["id"]]
    return propios[0] if len(propios) == 1 else ""


def agregar_contexto_sistema(cuerpo: dict, m: dict, rol: str = "") -> None:
    if not leer_config().get("contextoSistema", True):
        return
    msgs = cuerpo.get("messages")
    if not isinstance(msgs, list):
        return
    bloque = bloque_sistema(m, cuerpo)
    extra = prompt_rol(rol)
    if extra:
        bloque = (bloque + "\n\n" + extra).strip()
    if nombres_herramientas(cuerpo) & HERRAMIENTAS_DE_TRABAJO:      # trabaja en archivos: el metodo de trabajo
        import herramientas_codigo
        reglas = getattr(herramientas_codigo, "REGLAS_HERRAMIENTAS", "")
        ya = any(reglas[:40] in texto_de(x.get("content")) for x in msgs if isinstance(x, dict) and x.get("role") == "system")
        if reglas and not ya:
            skills = herramientas_codigo.Espacio.lista_skills()
            bloque = (bloque + "\n\n" + reglas + ("\nSkills (guias; leela con ver_skill si la tarea es de eso): "
                                                  + ", ".join(skills) if skills else "")).strip()
    if not bloque:
        return
    for x in msgs:
        if isinstance(x, dict) and x.get("role") == "system":
            c = x.get("content")
            if isinstance(c, str):
                if MARCA_SISTEMA not in c:
                    x["content"] = (c.rstrip() + "\n\n" + bloque) if c.strip() else bloque
            elif isinstance(c, list) and not any(MARCA_SISTEMA in str(p) for p in c):
                c.append({"type": "text", "text": bloque})
            return
    msgs.insert(0, {"role": "system", "content": bloque})


NOTA_RECORTE = ("[Nota del orquestador: esta conversacion era mas larga que tu contexto ({ctx} tokens), asi que se "
                "omitieron {n} mensajes del medio. Tienes la tarea original y lo mas reciente. Si te falta algo, "
                "revisa los archivos del proyecto en vez de suponer.]")


CORTES: dict[str, int] = {}     # punto de corte por conversacion (clave = sistema + primer mensaje)
RESUMENES: dict[str, tuple] = {}     # misma clave -> (punto de corte, resumen de lo omitido, huella del ultimo mensaje omitido)



def _huella(msg: dict) -> str:
    return _clave_estable(texto_mensaje(msg)[:2000])


def _texto_para_resumen(msgs: list, tope_chars: int) -> str:
    """Los mensajes que se van a omitir, en texto plano. Cada uno se acorta (una salida de terminal o un archivo leido
    puede ocupar miles de tokens) y, si aun asi sobra, se conservan el principio y el final."""
    nombres = {"user": "Usuario", "assistant": "Asistente", "tool": "Resultado de herramienta"}
    partes = []
    for x in msgs:
        t = texto_mensaje(x).strip()
        if not t:
            continue
        if len(t) > 1500:
            t = t[:900] + " [...] " + t[-500:]
        partes.append(f"{nombres.get(x.get('role'), str(x.get('role')))}: {t}")
    txt = "\n\n".join(partes)
    if len(txt) > tope_chars:
        mitad = tope_chars // 2
        txt = txt[:mitad] + "\n[... partes omitidas ...]\n" + txt[-mitad:]
    return txt


async def resumir_recorte(clave: str, i: int, j: int, msgs: list, ctx: int) -> str:
    """Resumen de msgs[i:j] (lo que se omite). Se pide una sola vez por punto de corte; cuando el corte avanza se resume
    el resumen anterior mas lo nuevo. Si el historial cambio (se edito o regenero un mensaje) se descarta y se rehace.
    Si algo falla devuelve '' y se usa la nota de siempre."""
    huella = _huella(msgs[j - 1])
    previo = RESUMENES.get(clave)
    if previo and previo[0] == j and previo[2] == huella:
        return previo[1]
    tope = max(4000, int(ctx * 1.5))                       # caracteres: cerca de la mitad del contexto
    if previo and i < previo[0] < j and previo[2] == _huella(msgs[previo[0] - 1]):
        entrada = ("Resumen anterior:\n" + previo[1] + "\n\nLo que paso despues:\n"
                   + _texto_para_resumen(msgs[previo[0]:j], tope))
    else:
        entrada = _texto_para_resumen(msgs[i:j], tope)
    if not entrada.strip():
        return ""
    gestor.evento(f"Resumiendo {j - i} mensajes que ya no caben en el contexto...")
    cuerpo = {"model": gestor.id_servidor(), "stream": False, "max_tokens": 700, "temperature": 0.2,
              "chat_template_kwargs": {"enable_thinking": False, "reasoning_effort": "low"},
              "messages": [{"role": "system", "content": PROMPT_RESUMEN}, {"role": "user", "content": entrada}]}
    async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=10)) as cli:
        r = await cli.post(f"http://127.0.0.1:{PUERTO_MODELO}/v1/chat/completions", json=cuerpo, headers=AUTH_MODELO)
    if r.status_code != 200:
        return ""
    resumen = texto_de(r.json()["choices"][0]["message"].get("content")).strip()[:2500]
    if not resumen:
        return ""
    RESUMENES[clave] = (j, resumen, huella)
    while len(RESUMENES) > 60:
        RESUMENES.pop(next(iter(RESUMENES)))
    guardar_recortes()
    return resumen



_TOKENS_CACHE: collections.OrderedDict = collections.OrderedDict()   # (modelo, hash del texto) -> tokens


async def contar_tokens(cli: httpx.AsyncClient, texto: str, exacto: bool, modelo: str = "") -> int:
    """Tokens de un texto segun el modelo cargado. Los mensajes viejos de un chat no cambian, asi que se guardan:
    en un chat de 300 mensajes ya no son 300 consultas a /tokenize antes de cada respuesta."""
    if exacto and texto:
        clave = (modelo, hash(texto))
        if clave in _TOKENS_CACHE:
            _TOKENS_CACHE.move_to_end(clave)
            return _TOKENS_CACHE[clave]
        try:
            r = await cli.post(f"http://127.0.0.1:{PUERTO_MODELO}/tokenize", json={"content": texto}, headers=AUTH_MODELO)
            if r.status_code == 200 and isinstance(r.json().get("tokens"), list):
                n = len(r.json()["tokens"])
                _TOKENS_CACHE[clave] = n
                while len(_TOKENS_CACHE) > 5000:
                    _TOKENS_CACHE.popitem(last=False)
                return n
        except Exception:
            pass
    return len(texto) // 3 + 1          # aproximado (codigo y espanol rondan 3-4 letras por token)


def texto_mensaje(msg: dict, con_razonamiento: bool = False) -> str:
    partes = [texto_de(msg.get("content"))] + ([str(msg.get("reasoning_content") or "")] if con_razonamiento else [])
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function") or {}
        partes.append(str(fn.get("name", "")) + str(fn.get("arguments", "")))
    return "\n".join(partes)


async def ajustar_contexto(cuerpo: dict, m: dict, registro: dict) -> None:
    """Si la conversacion no cabe en el contexto del modelo cargado, deja el sistema, la tarea original
    y los mensajes mas recientes que quepan. Anota en el registro cuanto ocupaba."""
    msgs = cuerpo.get("messages")
    if not isinstance(msgs, list) or len(msgs) < 3:
        return
    aj = leer_config()["ajustes"].get(m["id"]) or ajustes_por_defecto(m)
    ctx = int(aj.get("ctx") or 32768)
    salida = int(cuerpo.get("max_tokens") or cuerpo.get("max_completion_tokens") or 0)
    tope = int(aj.get("topePensar", 3000))
    if tope < 0:                         # -1 = sin tope: se guarda espacio como para pensar bastante
        tope = min(8192, ctx // 5)
    reserva = max(salida, min(8192, ctx // 6)) + (tope if m.get("piensa") else 0)
    limite = ctx - reserva - 1000        # 1000 de margen para la plantilla y las herramientas
    total_aprox = sum(len(texto_mensaje(x, True)) for x in msgs) // 3      # el razonamiento tambien ocupa
    registro["tokens"] = total_aprox
    registro["ctx"] = ctx
    if total_aprox < limite * 0.7:
        return
    exacto = not strata.externo(m)
    limites = httpx.Limits(max_connections=8)       # de a 8 en paralelo: no le quita mucho al modelo
    async with httpx.AsyncClient(timeout=30, limits=limites) as cli:
        tam = [n + 8 for n in await asyncio.gather(*(contar_tokens(cli, texto_mensaje(x, True), exacto, m["id"]) for x in msgs))]
        extra = await contar_tokens(cli, json.dumps(cuerpo.get("tools") or []), exacto, m["id"]) if cuerpo.get("tools") else 0
    total = sum(tam) + extra
    registro["tokens"] = total
    if total <= limite:
        return
    # fijos: mensajes de sistema del principio + primer mensaje del usuario (la tarea)
    i = 0
    while i < len(msgs) and msgs[i].get("role") == "system":
        i += 1
    if i < len(msgs) and msgs[i].get("role") == "user":
        i += 1
    fijos = list(range(i))
    base_usado = sum(tam[k] for k in fijos) + extra + 120
    # Recorte ESTABLE: se reutiliza el mismo punto de corte mientras quepa, asi el inicio de la conversacion
    # no cambia en cada mensaje y llama.cpp reaprovecha su cache (si no, relee todo cada vez).
    # Cuando ya no cabe, se corta de una vez hasta ~55% del limite para que el nuevo corte dure varios mensajes.
    clave = _clave_estable(json.dumps([texto_mensaje(msgs[k])[:3000] for k in fijos], ensure_ascii=False))
    j_prev = CORTES.get(clave)
    j = None
    if j_prev and i < j_prev < len(msgs) and base_usado + sum(tam[j_prev:]) <= limite:
        j = j_prev
    if j is None:
        objetivo = int(limite * 0.55)
        j = len(msgs)
        usado = base_usado
        while j > i and usado + tam[j - 1] <= objetivo:
            j -= 1
            usado += tam[j]
    # que lo conservado empiece en un mensaje del asistente (sin herramientas sueltas) para que los roles alternen
    while j < len(msgs) and (msgs[j].get("role") != "assistant"):
        j += 1
    if j >= len(msgs):              # ni el ultimo mensaje cabe: se manda lo minimo y el modelo dira lo que pueda
        # desde la ultima respuesta del asistente: si se cortaba en un resultado de herramienta, iba sin su llamada y la
        # plantilla de llama-server lo rechaza (pasa en el chat con una herramienta que devuelve un archivo enorme)
        j = next((k for k in range(len(msgs) - 1, i, -1) if msgs[k].get("role") == "assistant"), len(msgs) - 1)
    omitidos = j - i
    if omitidos <= 0:
        return
    cambio_corte, CORTES[clave] = CORTES.get(clave) != j, j
    while len(CORTES) > 60:
        CORTES.pop(next(iter(CORTES)))
    if cambio_corte:
        guardar_recortes()
    resumen = ""
    if leer_config().get("resumirAlRecortar", True):
        try:
            resumen = await resumir_recorte(clave, i, j, msgs, ctx)
        except Exception as e:
            gestor.evento(f"No pude resumir lo omitido ({e}): uso la nota simple")
    nota = (NOTA_RECORTE_RESUMEN.format(ctx=ctx, n=omitidos, resumen=resumen) if resumen
            else NOTA_RECORTE.format(ctx=ctx, n=omitidos))
    nuevos = [dict(msgs[k]) for k in fijos]
    if nuevos and nuevos[-1].get("role") == "user":
        c = nuevos[-1].get("content")
        nuevos[-1]["content"] = (c + "\n\n" + nota) if isinstance(c, str) else (list(c or []) + [{"type": "text", "text": nota}])
    else:
        nuevos.append({"role": "user", "content": nota})
    cuerpo["messages"] = nuevos + msgs[j:]
    registro["recorte"] = f"{total // 1000}k → {(sum(tam[k] for k in fijos) + sum(tam[j:]) + extra) // 1000}k" + (" + resumen" if resumen else "")
    gestor.evento(f"{m['nombre']}: la conversacion ({total // 1000}k tokens) no cabe en {ctx // 1000}k; omiti {omitidos} mensajes antiguos" + (" y deje un resumen" if resumen else ""))


# ---------------------------------------------------------------- consultas entre modelos (la herramienta esta en la parte 05)
NOMBRE_HERRAMIENTA = "consultar_a_otro_modelo"
