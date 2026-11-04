"""Parte de orquestador.py: que lo que el modelo usa y cuenta calce con lo que paso de verdad (02-11).

- La imagen a animar o editar es la ULTIMA del chat, subida o generada. Antes ganaba cualquier imagen subida, aunque
  hubiera una generada despues, y sin imagen en el chat se usaba la ultima generada en OTRO chat.
- El modelo recibe el prompt con que se genero la imagen, para no describir otra cosa.
- registros/videos.jsonl: una linea por video con lo que tardo cada etapa, para buscar causas con el uso real.
- /api/curador/preguntar: hace ahora la pregunta de cambiar de rol (igual pide aprobacion).

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

VIDEOS_LOG = LOGDIR / "videos.jsonl"
# 02-11: "a cuanto esta el dolar" o "cuanto cuesta X" no activaban la web e iban al modelo de chat, que solo podia inventar.
# Con la web activa responde el investigador, que no es sin filtros.
RX_DATOS_ACTUALES = (r"\b(a cu[aá]nto est[aá]\w*|cu[aá]nto (cuestan?|valen?|salen?)|precios?|d[oó]lar\w*|euro|uf|utm|"
                     r"bitcoin|qui[eé]n (gan[oó]|manda|es (el|la) (president\w*|ministr\w*|due[nñ]\w*|ceo))|"
                     r"cu[aá]ndo (sale|sali[oó]|estrena\w*|juega)|qu[eé] pas[oó] (ayer|hoy|esta semana)|estrenos?)\b")
PISTAS_HERRAMIENTAS["web"] += "|" + RX_DATOS_ACTUALES
PISTAS_HERRAMIENTAS["medios"] += r"|\b(cant[ae]\w*|cover|con la voz de|ponle la voz)\b"     # cambiar_voz (RVC, medios.py)


def carpeta_comando(esp, a: dict, chat: dict) -> str:
    """La pedida o la del chat. 02-11: si la del chat no esta permitida, los archivos iban a la carpeta base pero los
    comandos fallaban con "fuera de las carpetas permitidas": ahora trabajan los dos en el mismo lugar."""
    if a.get("carpeta"):
        return str(a["carpeta"])
    try:
        esp.ruta(str(chat.get("carpeta") or "."))
        return str(chat.get("carpeta") or ".")
    except ValueError:
        return "."


def ultima_imagen_chat(filas: list) -> Path | None:
    medios = carpeta_ia("mediosDir", "medios")
    for f in reversed(filas):
        for a in reversed((f.get("extra") or {}).get("adjuntos") or []):
            if a.get("tipo") != "imagen":
                continue
            ruta = medios / "subidas" / Path(a["archivo"]).name if a.get("archivo") else medios / Path(str(a.get("nombre"))).name
            if ruta.is_file():
                return ruta
    return None


_mensajes_sin_ultima = _mensajes_del_chat


def _mensajes_del_chat(ctx) -> list:
    """El chat, mas un mensaje final con su ultima imagen (lo primero que mira _ultima_imagen). No se guarda."""
    msgs = _mensajes_sin_ultima(ctx)
    try:
        ruta = ultima_imagen_chat(chat_mensajes(ctx.chat["id"]))
    except Exception:
        ruta = None
    if ruta:
        pedido = next((texto_de(m.get("content")) for m in reversed(msgs) if m.get("role") == "user"), "")
        mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(ruta.suffix.lower(), "image/png")
        url = f"data:{mime};base64," + base64.b64encode(ruta.read_bytes()).decode()
        msgs = [*msgs, {"role": "user", "content": [{"type": "text", "text": pedido},
                                                    {"type": "image_url", "image_url": {"url": url}}]}]
    return msgs


def _trae_imagen(msgs: list) -> bool:
    return any(isinstance(m.get("content"), list) and any(isinstance(p, dict) and p.get("type") == "image_url" for p in m["content"])
               for m in msgs)


_video_con_otra = _video
_imagen_con_otra = _imagen
SIN_IMAGEN = "No hay ninguna imagen en este chat. Pidele al usuario que suba una, o genera una primero."


async def _video(ctx, a: dict) -> tuple[str, list]:
    if a.get("desde_imagen") and not _trae_imagen(_mensajes_del_chat(ctx)):
        return SIN_IMAGEN, []
    return await _video_con_otra(ctx, a)


async def _imagen(ctx, a: dict, editar: bool = False) -> tuple[str, list]:
    if editar and not _trae_imagen(_mensajes_del_chat(ctx)):
        return SIN_IMAGEN, []
    res, adjuntos = await _imagen_con_otra(ctx, a, editar)
    usado = str(a.get("instruccion") if editar else a.get("prompt") or "").strip()
    if adjuntos and usado:
        res += f" Prompt usado (cuenta solo esto al usuario): {usado[:600]}"
    return res, adjuntos


def fila_video(carpeta: Path, d: dict) -> dict:
    of, pasadas = d.get("offload") or {}, d.get("sampling_passes") or []
    pasos = [[round(x, 1) for x in p.get("step_seconds") or [] if x] for p in pasadas]
    disco = [((m.get("process_delta") or {}).get("read_bytes") or 0) for m in (d.get("sampling_memory") or {}).get("steps") or []]
    ram = (((d.get("first_pass_policy") or {}).get("profile") or {}).get("policy") or {}).get("hardware", {}).get("ram_available")
    return {"fecha": time.strftime("%Y-%m-%d"), "hora": ahora(), "carpeta": carpeta.name,
            "pasos": pasos, "bloquesFijos": of.get("pinned_layer_count"), "bloquesMovidos": of.get("streamed_layer_count"),
            "discoGBporPaso": round(sum(disco[1:] or disco) / max(1, len(disco[1:] or disco)) / 2**30, 1) if disco else None,
            "ramLibreGB": round(ram / 2**30, 1) if ram else None,
            "cargaEnCache": d.get("resident_engine_cache_hit"), "carga": d.get("load_seconds"),
            "muestreo": d.get("sample_seconds"), "decodificar": d.get("decode_save_seconds"), "trabajo": d.get("work_seconds")}


_resumen_motor_sin_log = resumen_motor_h3


def resumen_motor_h3(carpeta: Path, nombre: str = "video.mp4") -> str:
    try:
        f = carpeta / (Path(nombre).stem + ".engine.json")
        d = leer_json(f, {}) if f.is_file() else {}
        if d:
            with open(VIDEOS_LOG, "a", encoding="utf-8") as s:
                s.write(json.dumps(fila_video(carpeta, d), ensure_ascii=False) + "\n")
    except Exception as e:
        gestor.evento(f"No pude anotar el video: {e}"[:160])
    return _resumen_motor_sin_log(carpeta, nombre)


@app.post("/api/curador/preguntar")
async def api_curador_preguntar(request: Request):
    """Pregunta ahora si cambiar de rol: el cambio solo ocurre si la persona lo aprueba."""
    d = await request.json()
    mid, rol = str(d.get("modelo") or ""), str(d.get("rol") or "")
    if mid not in {m["id"] for m in leer_modelos()} or rol not in leer_config()["roles"]:
        return JSONResponse({"error": "modelo o rol desconocido"}, status_code=400)
    p = {"rol": rol, "texto": str(d.get("texto") or f"Prueba: usar {mid} como {rol}")[:600], "proxima": 0}
    anotar_propuesta(mid, rol, p["texto"])
    _preguntando_propuesta.add(mid)
    _en_fondo(preguntar_propuesta(mid, p))
    return {"ok": True}


# 02-11: "describeme a Luffy" iba de memoria a Bonsai, que acierta lo basico e inventa los detalles con la misma seguridad
# (un rap de Freezer traia "forma 0" y "Lich"). Esas preguntas de datos activan la web, salvo en chats de imagenes o de
# contenido adulto: ahi sigue el modelo de chat, y lo adulto se detecta por palabras, asi que no siempre va a acertar.
RX_DATOS_DE_ALGUIEN = re.compile(
    r"\b(descr[ií]be(me)? a|qui[eé]n (es|era|fue)\b(?! (mi|tu|mejor|peor)\b)|cu[eé]nta(me)? (de|sobre)\b(?! ti\b)|"
    r"cu[eé]nta(me)? la historia de|qu[eé] sabes (de|sobre)|qu[eé] (poderes|habilidades) tiene)\b")
RX_ADULTO = re.compile(r"\b(nsfw|hentai|ecchi|porno?|er[oó]tic\w*|sensual\w*|sexy|sexo|sexual\w*|desnud\w*|lencer\w*|tetas?|"
                       r"pechos?|pechugon\w*|culo|caderas?|muslos?|voluptuos\w*|caliente)\b")
_grupos_sin_datos = grupos_efectivos


def grupos_efectivos(chat: dict, filas: list, extra: set | None = None) -> set:      # noqa: F811
    grupos = _grupos_sin_datos(chat, filas, extra)
    if "auto" not in (chat.get("herramientas") or []) or "web" in grupos or "imagen" in grupos:
        return grupos
    del_usuario = [f for f in filas if f.get("rol") == "user"]
    if not del_usuario or (del_usuario[-1].get("extra") or {}).get("adjuntos"):
        return grupos
    ultimo = str(del_usuario[-1].get("contenido") or "").lower()
    recientes = " ".join(str(f.get("contenido") or "") for f in del_usuario[-6:]).lower()
    if RX_DATOS_DE_ALGUIEN.search(ultimo) and not RX_ADULTO.search(recientes):
        return grupos | {"web"}
    return grupos


# 02-11, chat real: con la web activa, Swift igual respondio "describeme a Luffy" de memoria ("sombrero rojo", "botas rojas").
# Tener la herramienta no basta: se le pide buscar al final del ultimo mensaje (no se guarda, como la pista de skills).
PISTA_BUSCAR = ("\n\n[Mensaje del sistema: esto es un dato que se puede comprobar. Antes de responder buscalo con investigar y "
                "cuenta solo lo que encuentres; si algo no aparece, dilo.]")
_pista_sin_buscar = pista_skills


def pista_skills(mensajes: list, filas: list) -> None:      # noqa: F811
    _pista_sin_buscar(mensajes, filas)
    ult = next((m for m in reversed(mensajes) if m.get("role") == "user"), None)
    pedido = next((str(f.get("contenido") or "").lower() for f in reversed(filas) if f.get("rol") == "user"), "")
    if not ult or not (RX_DATOS_DE_ALGUIEN.search(pedido) or re.search(RX_DATOS_ACTUALES, pedido)):
        return
    if "web" not in grupos_efectivos({"herramientas": ["auto"]}, filas):    # chat adulto o de imagenes: sigue sin web
        return
    if isinstance(ult.get("content"), list):
        ult["content"] = [*ult["content"], {"type": "text", "text": PISTA_BUSCAR}]
    elif isinstance(ult.get("content"), str):
        ult["content"] += PISTA_BUSCAR


# 02-11: los modelos dicen haber hecho cosas que no hicieron y citan paginas que no abrieron. Esto no juzga la verdad de lo que
# dicen: solo compara enlaces y acciones con lo que muestra el historial, y le pide corregir una vez por mensaje.
_ACCIONES_DICHAS = (
    (r"\b(lo |te lo )?le[ií] en voz alta\b|\bte lo le[ií]\b", {"leer_en_voz_alta"}, "que lo leiste en voz alta"),
    (r"\b(generé|creé|hice|edité) (la |una |tu |esta |esa )?imagen\b", {"generar_imagen", "editar_imagen"}, "que hiciste una imagen"),
    (r"\b(generé|creé|hice) (el |un |tu |este |ese )?video\b", {"generar_video", "serie_de_tomas", "medios"}, "que hiciste un video"),
    (r"\b(creé|escribí|guardé|edité|modifiqué|cambié|corregí|actualicé) (el|los|un|tu|la|las) (archivos?|scripts?|c[oó]digo)\b",
     {"escribir_archivo", "editar_archivo", "deshacer_cambio", "ejecutar_comando"}, "que cambiaste archivos"),
    (r"\b(ejecuté|corrí) (el |los |un |unos |las |tus )?(comandos?|tests?|pruebas?|scripts?)\b|\b(instalé|desinstalé)\b",
     {"ejecutar_comando", "ejecutar_verificacion", "instalar_modelo", "instalar_lora"}, "que corriste comandos o instalaste algo"),
    (r"\b(busqué|investigué) en (internet|la web)\b|\bseg[uú]n lo que busqué\b",
     {"investigar", "leer_pagina", "leer_pagina_web", "mirar_web"}, "que buscaste en internet"),
)
_URL_LOCAL = re.compile(r"^(localhost|127\.|0\.0\.0\.0|192\.168\.|10\.|[^/]*\.ts\.net)")


def _url_corta(url: str) -> str:
    return re.sub(r"^www\.", "", re.sub(r"^https?://", "", url, flags=re.I)).rstrip("/").lower()


def revisar_respaldo(texto: str, filas: list) -> str:
    """El mensaje para que el modelo corrija lo que dijo, o '' si calza con el historial. Lo de los bloques de codigo no cuenta."""
    visible = re.sub(r"`[^`\n]*`", " ", re.sub(r"```.*?```", " ", texto or "", flags=re.S))
    respaldo = "\n".join(str(f.get("contenido") or "") for f in filas if f.get("rol") in ("tool", "user")).lower()
    respaldo = re.sub(r"https?://(www\.)?", "", respaldo)
    sin_abrir = []
    for u in re.findall(r"https?://[^\s)\]>\"'`,]+", visible, flags=re.I):
        corta = _url_corta(u.rstrip(".;:!?*_"))
        if "/" in corta and not _URL_LOCAL.match(corta) and corta not in respaldo and corta not in sin_abrir:
            sin_abrir.append(corta)
    if sin_abrir:
        return ("(Mensaje del sistema, no del usuario) Mencionaste enlaces que no salieron de ninguna herramienta ni del usuario: "
                f"{', '.join(sin_abrir[:3])}. Puede que no existan. Abrelos con una herramienta, o responde de nuevo sin ellos y di "
                "que no los comprobaste. No expliques este mensaje.")
    usuarios = [i for i, f in enumerate(filas) if f.get("rol") == "user"]
    desde = usuarios[-2] if len(usuarios) > 1 else 0
    usadas = {(f.get("extra") or {}).get("nombre") for f in filas[desde:] if f.get("rol") == "tool"}
    minusculas = visible.lower()
    for rx, herramientas, que in _ACCIONES_DICHAS:
        if re.search(r"(?<!no )(?<!nunca )(?:" + rx + ")", minusculas) and not usadas & herramientas:
            return (f"(Mensaje del sistema, no del usuario) Dijiste {que}, pero en estos ultimos mensajes no se uso ninguna herramienta "
                    "para eso. Hazlo ahora con la herramienta que corresponde, o responde de nuevo diciendo que no lo hiciste. "
                    "No expliques este mensaje.")
    return ""


# 02-11, chat real: con la voz "primo" ya entrenada, el modelo pidio una muestra para clonarla: no sabia que existia.
_pista_sin_voces = pista_skills
RX_PIDE_VOZ_CANTADA = re.compile(r"\b(cant[ae]\w*|cover|con la voz de|ponle la voz|la voz de (mi|tu|su)|cambi\w+ la voz)\b")


def voces_entrenadas() -> list:
    try:
        return sorted(medios.voces_rvc())
    except Exception:
        return []


def pista_skills(mensajes: list, filas: list) -> None:      # noqa: F811
    _pista_sin_voces(mensajes, filas)
    ult = next((m for m in reversed(mensajes) if m.get("role") == "user"), None)
    pedido = next((str(f.get("contenido") or "").lower() for f in reversed(filas) if f.get("rol") == "user"), "")
    voces = voces_entrenadas() if ult and RX_PIDE_VOZ_CANTADA.search(pedido) else []
    if not voces:
        return
    pista = (f"\n\n[Mensaje del sistema: ya estan entrenadas estas voces para cantar: {', '.join(voces)}. Si piden que una cancion la cante "
             "una de ellas, usa medios accion=cambiar_voz con voz=ese nombre, sin pedir muestras ni clonar. Si es un enlace, primero "
             "accion=descargar con formato=audio. Si es otra persona, explica que hay que entrenarla con entrenar_voz.]")
    if isinstance(ult.get("content"), list):
        ult["content"] = [*ult["content"], {"type": "text", "text": pista}]
    elif isinstance(ult.get("content"), str):
        ult["content"] += pista

