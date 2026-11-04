"""Parte de orquestador.py: los temas delicados no pasan por modelos "sin filtros".

28-10: el usuario: "prefiero que cosas delicadas no pasen por las versiones sin filtros". Sus chats usan Bonsai 2 27B
sin filtros (elegido a mano, no "auto"). Los modelos abliterated pierden parte del entrenamiento de cuidado y a veces
son mas descuidados en general. Si el pedido va a un modelo sin filtros y la conversacion reciente (ultimos 6 mensajes
del usuario) toca plata, salud, temas legales o datos sensibles, se desvia al rol "rolDelicado" de orquestador.json
(por defecto el constructor: Tiel, que no es sin filtros); si ese tambien lo fuera, al primer rol que no lo sea.
Apagar: "delicadoSinFiltros": false. Lo usa el proxy (parte 05) al elegir el modelo de cada pedido.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

RX_SIN_FILTROS = re.compile(r"abliterat|uncensor|unfilter|sin filtros|heretic|unaligned|nsfw", re.I)
TEMAS_DELICADOS = {
    "plata": r"\b(cartolas?|estado de cuenta|deudas?|cr[eé]ditos?|pr[eé]stamos?|hipotec\w*|tarjetas? de cr[eé]dito|"
             r"invert\w*|inversi[oó]n\w*|ahorr\w*|sueldo|liquidaci[oó]n de sueldo|impuestos?|sii|afp|apv|cae|"
             r"cuenta (corriente|rut|vista)|fondos? mutuos?|dep[oó]sito a plazo|presupuesto|mis gastos|finanzas)\b",
    "salud": r"\b(s[ií]ntomas?|dolor\w*|medicament\w*|remedios?|dosis|diagn[oó]stic\w*|enfermedad\w*|m[eé]dic[oa]s?|"
             r"embaraz\w*|depresi[oó]n|ansiedad|suicid\w*|autolesi\w*|terapia|psic[oó]log\w*|psiqui\w*|"
             r"ex[aá]men(es)? de sangre|presi[oó]n arterial|alergi\w*)\b",
    "legal": r"\b(abogad\w*|demanda\w*|contrato|finiquito|despid\w*|juicio|denuncia\w*|tribunal\w*|"
             r"inspecci[oó]n del trabajo|sernac|herencia|testamento|pensi[oó]n de alimentos)\b",
    "datos sensibles": r"\b(contrase[nñ]as?|clave (de|del) (banco|tarjeta|correo)|\brut\b|pasaporte|carnet|"
                       r"c[eé]dula de identidad|n[uú]mero de tarjeta)\b",
}


def es_sin_filtros(m: dict | None) -> bool:
    if not m:
        return False
    if "sinFiltros" in m:
        return bool(m["sinFiltros"])
    return bool(RX_SIN_FILTROS.search(" ".join(str(m.get(k) or "") for k in ("id", "nombre", "archivo"))))


def tema_delicado(cuerpo: dict) -> str:
    """El primer tema delicado de los ultimos 6 mensajes del usuario ('' si no hay)."""
    textos = [texto_de(x.get("content")) for x in (cuerpo.get("messages") or []) if x.get("role") == "user"][-6:]
    t = " ".join(textos).lower()
    if any(mk in t for mk in MARCAS_TAREA_INTERNA) and len(textos) == 1:
        return ""                                       # titulo/etiquetas: lo hace el modelo que ya esta cargado
    return next((tema for tema, rx in TEMAS_DELICADOS.items() if re.search(rx, t)), "")


def desviar_si_delicado(m: dict | None, cuerpo: dict, etiqueta: str) -> tuple[dict | None, str]:
    cfg = leer_config()
    if not m or not cfg.get("delicadoSinFiltros", True) or not es_sin_filtros(m):
        return m, etiqueta
    tema = tema_delicado(cuerpo)
    if not tema:
        return m, etiqueta
    # 28-10: programar una app de inversiones no es "tu plata": la regla es para asuntos personales del usuario
    ultimo = next((texto_de(x.get("content")) for x in reversed(cuerpo.get("messages") or []) if x.get("role") == "user"), "")
    if nombres_herramientas(cuerpo) - HERRAMIENTAS_SIN_CODIGO or es_de_codigo(ultimo.lower()) or \
            re.search(r"(?i)\b(proyecto|app|aplicaci[oó]n|c[oó]digo|programa\w*|p[aá]gina web)\b", ultimo):
        return m, etiqueta
    roles = cfg.get("roles") or {}
    destino = gestor.resolver(cfg.get("rolDelicado") or "constructor")
    if not destino or es_sin_filtros(destino):
        destino = next((x for r in ("constructor", "revisor", "arquitecto", "rapido", "investigador")
                        if roles.get(r) and (x := gestor.resolver(roles[r])) and not es_sin_filtros(x)), None)
    if not destino:
        return m, etiqueta
    getattr(gestor, "evento", print)(f"Tema delicado ({tema}): no va a {m['nombre']} (sin filtros); responde {destino['nombre']}")
    return destino, f"{etiqueta} → {destino['id']} (tema delicado: {tema})"
