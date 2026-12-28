"""Parte de orquestador.py: Cuanto pensar en cada pedido ("esfuerzo": "auto", el valor por defecto de cada modelo).

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.

Pensar cuesta tokens: en "hola" sobran y en un bug dificil faltan. Se decide por reglas (cero tokens, cero espera) mirando lo que
pidio la persona. Tres cuidados:
- Lo que se elige a mano manda: el esfuerzo fijo del modelo (Sistema), el boton de pensar del chat o el que mande otra app.
- En una conversacion solo sube: se queda el nivel mas alto de sus mensajes. Cambiarlo cambia el principio del prompt en varias
  plantillas y habria que releer toda la conversacion.
- La plantilla manda: si no conoce reasoning_effort (Bonsai), lo unico que se puede elegir es pensar o no pensar."""

import unicodedata  # noqa: E402

ESFUERZO_ALTO = re.compile(
    r"(?i)```|traceback|\b(demuestr|demostra|deduc|deriva(r|cion)|integral|teorema|algoritm|complejidad|optimi[cz]|refactor|arquitectura|"
    r"dise[nñ]a|depura|debug|bug|por que (falla|no funciona|se cae)|no compila|error(es)?\b.{0,40}\b(codigo|linea|script|compil)|"
    r"implement|programa\b|programar?(me|lo)?\b|codigo|funcion|haz(me)? un (script|programa|juego|bot)|analiza a fondo|piensa(lo)? bien|paso a paso|estrategia|planifica|"
    r"prove|proof|implement|fix the|why does)")
ESFUERZO_BAJO = re.compile(
    r"(?i)^\W*(hola|buen[oa]s|hey|gracias|ok|dale|listo|ya|si|no|jaja|chao|adios|traduce|resume|corrige|que hora|abre|cierra|pon|sube|baja|"
    r"apaga|prende|recuerdame|anota|repite|quien (es|fue)|que (es|significa)|cuando (es|fue)|donde (esta|queda)|cuanto (es|son)|hi|hello|thanks)\b")
ROLES_DE_FONDO = {"arquitecto", "revisor"}          # se les pregunta cuando algo ya es dificil


def _nivel_del_texto(t: str) -> int:
    """0 bajo, 1 medio, 2 alto."""
    t = quitar_tildes(t.strip())
    if len(t) > 1500 or ESFUERZO_ALTO.search(t):
        return 2
    return 0 if len(t) < 160 and (ESFUERZO_BAJO.search(t) or len(t) < 25) else 1


def quitar_tildes(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


def nivel_esfuerzo(cuerpo: dict, rol: str = "") -> int:
    if rol in ROLES_DE_FONDO:
        return 2
    niveles = [_nivel_del_texto(texto_de(x.get("content"))) for x in cuerpo.get("messages") or []
               if isinstance(x, dict) and x.get("role") == "user"]
    return max(niveles, default=1)


_plantilla_gradua: dict[str, bool] = {}


def gradua_esfuerzo(m: dict) -> bool:
    """Si la plantilla del modelo distingue niveles. Se lee una vez de la cabecera del GGUF."""
    if m.get("motor") == "strata":
        return True
    f = str(m.get("archivo") or "")
    if f not in _plantilla_gradua:
        _plantilla_gradua[f] = "reasoning_effort" in (leer_plantilla_gguf(Path(f)) if f else "")
    return _plantilla_gradua[f]


def aplicar_esfuerzo(cuerpo: dict, m: dict, rol: str = "") -> str:
    """Pone el esfuerzo en el pedido. Devuelve que eligio, para el registro ("" = no toco nada)."""
    if not m.get("piensa"):
        return ""
    kw = dict(cuerpo.get("chat_template_kwargs") or {})
    es_strata = m.get("motor") == "strata"
    fijo = str((leer_config()["ajustes"].get(m["id"]) or {}).get("esfuerzo") or "auto")
    a_mano = "none" if kw.get("enable_thinking") is False else kw.get("reasoning_effort")
    if cuerpo.get("reasoning_effort") or a_mano:           # lo eligio la persona (o la app que pide)
        if es_strata and not cuerpo.get("reasoning_effort"):
            cuerpo["reasoning_effort"] = {"xhigh": "high"}.get(a_mano, a_mano)
        return ""
    if fijo != "auto":
        if es_strata:                                      # llama-server ya lo recibio al cargar
            cuerpo["reasoning_effort"] = {"xhigh": "high", "ninguno": "none"}.get(fijo, fijo)
        return ""
    nivel = nivel_esfuerzo(cuerpo, rol)
    if es_strata:
        cuerpo["reasoning_effort"] = ("low", "medium", "high")[nivel]
    elif gradua_esfuerzo(m):
        cuerpo["chat_template_kwargs"] = {**kw, "reasoning_effort": ("low", "medium", "xhigh")[nivel]}
    elif nivel == 0:
        cuerpo["chat_template_kwargs"] = {**kw, "enable_thinking": False}
    return ("bajo", "medio", "alto")[nivel]
