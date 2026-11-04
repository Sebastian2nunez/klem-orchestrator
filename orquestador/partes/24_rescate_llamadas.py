"""Parte de orquestador.py: rescate de llamadas a herramientas escritas como texto.

28-10: MiroThinker 1.7 mini (investigador), desde Open WebUI, escribio
  <tools>{"name":"investigar","arguments":{...}}</tool_call>
como respuesta (su plantilla usa <tool_call>, se le cruzo con <tools>): llama-server no lo reconoce como llamada, el
cliente lo recibe como respuesta final y el agente se detiene. Si el texto TERMINA con uno o mas JSON
{"name": <herramienta disponible>, "arguments": {...}} (con o sin etiquetas <tool_call>/<tools>/<function_call> o ```json),
se convierte en una llamada de verdad. Un JSON en medio de una explicacion no se toca (tiene que ser lo ultimo).

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.
Lo usan el proxy (parte 05, stream_con_consultas) y el chat propio (parte 14)."""

RX_INICIO_LLAMADA = re.compile(r'\{\s*"name"\s*:')
RX_ETIQUETAS_LLAMADA = re.compile(r"</?(tool_call|tool_calls|tools?|function_call|functions?)>|```(json)?", re.I)


def rescatar_llamadas(texto: str, tools: list | None) -> tuple[str, list[dict]]:
    """(texto sin las llamadas, [tool_calls en formato OpenAI]) o (texto, []) si no hay nada que rescatar."""
    nombres = {(t.get("function") or {}).get("name") for t in tools or []} - {None, NOMBRE_HERRAMIENTA}
    if not texto or not nombres or '"name"' not in texto:
        return texto, []
    dec = json.JSONDecoder()
    for m in RX_INICIO_LLAMADA.finditer(texto):
        llamadas, pos = [], m.start()
        while True:
            try:
                obj, fin = dec.raw_decode(texto, pos)
            except ValueError:
                break
            args = obj.get("arguments", obj.get("parameters")) if isinstance(obj, dict) else None
            if not isinstance(obj, dict) or obj.get("name") not in nombres or not isinstance(args, (dict, str)):
                break
            llamadas.append({"id": f"rescate_{uuid.uuid4().hex[:8]}", "type": "function",
                             "function": {"name": obj["name"],
                                          "arguments": args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)}})
            resto = RX_ETIQUETAS_LLAMADA.sub("", texto[fin:]).strip()
            if not resto:                                     # era lo ultimo del texto: son llamadas de verdad
                antes = re.sub(r"(<(tool_call|tool_calls|tools?|function_call|functions?)>|```(json)?)\s*$", "",
                               texto[:m.start()].rstrip(), flags=re.I).rstrip()
                return antes, llamadas
            siguiente = RX_INICIO_LLAMADA.search(texto, fin)
            if not siguiente or RX_ETIQUETAS_LLAMADA.sub("", texto[fin:siguiente.start()]).strip():
                break                                         # hay texto despues: era un ejemplo, no una llamada
            pos = siguiente.start()
    return texto, []


def rescatar_en_stream(acu, retenidos: list, tools: list | None) -> list:
    """Proxy en streaming: el texto ya le llego al cliente; si era una llamada mal etiquetada, se le agrega la llamada
    de verdad y el cierre pasa a "tool_calls" (Open WebUI la ejecuta y el agente sigue)."""
    if acu.del_cliente or acu.nuestras:
        return retenidos
    _, llamadas = rescatar_llamadas(acu.texto, tools)
    if not llamadas:
        return retenidos
    acu.del_cliente = True
    getattr(gestor, "evento", print)(f"Rescate: el modelo escribio {', '.join(l['function']['name'] for l in llamadas)} como texto; "
                  "lo paso como llamada")
    salida = [{"choices": [{"index": 0, "delta": {"tool_calls": [dict(l, index=i) for i, l in enumerate(llamadas)]},
                            "finish_reason": None}]}]
    for d in retenidos:
        for ch in d.get("choices") or []:
            if ch.get("finish_reason") == "stop":
                ch["finish_reason"] = "tool_calls"
        salida.append(d)
    return salida


# ---------------------------------------------------------------- anuncia y no hace (lo usa la parte 14)
# 28-10 (voz): el modelo rapido cerraba el turno con "voy a leer el archivo..." / "primero necesito listar los archivos"
# sin llamar a nada, y el usuario tenia que insistir. Si la respuesta TERMINA anunciando una accion (y no con una
# pregunta), se le pide una vez mas que la haga (hasta 2 veces por mensaje).
ANUNCIA_SIN_HACER = re.compile(
    r"\b(voy a|vamos a|ahora (voy|leo|busco|reviso|abro|listo|accedo|analizo)|primero (necesito|voy|tengo|debo)|"
    r"d[eé]jame|perm[ií]teme|a continuaci[oó]n|procedo a|proceder[eé]|enseguida|en seguida|ya mismo|"
    r"(activar|leer|buscar|revisar|abrir|listar|analizar|usar)[eé]\b|"
    # 28-10 (app de inversiones): "Verifico el render de /noticias y luego una revision visual." y paro
    r"(?:(?<=[.!:] )|(?<=ahora )|(?<=y luego )|^)(verifico|reviso|pruebo|compruebo|corro|ejecuto|abro|creo|escribo|"
    r"arreglo|corrijo|agrego|instalo|levanto|leo)\b)", re.I | re.M)
EMPUJON = ("(Mensaje del sistema, no del usuario) Anunciaste lo que ibas a hacer pero no llamaste a ninguna herramienta. "
           "Hazlo AHORA llamando a la herramienta que corresponde, sin volver a anunciarlo. Si de verdad no puedes, "
           "explica en una frase por que.")


def anuncia_sin_hacer(texto: str) -> bool:
    final = re.sub(r"<think>.*?</think>", "", texto or "", flags=re.S).strip()[-300:]
    return bool(final) and not final.rstrip("*_ )").endswith("?") and bool(ANUNCIA_SIN_HACER.search(final))
