"""Llamadas a herramientas escritas como texto (parte 24)."""
import json

TOOLS = [{"type": "function", "function": {"name": n, "parameters": {}}} for n in ("investigar", "leer_pagina")]


def test_rescata_la_de_mirothinker(orq):
    """28-10, Open WebUI: MiroThinker escribio esto (abrio con <tools>) y el agente se detuvo."""
    texto = ('<tools>\n{"name":"investigar","arguments":{"pregunta":"alternatives to Stremio for Netflix streaming with '
             'dub and subtitles","busquedas":"Netflix streaming alternatives with dub and subtitles"}}\n</tool_call>')
    resto, llamadas = orq["rescatar_llamadas"](texto, TOOLS)
    assert resto == "" and len(llamadas) == 1
    assert llamadas[0]["function"]["name"] == "investigar"
    assert json.loads(llamadas[0]["function"]["arguments"])["pregunta"].startswith("alternatives to Stremio")


def test_varias_con_texto_antes_y_en_bloque_json(orq):
    texto = ('Voy a buscar.\n```json\n{"name": "investigar", "arguments": {"pregunta": "a"}}\n```\n'
             '<tool_call>{"name": "leer_pagina", "arguments": "{\\"url\\": \\"https://x.cl\\"}"}</tool_call>')
    resto, llamadas = orq["rescatar_llamadas"](texto, TOOLS)
    assert resto == "Voy a buscar." and [l["function"]["name"] for l in llamadas] == ["investigar", "leer_pagina"]


def test_no_toca_ejemplos_ni_herramientas_que_no_existen(orq):
    f = orq["rescatar_llamadas"]
    ejemplo = 'Se llama asi: {"name": "investigar", "arguments": {"pregunta": "x"}} y despues te explico.'
    assert f(ejemplo, TOOLS) == (ejemplo, [])
    otra = '<tool_call>{"name": "borrar_todo", "arguments": {}}</tool_call>'
    assert f(otra, TOOLS) == (otra, [])
    assert f("Hola", TOOLS) == ("Hola", []) and f('{"name": "investigar", "arguments": {}}', []) [1] == []


def test_en_stream_se_agrega_la_llamada_y_el_cierre(orq):
    acu = orq["Acumulador"]()
    acu.procesar({"choices": [{"delta": {"content": '<tools>{"name":"investigar","arguments":{"pregunta":"x"}}</tool_call>'}}]})
    fin = [{"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}]
    salida = orq["rescatar_en_stream"](acu, fin, TOOLS)
    assert salida[0]["choices"][0]["delta"]["tool_calls"][0]["function"]["name"] == "investigar"
    assert salida[-1]["choices"][0]["finish_reason"] == "tool_calls" and acu.del_cliente
    normal = orq["Acumulador"]()
    normal.procesar({"choices": [{"delta": {"content": "Respuesta normal."}}]})
    assert orq["rescatar_en_stream"](normal, fin, TOOLS) is fin


def test_a_los_40_pasos_solo_frena_si_hay_errores(orq):
    """28-10: la nota de los 40 pasos frenaba proyectos que iban bien (app de inversiones). Ahora solo si hay un error vigente."""
    def cuerpo(ultimo):
        msgs = [{"role": "user", "content": "hazme una app"}]
        for i in range(40):
            msgs.append({"role": "assistant", "content": "", "tool_calls": [{"id": f"c{i}", "type": "function",
                                                                             "function": {"name": "escribir_archivo", "arguments": "{}"}}]})
            msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": "ok, escrito"})
        msgs[-1]["content"] = ultimo
        return {"messages": msgs, "tools": [{"type": "function", "function": {"name": "escribir_archivo"}}]}
    assert orq["avisar_si_bucle"](cuerpo("ok, escrito")) is None
    nota = orq["avisar_si_bucle"](cuerpo("Traceback (most recent call last):\nNameError: name 'x' is not defined"))
    assert nota and "40 pasos" in nota


def test_errores_distintos_de_python_no_son_el_mismo(orq):
    """28-10: NameError, TypeError y KeyError seguidos contaban como "el mismo error 3 veces" (por la linea Traceback)."""
    def tb(final):
        return f"Traceback (most recent call last):\n  File \"app.py\", line 7, in <module>\n{final}"
    msgs = [{"role": "user", "content": "x"}]
    for i, e in enumerate(["NameError: name 'HTMLResponse' is not defined", "TypeError: unhashable type: 'dict'",
                           "KeyError: 'moneda'"]):
        msgs += [{"role": "assistant", "content": "", "tool_calls": [{"id": f"c{i}", "function": {"name": "ejecutar_comando"}}]},
                 {"role": "tool", "tool_call_id": f"c{i}", "content": tb(e)}]
    assert max(orq["errores_vigentes"](msgs).values(), default=0) < 3
    msgs[-1]["content"] = tb("NameError: name 'HTMLResponse' is not defined")
    msgs[-3]["content"] = msgs[-1]["content"]
    assert max(orq["errores_vigentes"](msgs).values()) == 3                     # el mismo de verdad, si


def test_pistas_de_godot_solo_en_godot(orq, tmp_path):
    hc = orq["_hc"]()
    salida = "ERROR:    Exception in ASGI application\nTraceback (most recent call last):\nTypeError: x"
    assert "Godot" not in hc.pistas_godot(salida, tmp_path, "uvicorn app:app")
    (tmp_path / "project.godot").write_text("config_version=5\n")
    assert "Godot" in hc.pistas_godot("ERROR: algo fallo\n", tmp_path, "godot --headless")


def test_kill_encerrado_no_pide_permiso(orq):
    """28-10: con Landlock (ABI 6+) un kill encerrado solo alcanza procesos del mismo comando: no hace falta preguntar."""
    esp = orq["_hc"]().Espacio(None)
    assert esp.pide_permiso_siempre("server & PID=$!; sleep 3; curl x; kill $PID")                 # sin encierro: pregunta
    assert not esp.pide_permiso_siempre("server & PID=$!; sleep 3; kill $PID", True)
    assert not esp.pide_permiso_siempre('pkill -f "uvicorn app:app"; bash t.sh', True)
    assert esp.pide_permiso_siempre("kill $PID; sudo apt remove x", True)                          # lo demas sigue igual
    assert esp.pide_permiso_siempre("kill 1 && git push", True)


def test_servidor_suelto_no_se_corre(orq):
    rx = orq["RX_SERVIDOR_SUELTO"]
    assert rx.search("cd app && KLEM=0 setsid nohup .venv/bin/uvicorn app:app --port 8090 >/tmp/x 2>&1 & disown; sleep 3")
    assert not rx.search("uvicorn app:app --port 8123 & PID=$!; sleep 3; curl localhost:8123/; kill $PID")


def test_comando_con_servidor_en_segundo_plano_no_se_cuelga(orq, tmp_path):
    """28-10: `servidor & PID=$!; ...` sin redirigir la salida dejaba el comando colgado 10 min."""
    import time
    esp = orq["_hc"]().Espacio([str(tmp_path)])
    t0 = time.time()
    out = esp.ejecutar("sleep 300 & echo listo", str(tmp_path), encerrar=False)
    assert "listo" in out and time.time() - t0 < 10
