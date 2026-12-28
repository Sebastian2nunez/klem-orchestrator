"""Parte de orquestador.py: Herramientas del chat propio (parte 14). Se ejecutan aqui, en el orquestador.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.

Grupos que se activan por chat (chat.herramientas):
  web      investigar en internet y leer paginas (web_nucleo.py)
  archivos leer, buscar y editar archivos del proyecto, git, skills (herramientas_codigo.py, igual que el Programador)
  terminal ejecutar comandos: los de solo lectura corren directo; el resto pide permiso (app, chat, celular)
  imagen   generar imagenes con ComfyUI (comfy_nucleo.py)
  voz      leer un texto en voz alta con una voz guardada (Qwen3-TTS)
La consulta a otros modelos (consultar_a_otro_modelo) la agrega el proxy solo: no hace falta aqui."""
GRUPOS_CHAT = {
    "auto": "Automaticas: elige las herramientas segun lo que pidas en cada mensaje (las que marques se suman)",
    "web": "Investigar en internet",
    "archivos": "Archivos del proyecto (leer, editar, git)",
    "terminal": "Ejecutar comandos (pide permiso)",
    "imagen": "Generar imagenes (ComfyUI)",
    "video": "Generar videos (ComfyUI / MiniMax H3)",
    "voz": "Leer en voz alta",
    "medios": "Videos y audios: transcribir, clonar voces, recortar, convertir, bajar de YouTube, 3D",
}
SEGUNDOS_APROBACION = 300


def _esq(nombre: str, desc: str, props: dict, req: list) -> dict:
    return {"type": "function", "function": {"name": nombre, "description": desc,
                                             "parameters": {"type": "object", "properties": props, "required": req}}}


_S = {"type": "string"}
ESQ_WEB = [
    _esq("investigar", "Investiga en internet en UNA llamada: busca, lee varias paginas y devuelve los parrafos utiles "
         "con fuentes numeradas. Para datos actuales o cuando no estes seguro. Despues cita [1], [2] y lista las fuentes.",
         {"pregunta": _S, "busquedas": {"type": "string", "description": "opcional: 1-3 busquedas separadas por ;"}},
         ["pregunta"]),
    _esq("leer_pagina", "Lee una pagina web y devuelve su texto (con 'enfoque', solo lo relacionado).",
         {"url": _S, "enfoque": _S}, ["url"]),
]
ESQ_TERMINAL = [
    _esq("ejecutar_comando", "Ejecuta un comando en la terminal (compilar, tests, correr, git). Los de solo lectura "
         "corren directo; el resto pide permiso al usuario. Nunca borra archivos. Nada interactivo ni que no termine. "
         "Lo que corre sin permiso va encerrado (solo escribe en el proyecto, /tmp y caches)." if not WINDOWS else plataforma.QUE_ES_LA_TERMINAL,
         {"comando": _S, "carpeta": _S,
          "pedir_permiso": {"type": "boolean", "description": "true = pedirle permiso al usuario y correrlo sin encierro"}},
         ["comando"]),
]
ESQ_IMAGEN = [
    _esq("ver_guias_imagen", "Lista los workflows de imagen con su guia de prompt (etiquetas o frases, tamanos) y las "
         "LoRAs. Usala antes de la primera imagen del chat.", {}, []),
    _esq("generar_imagen", "Genera una imagen con ComfyUI. Prompt en INGLES. Anime/personajes de series -> workflow "
         "wai_illustrious_lora_workflow con ETIQUETAS (1girl, nombre \\(serie\\), pelo, ropa...); fotos, realismo o texto "
         "dentro de la imagen -> qwen (predeterminado) con FRASES detalladas. Ver ver_guias_imagen y la skill prompts-imagenes.",
         {"prompt": _S, "ancho": {"type": "integer"}, "alto": {"type": "integer"},
          "workflow": {"type": "string", "description": "vacio = el predeterminado (qwen)"},
          "loras": {"type": "string", "description": "opcional: nombre:fuerza, separadas por coma (ver ver_guias_imagen)"},
          "cantidad": {"type": "integer", "description": "varias imagenes del mismo prompt (cada una distinta), hasta 50, "
                       "en UNA sola llamada"},
          "prompts": {"type": "array", "items": {"type": "string"}, "description": "opcional: un prompt distinto por "
                      "imagen (ej. 10 escenas distintas), todas en UNA sola llamada; reemplaza a prompt y cantidad"}},
         ["prompt"]),
    _esq("editar_imagen", "Cambia la ultima imagen que el usuario subio al chat (o la ultima generada). Instruccion en "
         "ingles, un cambio por vez y que debe quedar igual: 'change the jacket to red, keep everything else the same'.",
         {"instruccion": _S, "workflow": {"type": "string", "description": "vacio = el editor predeterminado"}},
         ["instruccion"]),
]
ESQ_VOZ = [
    _esq("leer_en_voz_alta", "Convierte un texto en audio con una voz guardada (o la predeterminada) y lo deja en el chat. "
         "Dialogos: una linea por frase 'voz (emocion): texto', ej. 'goku_latino (grito): ¡KAAA-MEEE-HAAA-MEEE-HAAA!'. "
         "Las voces clonadas cambian de emocion solo si tienen esa muestra (grito, triste, feliz, susurro, serio, miedo, "
         "sorpresa; se agregan con medios clonar_voz + emocion). Para mas fuerza: signos ¡!, MAYUSCULAS y letras alargadas.",
         {"texto": _S, "voz": {"type": "string", "description": "nombre de una voz guardada; vacio = predeterminada"},
          "estilo": {"type": "string", "description": "opcional: como decirlo (gritando, triste, susurrando...)"}}, ["texto"]),
]
ESQ_MEDIOS = [
    _esq("medios", "Trabaja con videos, audios e imagenes del usuario (adjuntos, rutas del PC, enlaces /medios/... o "
         "'ultimo' = el ultimo resultado). Acciones:\n"
         "descargar (url de YouTube u otro sitio; formato=audio para solo el sonido) | transcribir (texto con tiempos en el idioma original, "
         "se detecta solo; idioma=es/en para forzarlo; si lo quieren en otro idioma, traducelo tu) | ver_video (describe lo que se ve; 'pregunta' opcional) | clonar_voz (nombre; guarda la voz "
         "para leer_en_voz_alta: ideal 10-20 s de UNA persona sin musica; sin inicio/fin busca el mejor tramo; con "
         "'emocion' (grito, triste, feliz...) guarda otra muestra de una voz que ya existe, ej. nombre=goku_latino emocion=grito "
         "desde un tramo donde grita) | "
         "borrar_voz (nombre) | audio (sacar el audio; formato mp3/wav...) | recortar (inicio, fin) | convertir (formato: "
         "mp3 wav mp4 webm gif png...) | poner_audio (archivo=video, audio=otro archivo; volumen_original 0-1 para mezclar) | "
         "montar_audio (archivo=video; pistas=[{inicio, texto, voz, estilo} o {inicio, audio}]: cada voz/audio en SU segundo; "
         "el sonido original baja solo mientras hablan; volumen_original 0-1) | doblar (archivo=video, voz; idioma=en/es/ja... "
         "para traducir; cada frase cae en su tiempo, acelerando un poco si no entra; tambien entrega subtitulos .srt; "
         "velocidad_maxima 1.35 por defecto; separa la voz original y deja la musica/efectos; separar=false para no hacerlo) | "
         "separar_voz (quita la voz: entrega voz sola, fondo sin voces y el video sin voces; karaoke, limpiar dialogos) | cambiar_voz (para que una cancion la cante otra persona: archivo=cancion, ya descargada si es un enlace; voz=nombre entrenado; separa y vuelve a unir la musica sola; tono=-12 o 12 si queda muy aguda o grave. clonar_voz no sirve para cantar) | entrenar_voz (crea la voz para cambiar_voz: nombre, archivos=lista de rutas con 1 a 10 min en total de esa persona, epocas; ocupa la tarjeta unos 18 min, usala solo si lo piden) | "
         "cuadros (cantidad) | info | modelo_3d (de una imagen; calidad juego/media/alta) | mejorar_video (resolucion "
         "720/1080/1440). Tiempos en segundos o mm:ss. Sin 'archivo' usa el ultimo audio/video/imagen adjunto del chat.",
         {"accion": {"type": "string", "enum": ["descargar", "transcribir", "ver_video", "clonar_voz", "borrar_voz", "audio",
                                                "recortar", "convertir", "poner_audio", "cuadros", "info", "modelo_3d",
                                                "mejorar_video", "montar_audio", "doblar", "separar_voz", "cambiar_voz", "entrenar_voz"]},
          "archivo": _S, "url": _S, "inicio": _S, "fin": _S, "formato": _S, "nombre": _S, "audio": _S,
          "volumen_original": {"type": "number"}, "cantidad": {"type": "integer"}, "pregunta": _S, "calidad": _S,
          "resolucion": _S, "idioma": _S, "reemplazar": {"type": "boolean"}, "emocion": _S, "tono": {"type": "integer"}, "epocas": {"type": "integer"}, "archivos": {"type": "array", "items": _S},
          "voz": _S, "estilo": _S, "idioma_origen": _S, "velocidad_maxima": {"type": "number"}, "atenuar": {"type": "boolean"}, "separar": {"type": "boolean"},
          "pistas": {"type": "array", "items": {"type": "object", "properties": {
              "inicio": _S, "texto": _S, "voz": _S, "estilo": _S, "audio": _S, "volumen": {"type": "number"}}}}}, ["accion"]),
]
ESQ_VIDEO = [
    _esq("generar_video",
         "Genera un video (antes lee la skill prompts-videos: cine, anime, dibujos o desde una imagen). Describe en ingles que pasa, como se mueve la camara y (con motor=MiniMax H3) que se escucha: "
         "sonidos, musica y dialogos entre comillas. En ingles sale mejor; tarda varios minutos.\n"
         "Motor MiniMax H3 (predeterminado: con audio, mejor calidad) o Wan 2.2 (sin audio, mas rapido).\n"
         "Con H3: escribe en el prompt lo que dice cada personaje entre comillas; para varias voces usa 'Personaje = voz' en voz_personajes "
         "y 'narracion' para la voz en off (una por linea: voz: texto).\n"
         "Para animar una imagen que el usuario suba, usa desde_imagen=true (la imagen es el primer cuadro; describe solo el movimiento).",
         {"prompt": _S,
          "segundos": {"type": "integer", "description": "duracion en segundos (2-15; para 30-60 s se hace por partes)"},
          "calidad": {"type": "string", "description": "rapida, normal o alta"},
          "motor": {"type": "string", "description": "h3 (MiniMax H3) o wan", "default": "h3"},
          "desde_imagen": {"type": "boolean", "description": "animar la imagen inicial del chat si el usuario subio una"},
          "escenas": {"type": "string", "description": "H3: una por linea, que pasa en cada parte de ~15 s"},
          "voz_personajes": {"type": "string", "description": "H3: Personaje = voz, una por linea"},
          "narracion": {"type": "string", "description": "H3: voz en off, una por linea: voz: texto"},
          "voz_narrador": {"type": "string", "description": "H3: nombre de la voz del narrador"},
          "turbo": {"type": "boolean", "description": "Wan: 4 pasos, mucho mas rapido"},
          "escalar": {"type": "boolean", "description": "Wan: agrandar x2 al final"},
          "borrador": {"type": "boolean", "description": "H3: solo la primera pasada, mas rapido y en baja resolucion"}},
         ["prompt"]),
]


# ---------------------------------------------------------------- herramientas automaticas ("auto")
# Antes habia que marcar a mano las herramientas, y con todas marcadas cada mensaje cargaba las 6 (contexto gastado) y
# "auto" mandaba hasta los pedidos de imagenes al constructor. Ahora se eligen por mensaje; el modelo puede pedir mas.
PISTAS_HERRAMIENTAS = {
    "imagen": r"\b(imagen(es)?|foto(s|grafia)?|dibuj\w*|ilustra\w*|retrato|wallpaper|fondo de pantalla|anime|render|"
              r"hazme una|haz(me)? a |genera(r|me)? (una|un dibujo)|wai|qwen|edita(r|la)? (la|esta|esa) (imagen|foto))",
    "video": r"\b(genera\w* (un )?video|(haz(me)?|crea(me|r)?|quiero) (un |otro )?video|anima(r|la|lo|cion)?|minimax|h3)\b",
    "medios": r"(youtube|youtu\.be|tiktok|\b(videos?|clips?|audios?|transcrib\w*|transcripci[oó]n|subt[ií]tul\w*|"
              r"clon\w*|duplic\w* (la |mi |su |una )?voz|recort\w*|convert\w*|mp3|mp4|wav|podcast|canci[oó]n|"
              r"3d|glb|modelo 3d|cuadros?|fotogramas?|escala\w* (el )?video)\b)",
    "voz": r"\b(voz|audio|l[eé]elo|en voz alta|narra(r|cion)?|pronuncia|podcast)\b",
    "web": r"(https?://(?!(www\.|m\.)?(youtube\.com|youtu\.be|tiktok\.com))|\b(busca(r|me)?|investiga\w*|internet|noticias?|precio|cotiza\w*|ultim[oa] version|"
           r"que hay de nuevo|mods?|modpack|descarga(r|me)?|actualidad|clima|hoy en|esta semana)\b)",
    "terminal": r"\b(mods?|modpack|bepinex|proton|wine|juegos?|instal\w*|desinstal\w*|terminal|comando|consola|sudo|apt|snap|flatpak|servicio|systemctl|discos?|"
                r"montar|bluetooth|drivers?|nvidia|wifi|tailscale|reinici\w*|actualiza\w*|configura\w*|overclock|"
                r"temperatura|ventilador|steam|espacio en disco|mi pc|el pc|logs?)\b",
    "archivos": r"\b(archivos?|carpetas?|proyectos?|c[oó]digo|programa(r|s)?|script|repositorio|git|commit|funci[oó]n|"
                r"clase|bug|pytest|tests? (unitari\w*|automatic\w*)|pruebas unitarias|python|godot|unity|minecraft|html|javascript|\w+\.(py|js|ts|gd|cs|md|json|html|css|sh))\b",
}


def grupos_por_texto(texto: str) -> set:
    t = (texto or "").lower()
    return {g for g, rx in PISTAS_HERRAMIENTAS.items() if re.search(rx, t)}


def _grupo_de(nombre: str) -> str:
    for g, esqs in (("web", ESQ_WEB), ("terminal", ESQ_TERMINAL), ("imagen", ESQ_IMAGEN), ("video", ESQ_VIDEO),
                    ("voz", ESQ_VOZ), ("medios", ESQ_MEDIOS)):
        if any(e["function"]["name"] == nombre for e in esqs):
            return g
    try:
        hc = _hc()
        if any(e["function"]["name"] == nombre for e in hc.ESQUEMAS_DELEGADO + [hc.ESQUEMA_VERIFICAR]):
            return "archivos"
    except Exception:
        pass
    return ""


def grupos_efectivos(chat: dict, filas: list, extra: set | None = None) -> set:
    """Grupos para este paso: los marcados a mano y, con "auto", los que pide el ultimo mensaje del usuario, los que se
    usaron en los ultimos mensajes (para no cortar una tarea a la mitad) y los que pidio el modelo."""
    elegidos = set(chat.get("herramientas") or [])
    if "auto" not in elegidos:
        return elegidos
    elegidos.discard("auto")
    # "herramientasFijas" (por defecto): lo que se activo una vez queda para todo el chat. Las herramientas van al
    # principio del prompt: si cambian entre mensajes ("busca X" -> web, "gracias" -> sin web) llama.cpp relee el chat
    # ENTERO. Asi solo crecen y el inicio del prompt no cambia. false = como antes (ultimo mensaje y ultimas 8 filas).
    fijas = leer_config().get("herramientasFijas", True)
    usuarios = [f for f in filas if f["rol"] == "user"]
    for ult in usuarios if fijas else usuarios[-1:]:
        elegidos |= grupos_por_texto(ult.get("contenido") or "")
        tipos = {a.get("tipo") for a in (ult.get("extra") or {}).get("adjuntos") or []}
        if "imagen" in tipos:
            elegidos.add("imagen")
        if tipos & {"audio", "video"}:
            elegidos.add("medios")
    for f in filas if fijas else filas[-8:]:
        if f["rol"] == "tool":
            nombre = (f.get("extra") or {}).get("nombre", "")
            if nombre in ("activar_herramientas", "ver_skill"):      # 02-11: leer una guia no es empezar a programar
                continue
            elegidos.add(_grupo_de(nombre))
        elif f["rol"] == "assistant":
            for tc in (f.get("extra") or {}).get("tool_calls") or []:
                fn = tc.get("function") or {}
                if fn.get("name") == "activar_herramientas":
                    try:
                        elegidos |= set(json.loads(fn.get("arguments") or "{}").get("grupos", "").replace(" ", "").split(","))
                    except (ValueError, AttributeError):
                        pass
    elegidos |= set(extra or ())
    if "archivos" in elegidos:
        elegidos.add("terminal")                          # programar = leer, editar y probar
    if elegidos & {"archivos", "terminal"}:
        elegidos.add("web")                               # 02-11: llegaba a mitad del chat y releia todo (26k tokens)
    return {g for g in elegidos if g in GRUPOS_CHAT and g != "auto"}


ESQ_ACTIVAR = _esq("activar_herramientas", "Activa herramientas que no tienes y necesitas para el pedido (quedan "
                   "disponibles desde tu proximo paso): web, archivos, terminal, imagen, video, voz, "
                   "medios (transcribir, clonar voz, recortar, convertir, bajar videos).",
                   {"grupos": {"type": "string", "description": "separadas por coma, ej: web,imagen"}}, ["grupos"])


def esquemas_chat(chat: dict) -> list:
    grupos = set(chat.get("herramientas") or [])
    esq: list = [ESQ_ACTIVAR] if chat.get("auto_herr") else []
    if "web" in grupos:
        esq += ESQ_WEB
    if "archivos" in grupos:
        try:
            hc = _hc()
            esq += hc.ESQUEMAS_DELEGADO + [hc.ESQUEMA_VERIFICAR]   # verificar: solo comandos de revision
        except Exception as e:
            gestor.evento(f"Chat: no pude cargar las herramientas de archivos ({e})")
    if "terminal" in grupos:
        esq += ESQ_TERMINAL
        if "archivos" not in grupos:                     # instalar/configurar tambien tiene guias (linux-sistema)
            try:
                esq += [e for e in _hc().ESQUEMAS_DELEGADO if e["function"]["name"] == "ver_skill"]
            except Exception:
                pass
    if "imagen" in grupos:
        esq += ESQ_IMAGEN
    if "video" in grupos:
        esq += ESQ_VIDEO
    if "voz" in grupos:
        esq += ESQ_VOZ
    if "medios" in grupos:
        esq += ESQ_MEDIOS
    if memoria_activa():                                 # parte 17: en todos los chats mientras la memoria este encendida
        esq += ESQ_MEMORIA
    esq += globals().get("ESQ_MIS_ARCHIVOS", [])         # parte 23: Descargas, Documentos... (solo lectura), siempre
    if "ESQ_CALCULAR" in globals():
        esq.append(ESQ_CALCULAR)                         # parte 26: Python para cuentas exactas, siempre
    if not any(e["function"]["name"] == "ver_skill" for e in esq):
        esq.append(esquema_skills_chat())                # las guias (diseno, finanzas...) sirven en cualquier chat
    return esq


def esquema_skills_chat() -> dict:
    """ver_skill para todos los chats, con la lista en la descripcion (no en el sistema: asi no cambia el inicio del
    prompt). Antes las skills solo se anunciaban con la herramienta de archivos."""
    try:
        hc = _hc()
        lista = "; ".join(f"{n} ({hc.Espacio.descripcion_skill(n)[:70]})" for n in hc.Espacio.lista_skills())
    except Exception:
        lista = ""
    return _esq("ver_skill", "Lee una guia de experto ANTES de trabajar en algo de su tema (disenar, juegos, finanzas, "
                "programar...): trae criterio y errores tipicos que tu solo no tendrias. Disponibles: " + lista,
                {"nombre": _S}, ["nombre"])


class ContextoChat:
    """Lo que necesitan las herramientas durante una respuesta: el chat, sus eventos y la zona de archivos."""

    def __init__(self, chat: dict, gen) -> None:
        self.chat = chat
        self.gen = gen
        self._esp = None
        self.extra: set = set()          # grupos que pidio el modelo con activar_herramientas

    def espacio(self):
        """Zona de archivos del chat. La carpeta del chat tiene que estar DENTRO de las carpetas de programador.json:
        si no, se ignora (si alguien pusiera la raiz del disco y "autonomo" estuviera activo, cualquier carpeta
        contaria como proyecto con acceso completo)."""
        if self._esp is None:
            hc = _hc()
            base = hc.Espacio(None)
            carpeta = (self.chat.get("carpeta") or "").strip()
            if carpeta:
                try:
                    dentro = base.ruta(carpeta)
                except ValueError:
                    dentro = None
                if dentro and dentro.is_dir() and not any(dentro == r for r in base.raices):
                    self._esp = hc.Espacio([str(dentro)])      # rutas relativas = dentro del proyecto
                    self._esp.carpeta_libre = base.carpeta_libre   # el acceso completo se decide como siempre
                    self._esp.raiz_es_proyecto = True
                else:
                    self.aviso(f"La carpeta {carpeta} no esta dentro de las carpetas de programador.json: uso esas")
            self._esp = self._esp or base
        return self._esp

    def aviso(self, texto: str) -> None:
        self.gen.emitir({"t": "aviso", "texto": texto})

    def automatico(self) -> bool:
        """Modo automatico del chat: lo de siempre se hace sin preguntar (PEDIR_SIEMPRE y borrar no cambian). Se relee de
        la base: si el usuario lo apaga a mitad de una respuesta, la proxima accion ya pregunta."""
        c = chat_leer(self.chat["id"]) if self.chat.get("id") else None
        return bool((c or self.chat).get("auto"))

    async def pedir_permiso(self, titulo: str, mensaje: str) -> bool:
        """Aprobacion que llega a la app, a la TUI y al celular (ntfy); gana la primera respuesta.
        Si nadie contesta en 5 minutos cuenta como 'no' (el modelo sigue por otro camino)."""
        ap = avisos.nueva_aprobacion(titulo, mensaje)
        self.gen.emitir({"t": "aprobacion", "id": ap["id"], "titulo": titulo, "mensaje": mensaje})
        fin = time.time() + SEGUNDOS_APROBACION
        try:
            while time.time() < fin:
                estado = (avisos.APROBACIONES.get(ap["id"]) or {}).get("estado", "no")
                if estado != "pendiente":
                    self.gen.emitir({"t": "aprobada" if estado == "si" else "rechazada", "id": ap["id"]})
                    return estado == "si"
                await asyncio.sleep(0.7)
        except asyncio.CancelledError:
            # chat detenido mientras esperaba: si no, seguia "pendiente" en Trabajos y se podia aprobar algo que nadie
            # va a correr
            if (avisos.APROBACIONES.get(ap["id"]) or {}).get("estado") == "pendiente":
                avisos.APROBACIONES[ap["id"]]["estado"] = "no"
            raise
        if ap["id"] in avisos.APROBACIONES:
            avisos.APROBACIONES[ap["id"]]["estado"] = "no"
        self.gen.emitir({"t": "rechazada", "id": ap["id"], "vencida": True})
        return False


def _guardar_medio(datos: bytes, ext: str) -> dict:
    """Guarda un archivo generado en mediosDir (sale en la galeria) y devuelve el adjunto para el chat."""
    carpeta = carpeta_ia("mediosDir", "medios")
    carpeta.mkdir(parents=True, exist_ok=True)
    nombre = f"chat_{time.strftime('%Y%m%d-%H%M%S')}_{uuid.uuid4().hex[:6]}.{ext}"
    (carpeta / nombre).write_bytes(datos)
    tipo = "imagen" if ext in ("png", "jpg", "jpeg", "webp") else "video" if ext in ("mp4", "webm") else "audio"
    return {"tipo": tipo, "nombre": nombre, "url": f"/medios/archivo/{nombre}"}


_RE_DATA_URI = re.compile(r"data:([\w/+.-]+);base64,([A-Za-z0-9+/=]+)")
_EXT_MIME = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "video/mp4": "mp4", "video/webm": "webm",
             "audio/mpeg": "mp3", "audio/flac": "flac", "audio/wav": "wav", "audio/ogg": "ogg"}


def _capturador(ctx: ContextoChat, adjuntos: list, ext: str = "png"):
    """Emisor con el formato de Open WebUI: pasa los avisos al chat y guarda las imagenes/videos que llegan."""
    async def emisor(ev: dict) -> None:
        tipo, data = ev.get("type"), ev.get("data") or {}
        if tipo == "status" and data.get("description"):
            ctx.aviso(str(data["description"]))
        elif tipo == "files":
            for f in data.get("files") or []:
                m = _RE_DATA_URI.match(str(f.get("url") or ""))
                if m:
                    adjuntos.append(_guardar_medio(base64.b64decode(m.group(2)), _EXT_MIME.get(m.group(1), ext)))
        elif tipo == "embeds":
            for html in data.get("embeds") or []:
                for mime, b64 in _RE_DATA_URI.findall(str(html)):
                    adjuntos.append(_guardar_medio(base64.b64decode(b64), _EXT_MIME.get(mime, ext)))
    return emisor


def _mensajes_del_chat(ctx: ContextoChat) -> list:
    """El chat como lo ve el modelo (las imagenes subidas van como data: URI): editar_imagen busca ahi la ultima."""
    try:
        return mensajes_para_modelo(ctx.chat, chat_mensajes(ctx.chat["id"]))
    except Exception:
        return []


async def _imagen(ctx: ContextoChat, a: dict, editar: bool = False) -> tuple[str, list]:
    adjuntos: list = []
    nucleo = _nucleo_comfy()
    if editar:
        res = await nucleo.editar_imagen(str(a.get("instruccion") or ""), str(a.get("workflow") or ""),
                                         __messages__=_mensajes_del_chat(ctx), __event_emitter__=_capturador(ctx, adjuntos))
    else:
        res = await nucleo.generar_imagen(str(a.get("prompt") or ""), str(a.get("workflow") or ""),
                                          int(a.get("ancho") or 0), int(a.get("alto") or 0), __messages__=None,
                                          __event_emitter__=_capturador(ctx, adjuntos), loras=str(a.get("loras") or ""),
                                          cantidad=int(a.get("cantidad") or 1),
                                          prompts=a.get("prompts") if isinstance(a.get("prompts"), list) else None)
    if adjuntos:
        res = (("Imagen lista: el usuario ya la ve" if len(adjuntos) == 1 else f"{len(adjuntos)} imagenes listas: el usuario ya las ve")
               + " en el chat. No las repitas ni pongas enlaces; comenta en una o dos lineas. " + res.split(":", 1)[-1][:200])
    return res, adjuntos


async def _video(ctx: ContextoChat, a: dict) -> tuple[str, list]:
    """Genera un video con ComfyUI (Wan 2.2) o MiniMax H3 (a traves del orquestador).
    Devuelve el texto para el modelo y los adjuntos del video para mostrarlos en el chat."""
    adjuntos: list = []
    emisor = _capturador(ctx, adjuntos, "mp4")
    nucleo = _nucleo_comfy()
    res = await nucleo.generar_video(
        str(a.get("prompt") or ""),
        segundos=int(a.get("segundos") or 5),
        calidad=str(a.get("calidad") or "normal"),
        desde_imagen=bool(a.get("desde_imagen") or False),
        __messages__=_mensajes_del_chat(ctx),            # 02-11: con None ignoraba la imagen subida al chat
        __event_emitter__=emisor,
        motor=str(a.get("motor") or "h3"),
        escenas=str(a.get("escenas") or ""),
        voz_personajes=str(a.get("voz_personajes") or ""),
        narracion=str(a.get("narracion") or ""),
        voz_narrador=str(a.get("voz_narrador") or ""),
        turbo=bool(a.get("turbo") if a.get("turbo") is not None else True),
        escalar=bool(a.get("escalar") or False),
        borrador=bool(a.get("borrador") or False))
    return res, adjuntos

async def _voz(ctx: ContextoChat, a: dict) -> tuple[str, list]:
    texto = str(a.get("texto") or "").strip()
    if not texto:
        return "Falta el texto.", []
    voz = str(a.get("voz") or "")
    segs = segmentos_narracion(texto, voz)
    for x in segs:
        if x["voz"] == voz and a.get("estilo") and not x.get("estilo"):
            x["estilo"] = str(a["estilo"])
    r = await pedir_voz("/tts", {"segmentos": segs, "idioma": "es"}, ctx.aviso)
    adj = {"tipo": "audio", "nombre": r["archivo"], "url": f"/voz/archivo/{r['archivo']}"}
    return f"Audio listo ({r.get('segundos', '?')} s): el usuario ya lo puede escuchar en el chat.", [adj]


def _ultimo_adjunto(ctx: ContextoChat, tipos: tuple) -> str:
    """Ruta del ultimo audio/video/imagen que el usuario subio a este chat ('' si no hay)."""
    try:
        filas = chat_mensajes(ctx.chat["id"])
    except Exception:
        return ""
    for f in reversed(filas):
        for x in reversed((f.get("extra") or {}).get("adjuntos") or []):
            if x.get("tipo") in tipos and x.get("archivo"):
                return ruta_adjunto(x)
    return ""


async def _medios(ctx: ContextoChat, a: dict) -> tuple[str, list]:
    """Las acciones de medios.py (las mismas de la app y de Open WebUI), corridas aqui sin pasar por la API."""
    import medios as m
    m._recargar_si_cambio()
    m = sys.modules["medios"]
    accion = str(a.get("accion") or "").strip().lower()
    if accion not in m.ACCIONES:                          # "clon_voz", "transcripcion"...: el nombre parecido
        import difflib
        accion = (difflib.get_close_matches(accion, list(m.ACCIONES), n=1, cutoff=0.6) or [accion])[0]
    fn = m.ACCIONES.get(accion)
    if not fn or accion == "cancelar":
        return f"Accion desconocida '{accion}'. Hay: {', '.join(k for k in m.ACCIONES if k != 'cancelar')}.", []
    d = {k: v for k, v in a.items() if k != "accion" and v not in (None, "")}
    if accion not in ("descargar", "borrar_voz") and not d.get("archivo"):
        d["archivo"] = _ultimo_adjunto(ctx, ("imagen",) if accion == "modelo_3d" else ("audio", "video"))
        if not d["archivo"]:
            return ("No hay ningun audio o video adjunto en este chat. Pidele al usuario que lo suba con el clip, que "
                    "pegue un enlace (accion descargar) o que te diga la ruta en el PC.", [])
    ctx.aviso(f"Medios: {accion}")
    try:
        if asyncio.iscoroutinefunction(fn):
            res = await fn(d, ctx.aviso)
        else:
            res = await asyncio.to_thread(fn, d, ctx.aviso)
    except Exception as e:
        return f"Error en {accion}: {e}", []
    adjuntos = list(res.get("archivos") or [])          # la transcripcion .txt tambien: para bajarla
    texto = str(res.get("texto") or "")
    if len(texto) > 40000:
        texto = texto[:40000] + "\n[... cortado: el texto completo esta en el .txt]"
    rutas = ", ".join(str(m.carpeta() / x["nombre"]) for x in res.get("archivos") or [])
    return (texto + (f"\nArchivos (el usuario ya los ve en el chat; para seguir usa su ruta): {rutas}" if rutas else "")), adjuntos


RX_SERVIDOR_SUELTO = re.compile(r"(^|[\s;|&(])(nohup|setsid|disown)(?=[\s;|&)]|$)")


async def _comando(ctx: ContextoChat, a: dict) -> str:
    esp = await asyncio.to_thread(ctx.espacio)
    comando = str(a.get("comando") or "").strip()
    carpeta = carpeta_comando(esp, a, ctx.chat)
    if not comando:
        return "Falta el comando."
    if esp.comando_bloqueado(comando):
        return "Bloqueado: borrar no esta permitido y NO se corrio nada de este comando. No lo reintentes: repitelo sin el borrado; si algo estorba, muevelo a para-borrar/ en el proyecto y avisale al usuario."
    if RX_SERVIDOR_SUELTO.search(comando):              # 28-10: colgaba 10 min por intento (app de inversiones, 2 veces)
        return ("No lo corri: nohup/setsid/disown dejan un servidor vivo y el comando se queda esperando hasta cortarse "
                "por tiempo (10 min). Para VER la app: mirar_web con 'servidor' (la levanta, captura y la cierra). Para "
                "probar su API: en UN comando, `servidor & PID=$!; sleep 3; curl ...; kill $PID` (sin nohup/setsid/disown).")
    sin_encierro = hc_exige_permiso()                    # Windows: no hay con que encerrarlo, pregunta siempre
    try:
        cwd = esp.ruta(carpeta)
    except ValueError as e:
        return f"Error: {e}"
    if esp.necesita_clave(comando):                      # sudo: la terminal en el PC es el permiso (y ahi va la clave)
        return await _con_clave(ctx, comando, cwd)
    siempre = esp.pide_permiso_siempre(comando, ctx.automatico() and esp.senales_encerradas())
    aprobado = False                     # una persona aprobo ESTE comando: corre sin encierro (encierro.py)
    if siempre or sin_encierro or a.get("pedir_permiso") is True or (
            not esp.comando_seguro(comando) and not esp.carpeta_libre(cwd) and not ctx.automatico()):
        titulo = "Ejecutar comando (cambia el sistema)" if siempre else "Ejecutar comando"
        if not await ctx.pedir_permiso(titulo, f"Carpeta: {cwd}\n\n{comando}"):
            return ("El usuario no aprobo el comando (o no contesto a tiempo). No lo repitas igual: sigue por otro camino "
                    "o explicale que necesitas y por que.")
        aprobado = True
    ctx.aviso(f"Ejecutando: {comando[:80]}")
    procesos: list = []
    try:
        return await asyncio.to_thread(esp.ejecutar, comando, carpeta, procesos.append, not aprobado)
    except asyncio.CancelledError:
        # detenido desde la app: antes el comando seguia corriendo (hasta segundosComando) aunque el chat ya dijera
        # "detenido"; un npm install o un servidor de prueba quedaban vivos sin que nadie los viera
        for pr in procesos:
            esp.matar_comando(pr)
        raise


SEGUNDOS_TERMINAL = 900


async def _con_clave(ctx: ContextoChat, comando: str, cwd) -> str:
    """Abre una terminal en el escritorio con el comando; espera a que el usuario lo corra (con su contrasena) o lo cancele."""
    d = await asyncio.to_thread(abrir_terminal_usuario, comando, cwd, "lo pidio el chat")
    if d is None:
        return ("Este comando necesita la contrasena del usuario y no hay escritorio donde abrirle una terminal (seguro "
                "esta en el celular). Dale el comando exacto para que lo corra el en el PC y dile que te avise.")
    ctx.aviso("Abri una terminal en el PC: revisa el comando, aprieta Enter y pon tu contrasena (Ctrl+C cancela)")
    fin = time.time() + SEGUNDOS_TERMINAL
    while time.time() < fin:
        if (d / "codigo").exists():
            cod = (d / "codigo").read_text(encoding="utf-8-sig").strip()
            if cod == "cancelado":
                return "El usuario cancelo el comando en la terminal. No lo repitas igual: preguntale que prefiere."
            try:
                txt = (d / "salida.txt").read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                txt = ""
            return f"[codigo {cod}, corrido por el usuario en su terminal]\n" + (txt[-6000:] or "(sin salida)")
        await asyncio.sleep(1)
    return ("El usuario no corrio el comando en 15 minutos (la terminal sigue abierta en el PC). Avisale que esta "
            "esperando su contrasena o preguntale si prefiere otra cosa.")


async def ejecutar_herramienta_chat(ctx: ContextoChat, nombre: str, a: dict) -> tuple[str, list]:
    """Corre una herramienta pedida por el modelo. Devuelve (texto para el modelo, adjuntos para mostrar)."""
    grupos = set(ctx.chat.get("herramientas") or [])
    if nombre == "activar_herramientas":
        pedidos = {g.strip() for g in str(a.get("grupos") or "").split(",")} & (set(GRUPOS_CHAT) - {"auto"})
        if not pedidos:
            return f"Grupos validos: {', '.join(g for g in GRUPOS_CHAT if g != 'auto')}.", []
        ctx.extra |= pedidos
        return f"Activadas: {', '.join(sorted(pedidos))}. Ya puedes usarlas en tu proximo paso.", []
    if nombre == "ver_skill" and "archivos" not in grupos:
        return _hc().Espacio(None).ver_skill(str(a.get("nombre") or "")), []
    if nombre == "investigar" and "web" in grupos:
        import web_nucleo
        consultas = web_nucleo.separar_busquedas(a.get("busquedas"))

        async def avisar(t):
            ctx.aviso(t)
        cfg = leer_config()
        return await web_nucleo.investigar(str(a.get("pregunta") or ""), consultas, int(cfg.get("webPaginas", 4)),
                                           2500, str(cfg.get("searxng") or ""), avisar), []
    if nombre == "leer_pagina" and "web" in grupos:
        import web_nucleo
        ctx.aviso(f"Leyendo {str(a.get('url'))[:80]}")
        return await web_nucleo.leer_enfocado(str(a.get("url") or ""), str(a.get("enfoque") or "")), []
    if nombre == "calcular":
        return await herramienta_calcular(ctx, a)
    if nombre in ("buscar_mis_archivos", "leer_mi_archivo"):
        ctx.aviso("Buscando en tus carpetas" if nombre == "buscar_mis_archivos" else f"Leyendo {str(a.get('ruta'))[:80]}")
        return await herramienta_mis_archivos(nombre, a), []
    if nombre in ("recordar", "olvidar") and memoria_activa():
        return await herramienta_memoria(ctx, nombre, a), []
    if nombre == "ejecutar_comando" and "terminal" in grupos:
        return await _comando(ctx, a), []
    if nombre == "generar_imagen" and "imagen" in grupos:
        return await _imagen(ctx, a)
    if nombre == "editar_imagen" and "imagen" in grupos:
        return await _imagen(ctx, a, editar=True)
    if nombre == "ver_guias_imagen" and "imagen" in grupos:
        n = _nucleo_comfy()
        return (await n.listar_workflows_de_imagen()) + "\n\n" + (await n.listar_loras()), []
    if nombre == "generar_video" and "video" in grupos:
        return await _video(ctx, a)
    if nombre == "leer_en_voz_alta" and "voz" in grupos:
        return await _voz(ctx, a)
    if nombre == "medios" and "medios" in grupos:
        return await _medios(ctx, a)
    if nombre == "ejecutar_verificacion" and "archivos" in grupos:
        # mismas reglas que la terminal: lo de solo lectura y los proyectos con acceso completo corren directo, lo
        # demas pide permiso (antes se rechazaba sin preguntar y el modelo daba vueltas probando variantes)
        return await _comando(ctx, a), []
    if "archivos" in grupos:
        hc = _hc()
        if any(e["function"]["name"] == nombre for e in hc.ESQUEMAS_DELEGADO + [hc.ESQUEMA_VERIFICAR]):
            esp = await asyncio.to_thread(ctx.espacio)
            detalle = a.get("ruta") or a.get("patron") or a.get("rutas") or a.get("mensaje") or ""
            ctx.aviso(f"{nombre} {str(detalle)[:80]}")
            if nombre in ("editar_archivo", "escribir_archivo", "git_restaurar", "deshacer_cambio"):
                destino = str(a.get("ruta") or a.get("archivo") or "")
                try:
                    libre = esp.carpeta_libre(esp.ruta(destino or "."))
                except ValueError as e:
                    return f"Error: {e}", []
                if not libre and not ctx.automatico() and not await ctx.pedir_permiso("Cambiar archivo", f"{nombre}: {destino}"):
                    return "El usuario no aprobo el cambio. Explicale que querias cambiar y por que.", []
            carpeta = carpeta_comando(ctx.espacio(), {}, ctx.chat)
            return await asyncio.to_thread(hc.despachar, esp, nombre, a, None, carpeta), []
    return f"La herramienta '{nombre}' no esta activa en este chat.", []


@app.get("/api/chats-herramientas")
async def api_chat_grupos():
    return {"grupos": GRUPOS_CHAT, "preguntaTodo": hc_exige_permiso()}
