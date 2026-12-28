"""Parte de orquestador.py: pista de skill en el chat propio.

28-10: con las skills nuevas (busqueda-de-empleo, ciencia-de-datos, investigar-bien, redaccion) se probo "revisa mi CV
para una oferta de Data Analyst": el modelo leyo el CV y respondio, pero no abrio la guia (ver_skill es opcional y la
lista solo esta en la descripcion de la herramienta). Ahora, si el mensaje del usuario calza con el tema de una skill
que todavia no se leyo en ese chat, al FINAL del ultimo mensaje (no se guarda; el inicio del prompt no cambia y no
obliga a releer el chat) va "Guia util para esto: X. Leela con ver_skill antes de responder." Hasta 2 por mensaje.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

_ESTE_SISTEMA = (r"(orquestador|klem[ -]?ia|tu (propio )?(c[oó]digo|sistema)|tus (herramientas|roles)|"
                 r"la app de klem|el panel de klem)")     # "klem" sola no: en Chile tambien significa "cosas"
PISTAS_SKILLS = {
    # 02-11: las preguntas sobre el propio sistema se respondian de memoria (va aqui primero: solo 2 pistas por mensaje)
    "orquestador": rf"\b{_ESTE_SISTEMA}\b|\bc[oó]mo funcionas\b|\bpor qu[eé] (cambiaste de modelo|te demoraste|tardaste)\b",
    "orquestador-cambios": rf"\b(agreg|a[nñ]ad|sum|cambi|modific|implement|mejor|arregl|program)\w*\b.*\b{_ESTE_SISTEMA}\b|"
                           rf"\b{_ESTE_SISTEMA}\b.*\b(agreg|a[nñ]ad|cambi|modific|implement|mejor|arregl)\w*\b|"
                           r"\b(agregarte|a[nñ]adirte|programarte)\b",
    # 02-11: con varios pedidos de Linux el modelo nunca la abrio por su cuenta
    "linux-sistema": r"\b(linux|pop!?_?os|cosmic|ubuntu|apt|flatpak|snap|systemctl|sudo|journalctl|wayland|bluetooth|wifi|"
                     r"drivers?|controlador(es)? de|montar|particion\w*|instal(a|ar|ame|arme|arlo|ala)\b(?! (el |un |este |ese )?(modelos?|loras?|mods?)\b)|"
                     r"desinstal\w*|no (me )?(arranca|prende|inicia|abre|funciona (el|la|mi) (audio|sonido|red|internet|pantalla|micr[oó]fono))|"
                     r"se (me )?(cuelga|congela)|espacio en disco|disco lleno|proton|protondb|faugus|heroic|lutris|\.exe|"
                     r"(el |mi |un |este )?juego (no (abre|arranca|inicia|funciona|corre)|se (cierra|crashea|cae)|de windows)|crashea\w*)(?!\w)",
    # 02-11: un rap de Freezer salio con "truca" y "truco" en cada verso, palabras inventadas para que rimara
    "letras-y-rap": r"\b(rap(ea\w*|ero|era)?|freestyle|drill|trap|letras? de (una |la |esa )?canci[oó]n|"
                    r"(haz|hazme|escribe|escribeme|crea|creame|inventa)\s+(una |un |otra |otro )?(canci[oó]n|poema|versos?|rimas?)|"
                    r"en chileno|chilenismos?|modismos?)\b",
    "prompts-videos": r"\b((genera\w*|haz(me)?|crea(me|r)?|quiero|necesito) (un |una |otro )?(video|clip|animaci[oó]n)|"
                      r"anima(r|la|lo|me)?|minimax|h3)\b",
    "busqueda-de-empleo": r"\b(cv|curr[ií]cul\w*|postul\w*|oferta (de trabajo|laboral)|entrevista\w*|reclutador\w*|"
                          r"linkedin|carta de presentaci[oó]n|sueldo l[ií]quido|ats|empleo|pega nueva)\b",
    "ciencia-de-datos": r"\b(pandas|dataframe|sql|dataset|machine learning|modelo predictivo|regresi[oó]n log\w*|"
                        r"power bi|dashboard|an[aá]lisis de datos|eda|kaggle|scikit|sklearn|duckdb|etl)\b",
    "investigar-bien": r"\b(investiga\w*|alternativas? (a|de|para)|cu[aá]l es mejor|compara\w* (precios|opciones|modelos)|"
                       r"averigua\w*)\b",
    "redaccion": r"\b(redact\w*|correo|e-?mail|carta (a|para|de reclamo|formal)|reclamo|escr[ií]be(me|le)? (un|una) "
                 r"(mensaje|correo|texto|carta)|corrige (este|mi) texto)\b",
    "finanzas-personales": r"\b(presupuesto|mis gastos|gasto\w*|cartolas?|estado de cuenta|deudas?|afp|cae|"
                           r"cr[eé]dito\w*|pr[eé]stamo|tarjeta de cr[eé]dito|fondo de emergencia|operaci[oó]n renta|"
                           r"boletas? de honorarios|ahorr\w*|sueldo l[ií]quido)\b",
    "inversiones-personales": r"\b(invert\w*|inversi[oó]n\w*|dep[oó]sito a plazo|fondos? mutuos?|fintual|racional|etf|"
                              r"acciones|bolsa|apv|d[oó]lares|cripto\w*|bitcoin|rentabilidad|portafolio|corredora)\b",
}


if WINDOWS:                                      # la misma pista, con la guia de este sistema
    PISTAS_SKILLS = {("windows-sistema" if k == "linux-sistema" else k):
                     (v.replace(r"\b(linux|", r"\b(windows|winget|powershell|registro|desfragment\w*|linux|") if k == "linux-sistema" else v)
                     for k, v in PISTAS_SKILLS.items()}


def _skills_leidas(filas: list) -> set:
    leidas = set()
    for f in filas:
        for tc in (f.get("extra") or {}).get("tool_calls") or [] if f.get("rol") == "assistant" else []:
            fn = tc.get("function") or {}
            if fn.get("name") == "ver_skill":
                try:
                    leidas.add(str(json.loads(fn.get("arguments") or "{}").get("nombre") or "").removesuffix(".md"))
                except (ValueError, AttributeError):
                    pass
    return leidas


def skills_para(texto: str, filas: list) -> list[str]:
    """Las skills (hasta 2) cuyo tema calza con el texto y que no se leyeron en el chat."""
    t = (texto or "").lower()
    leidas = _skills_leidas(filas)
    try:
        existen = set(_hc().Espacio.lista_skills())
    except Exception:
        existen = set(PISTAS_SKILLS)
    return [s for s, rx in PISTAS_SKILLS.items() if s in existen and s not in leidas and re.search(rx, t)][:2]


def pista_skills(mensajes: list, filas: list) -> None:
    """Agrega la pista al final del ultimo mensaje del usuario (solo para este pedido)."""
    ult = next((m for m in reversed(mensajes) if m.get("role") == "user"), None)
    if not ult:
        return
    # 02-11: los mensajes con imagen son una lista: sin esto "anima esta imagen" nunca recibia la pista
    nombres = skills_para(texto_de(ult.get("content")), filas)
    if not nombres:
        return
    pista = f"\n\n[Guia util para esto: {', '.join(nombres)}. Leela con ver_skill antes de responder.]"
    if isinstance(ult.get("content"), list):
        ult["content"] = [*ult["content"], {"type": "text", "text": pista}]
    elif isinstance(ult.get("content"), str):
        ult["content"] += pista


_video_sin_revisar = _video


async def _video(ctx, a: dict) -> tuple[str, list]:
    """02-11: un modelo mando prompt="prompt" y H3 gasto 7 min en una escena inventada. Antes de ocupar la tarjeta se
    exige una descripcion real, y el modelo recibe el prompt usado para no contar algo distinto de lo que se genero."""
    prompt = str(a.get("prompt") or "").strip()
    if len(prompt.split()) < 3:
        return ("No genere nada: 'prompt' debe ser la descripcion real de la escena, en ingles (escena, accion, camara "
                "y sonido), no una palabra suelta. Vuelve a llamar con la descripcion completa."), []
    res, adjuntos = await _video_sin_revisar(ctx, a)
    return (f"{res} Prompt usado (cuenta solo esto al usuario): {prompt[:600]}" if adjuntos else res), adjuntos
