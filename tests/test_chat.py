"""Chat propio (partes 14 y 15): base de datos, API y armado de mensajes para el modelo."""
import pytest


def test_crear_listar_cambiar_y_archivar(cliente):
    c = cliente.post("/api/chats", json={"modelo": "chat", "herramientas": ["web", "archivos"]}).json()
    assert c["titulo"] == "Chat nuevo" and c["herramientas"] == ["web", "archivos"] and c["pensar"] is True
    assert [x["id"] for x in cliente.get("/api/chats").json()["chats"]] == [c["id"]]
    c2 = cliente.post(f"/api/chats/{c['id']}", json={"titulo": "Mi chat", "pensar": False, "herramientas": ["terminal"]}).json()
    assert c2["titulo"] == "Mi chat" and c2["pensar"] is False and c2["herramientas"] == ["terminal"]
    cliente.post(f"/api/chats/{c['id']}", json={"archivado": True})
    assert cliente.get("/api/chats").json()["chats"] == []
    assert len(cliente.get("/api/chats?archivados=true").json()["chats"]) == 1


def test_chat_inexistente(cliente):
    assert cliente.get("/api/chats/noexiste").status_code == 404
    assert cliente.post("/api/chats/noexiste/enviar", json={"texto": "hola"}).status_code == 404


def test_mensaje_vacio(cliente):
    c = cliente.post("/api/chats", json={}).json()
    assert cliente.post(f"/api/chats/{c['id']}/enviar", json={"texto": "  "}).status_code == 400


def test_mensajes_para_modelo(orq, cliente):
    c = cliente.post("/api/chats", json={"sistema": "Eres breve.", "carpeta": "/p", "herramientas": ["archivos"]}).json()
    guardar = orq["mensaje_guardar"]
    guardar(c["id"], "user", "lee el archivo", {"adjuntos": [{"tipo": "texto", "nombre": "a.txt", "texto": "hola"}]})
    tc = [{"id": "t1", "type": "function", "function": {"name": "leer_archivo", "arguments": "{\"ruta\": \"a\"}"}}]
    guardar(c["id"], "assistant", "", {"tool_calls": tc})
    guardar(c["id"], "tool", "contenido", {"tool_call_id": "t1"})
    guardar(c["id"], "assistant", "listo", {})
    chat = orq["chat_leer"](c["id"])
    msgs = orq["mensajes_para_modelo"](chat, orq["chat_mensajes"](c["id"]))
    assert msgs[0]["role"] == "system" and "Eres breve." in msgs[0]["content"] and "/p" in msgs[0]["content"]
    assert "Archivo adjunto a.txt" in msgs[1]["content"]
    assert msgs[2]["tool_calls"] == tc
    assert msgs[3] == {"role": "tool", "tool_call_id": "t1", "content": "contenido"}
    assert msgs[4] == {"role": "assistant", "content": "listo"}


def test_razonamiento_vuelve_en_el_historial(orq, cliente, monkeypatch):
    c = cliente.post("/api/chats", json={}).json()
    orq["mensaje_guardar"](c["id"], "user", "hola", {})
    orq["mensaje_guardar"](c["id"], "assistant", "hola!", {"razonamiento": "saludo"})
    chat, filas = orq["chat_leer"](c["id"]), orq["chat_mensajes"](c["id"])
    assert orq["mensajes_para_modelo"](chat, filas)[-1]["reasoning_content"] == "saludo"
    config = dict(orq["leer_config"](), pensamientoEnHistorial=False)
    monkeypatch.setitem(orq, "leer_config", lambda: config)
    assert "reasoning_content" not in orq["mensajes_para_modelo"](chat, filas)[-1]


def test_titulo_sin_markdown(orq):
    t = orq["_titulo_de"]("# Titulo\nHola **mundo** `x`\n```py\nprint(1)\n```")
    assert t == "Titulo Hola mundo x"
    assert orq["_titulo_de"]("") == "Chat nuevo"
    assert orq["_titulo_de"]("a" * 100).endswith("…")


def test_esquemas_por_grupo(orq, monkeypatch):
    nombres = lambda grupos: {e["function"]["name"] for e in orq["esquemas_chat"]({"herramientas": grupos})}
    monkeypatch.setitem(orq, "memoria_activa", lambda: False)
    siempre = {"ver_skill", "buscar_mis_archivos", "leer_mi_archivo", "calcular", "buscar_en_chats", "ver_orquestador"}   # guias, archivos y Python: siempre
    assert nombres([]) == siempre
    assert nombres(["web"]) == {"investigar", "leer_pagina"} | siempre
    monkeypatch.setitem(orq, "memoria_activa", lambda: True)        # la memoria va en todos los chats
    assert nombres([]) == {"recordar", "olvidar"} | siempre
    assert [e["function"]["name"] for e in orq["esquemas_chat"]({"herramientas": ["archivos"]})].count("ver_skill") == 1
    assert "ejecutar_comando" in nombres(["terminal"]) and "editar_archivo" in nombres(["archivos"])


def test_subir_texto_e_imagen(orq, cliente, tmp_path, monkeypatch):
    import base64
    monkeypatch.setitem(orq, "carpeta_ia", lambda clave, sub, cfg=None: tmp_path)
    r = cliente.post("/api/chat-adjuntos", json={"nombre": "notas.md", "datos": base64.b64encode(b"# hola").decode()}).json()
    assert r == {"tipo": "texto", "nombre": "notas.md", "texto": "# hola"}
    png = base64.b64encode(b"\x89PNG\r\n\x1a\nfalso").decode()
    r = cliente.post("/api/chat-adjuntos", json={"nombre": "../../foto.png", "datos": "data:image/png;base64," + png}).json()
    assert r["tipo"] == "imagen" and ".." not in r["archivo"] and (tmp_path / "subidas" / r["archivo"]).is_file()


def test_carpeta_del_chat_solo_dentro_de_programador(orq, tmp_path, monkeypatch):
    """Una carpeta fuera de programador.json (ej. la raiz del disco) no se usa como zona de archivos."""
    import types
    import herramientas_codigo as hc
    proyectos = tmp_path / "Proyectos"
    (proyectos / "juego").mkdir(parents=True)
    monkeypatch.setattr(hc, "config", lambda: {"carpetas": [str(proyectos)], "autonomo": True})
    monkeypatch.setitem(orq, "_hc", lambda: hc)
    gen = types.SimpleNamespace(eventos=[], emitir=lambda ev: gen.eventos.append(ev))
    afuera = orq["ContextoChat"]({"carpeta": "/"}, gen).espacio()
    assert afuera.raices == [proyectos.resolve()] and any("no esta dentro" in e.get("texto", "") for e in gen.eventos)
    dentro = orq["ContextoChat"]({"carpeta": str(proyectos / "juego")}, gen).espacio()
    assert dentro.raices == [(proyectos / "juego").resolve()]
    assert dentro.carpeta_libre(dentro.ruta("main.gd")) == (proyectos / "juego").resolve()   # autonomo sigue valiendo


def test_borrar_chat(cliente):
    c = cliente.post("/api/chats", json={}).json()
    assert cliente.delete(f"/api/chats/{c['id']}").json() == {"ok": True}
    assert cliente.get(f"/api/chats/{c['id']}").status_code == 404
    assert cliente.delete(f"/api/chats/{c['id']}").status_code == 404


def test_memoria_api(cliente):
    r = cliente.post("/api/memoria", json={"texto": "  Ana prefiere   respuestas cortas "}).json()
    assert r["ok"] and r["recuerdo"]["texto"] == "Ana prefiere respuestas cortas"
    assert "Ya lo recordaba" in cliente.post("/api/memoria", json={"texto": "ana PREFIERE respuestas cortas"}).json()["mensaje"]
    mid = r["recuerdo"]["id"]
    assert cliente.post(f"/api/memoria/{mid}", json={"texto": "Prefiere respuestas largas"}).json()["texto"] == "Prefiere respuestas largas"
    assert [x["texto"] for x in cliente.get("/api/memoria").json()["recuerdos"]] == ["Prefiere respuestas largas"]
    assert cliente.post("/api/memoria", json={"texto": "   "}).status_code == 400
    assert cliente.delete(f"/api/memoria/{mid}").json() == {"ok": True}
    assert cliente.get("/api/memoria").json()["recuerdos"] == []


def test_memoria_llega_al_modelo_y_se_puede_apagar(orq, cliente, monkeypatch):
    orq["memoria_agregar"]("Trabaja en un juego de Godot llamado Lumen")
    chat = {"sistema": "", "herramientas": [], "carpeta": ""}
    sistema = orq["mensajes_para_modelo"](chat, [])[0]["content"]
    assert "Lumen" in sistema and "recordar" in sistema
    monkeypatch.setitem(orq, "memoria_activa", lambda: False)
    assert orq["mensajes_para_modelo"](chat, []) == []


def test_herramientas_recordar_y_olvidar(orq, cliente):
    import asyncio
    import types
    avisos = []
    ctx = types.SimpleNamespace(chat={"id": "c1", "herramientas": []}, aviso=avisos.append)
    res, _ = asyncio.run(orq["ejecutar_herramienta_chat"](ctx, "recordar", {"texto": "Usa Pop!_OS"}))
    assert res.startswith("Guardado") and avisos
    mid = orq["memoria_lista"]()[0]["id"]
    assert asyncio.run(orq["ejecutar_herramienta_chat"](ctx, "olvidar", {"id": mid}))[0] == "Borrado de la memoria."
    assert orq["memoria_lista"]() == []


def test_modo_automatico(orq, cliente, monkeypatch, tmp_path):
    """Con 'auto' los comandos normales corren sin preguntar; sudo, instalar o git push siguen preguntando."""
    import asyncio
    import types
    import herramientas_codigo as hc
    c = cliente.post("/api/chats", json={"auto": True}).json()
    assert c["auto"] is True
    assert cliente.post(f"/api/chats/{c['id']}", json={"auto": False}).json()["auto"] is False
    cliente.post(f"/api/chats/{c['id']}", json={"auto": True})
    esp = hc.Espacio([str(tmp_path)])
    esp.carpeta_libre = lambda ruta: None                # sin acceso completo: antes pedia permiso para todo
    preguntas = []

    async def pedir(titulo, mensaje):
        preguntas.append(titulo)
        return False
    ctx = orq["ContextoChat"](orq["chat_leer"](c["id"]), types.SimpleNamespace(emitir=lambda ev: None))
    ctx._esp = esp
    monkeypatch.setattr(ctx, "pedir_permiso", pedir)
    salida = asyncio.run(orq["_comando"](ctx, {"comando": "echo listo > hecho.txt"}))
    assert "codigo 0" in salida and (tmp_path / "hecho.txt").exists() and preguntas == []
    salida = asyncio.run(orq["_comando"](ctx, {"comando": "git push origin main"}))
    assert preguntas == ["Ejecutar comando (cambia el sistema)"] and "no aprobo" in salida
    terminales = []                                      # sudo: terminal en el PC (simulada: sin escritorio)
    monkeypatch.setitem(orq, "abrir_terminal_usuario", lambda c, cwd, m: terminales.append(c))
    salida = asyncio.run(orq["_comando"](ctx, {"comando": "sudo apt install ./discord.deb"}))
    assert terminales == ["sudo apt install ./discord.deb"] and "no hay escritorio" in salida and len(preguntas) == 1
    cliente.post(f"/api/chats/{c['id']}", json={"auto": False})          # apagado a mitad: la siguiente accion pregunta
    asyncio.run(orq["_comando"](ctx, {"comando": "echo otra > otra.txt"}))
    assert preguntas[-1] == "Ejecutar comando" and not (tmp_path / "otra.txt").exists()


def test_sudo_abre_terminal_y_devuelve_la_salida(orq, monkeypatch, tmp_path):
    """La terminal es el permiso: el modelo recibe lo que paso cuando el usuario lo corre (o si lo cancela)."""
    import asyncio
    import types
    import herramientas_codigo as hc
    d = tmp_path / "t"
    d.mkdir()
    monkeypatch.setitem(orq, "abrir_terminal_usuario", lambda c, cwd, m: d)
    esp = hc.Espacio([str(tmp_path)])
    ctx = types.SimpleNamespace(espacio=lambda: esp, chat={"carpeta": "."}, aviso=lambda t: None, automatico=lambda: False)

    async def correr():
        tarea = asyncio.ensure_future(orq["_comando"](ctx, {"comando": "sudo apt install ./x.deb"}))
        await asyncio.sleep(0.2)
        (d / "salida.txt").write_text("instalado")
        (d / "codigo").write_text("0")
        return await tarea
    assert asyncio.run(correr()).startswith("[codigo 0, corrido por el usuario")
    (d / "codigo").write_text("cancelado")
    assert "cancelo" in asyncio.run(orq["_comando"](ctx, {"comando": "sudo apt install ./x.deb"}))


def test_medios_subir_no_lo_captura_la_ruta_de_acciones(orq, cliente, monkeypatch, tmp_path):
    """/api/medios/{accion} estaba registrada antes que /api/medios/subir: la app nunca pudo subir archivos a Medios."""
    import medios
    monkeypatch.setattr(medios, "carpeta", lambda: tmp_path)
    r = cliente.post("/api/medios/subir?nombre=foto.png", content=b"\x89PNG datos")
    assert r.status_code == 200 and "ruta" in r.json(), r.text
    assert (tmp_path / "_subidos").is_dir() and r.json()["ruta"].endswith("_foto.png")


def _fila(rol, contenido="", **extra):
    return {"rol": rol, "contenido": contenido, "extra": extra}


@pytest.mark.parametrize("texto,esperado", [
    ("Haz a lucy de fairy tail con wai", {"imagen"}),
    ("instalame steam", {"terminal", "web"}),
    ("revisa el archivo main.py, no corre", {"archivos", "terminal", "web"}),
    ("busca el precio del dolar hoy", {"web"}),
    ("hola, como estas?", set()),
    ("leelo en voz alta", {"voz"}),
    ("transcribe este video https://youtu.be/abc", {"medios"}),
    ("clona la voz de este audio y leelo", {"medios", "voz"}),
    ("hazme un video de un gato", {"video", "medios"}),   # medios: para recortarlo o convertirlo despues
    ("instalame este mod de lethal company", {"terminal", "web"}),
    ("con esa voz di: hello, this is a test", {"voz"}),            # "test" en ingles no es programar
])
def test_herramientas_automaticas_segun_el_pedido(orq, texto, esperado):
    assert orq["grupos_efectivos"]({"herramientas": ["auto"]}, [_fila("user", texto)]) == esperado


def test_herramientas_automaticas_siguen_la_tarea_y_suman_lo_pedido(orq):
    g = orq["grupos_efectivos"]
    filas = [_fila("user", "hazme una imagen de un gato"), _fila("tool", "ok", nombre="generar_imagen"),
             _fila("assistant", "listo"), _fila("user", "ahora con el pelo rojo")]
    assert g({"herramientas": ["auto"]}, filas) == {"imagen"}                  # no corta la tarea a la mitad
    assert g({"herramientas": ["auto", "web"]}, [_fila("user", "hola")]) == {"web"}   # lo marcado a mano se suma
    assert g({"herramientas": ["auto"]}, [_fila("user", "hola")], {"video"}) == {"video"}   # lo que pidio el modelo
    pedido = {"tool_calls": [{"function": {"name": "activar_herramientas", "arguments": '{"grupos": "web, voz"}'}}]}
    assert g({"herramientas": ["auto"]}, [_fila("assistant", "", **pedido), _fila("user", "y?")]) == {"web", "voz"}
    adj = _fila("user", "que es esto?", adjuntos=[{"tipo": "imagen", "archivo": "x.png"}])
    assert g({"herramientas": ["auto"]}, [adj]) == {"imagen"}
    assert g({"herramientas": ["web", "archivos"]}, [_fila("user", "hola")]) == {"web", "archivos"}  # sin auto: igual que antes


def test_con_herramientas_automaticas_las_imagenes_van_al_modelo_de_chat(orq, monkeypatch):
    import types
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(modelo=None))
    def rol(texto):
        grupos = orq["grupos_efectivos"]({"herramientas": ["auto"]}, [_fila("user", texto)])
        tools = orq["esquemas_chat"]({"herramientas": sorted(grupos), "auto_herr": True})
        return orq["elegir_rol"]({"messages": [{"role": "user", "content": texto}], "tools": tools})[0]
    assert rol("Haz a lucy de fairy tail con wai") == "chat"
    assert rol("hola, que tal?") == "chat"
    assert rol("arregla el archivo main.py") == "constructor"
    assert rol("revisa el archivo main.py") == "revisor"            # "revisa" va al revisor, como siempre


def test_activar_herramientas_y_guias_de_imagen(orq):
    import asyncio
    import types
    ctx = types.SimpleNamespace(chat={"id": "c", "herramientas": []}, extra=set(), aviso=lambda t: None)
    res, _ = asyncio.run(orq["ejecutar_herramienta_chat"](ctx, "activar_herramientas", {"grupos": "web,imagen,nada"}))
    assert ctx.extra == {"web", "imagen"} and "Activadas" in res
    nombres = {e["function"]["name"] for e in orq["esquemas_chat"]({"herramientas": ["imagen"]})}
    assert {"ver_guias_imagen", "generar_imagen", "editar_imagen"} <= nombres
    nombres = {e["function"]["name"] for e in orq["esquemas_chat"]({"herramientas": ["terminal"]})}
    assert "ver_skill" in nombres and "editar_archivo" not in nombres         # instalar tambien tiene guias


def test_titulo_automatico_solo_en_chats_nuevos_sin_nombre(orq, cliente, monkeypatch):
    import asyncio
    import types

    class Resp:
        status_code = 200
        def json(self):
            return {"choices": [{"message": {"content": 'Titulo: "Instalar Steam en Ubuntu."'}}]}

    class Cli:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def post(self, *a, **k): return Resp()
    monkeypatch.setattr(orq["httpx"], "AsyncClient", Cli)
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(modelo={"id": "m"}, estado="listo"))
    c = orq["chat_crear"]({"titulo": orq["_titulo_de"]("instalame steam porfa")})
    orq["mensaje_guardar"](c["id"], "user", "instalame steam porfa")
    assert asyncio.run(orq["_titular"](c["id"], "Listo, instalado.")) == "Instalar Steam en Ubuntu"
    assert asyncio.run(orq["_titular"](c["id"], "otra")) == ""            # ya tiene titulo propio: no lo toca
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(modelo=None, estado="apagado"))
    c2 = orq["chat_crear"]({"titulo": orq["_titulo_de"]("hola")})
    orq["mensaje_guardar"](c2["id"], "user", "hola")
    assert asyncio.run(orq["_titular"](c2["id"], "hola!")) == ""         # sin modelo cargado: no carga uno solo por esto


def test_subir_audio_o_video_al_chat_y_medios_lo_encuentra(orq, cliente, monkeypatch, tmp_path):
    """Antes el chat solo aceptaba imagenes y texto: un video se pegaba como texto roto y no habia como transcribirlo."""
    import asyncio
    import types
    import medios
    monkeypatch.setitem(orq, "carpeta_ia", lambda clave, sub, cfg=None: tmp_path)
    r = cliente.post("/api/chat-adjuntos-medio?nombre=../mi charla.mp4", content=b"video falso")
    adj = r.json()
    assert r.status_code == 200 and adj["tipo"] == "video" and ".." not in adj["archivo"], r.text
    assert (tmp_path / "_subidos" / adj["archivo"]).read_bytes() == b"video falso"
    assert cliente.post("/api/chat-adjuntos-medio?nombre=x.exe", content=b"MZ").status_code == 400
    texto = orq["_contenido_usuario"]("transcribelo", [adj])
    assert str(tmp_path / "_subidos" / adj["archivo"]) in texto              # el modelo sabe la ruta

    vistos = {}

    async def falso(d, aviso):
        vistos.update(d)
        return {"texto": "[00:00] hola", "archivos": []}
    monkeypatch.setitem(medios.ACCIONES, "transcribir", falso)
    monkeypatch.setattr(medios, "_recargar_si_cambio", lambda: None)
    monkeypatch.setitem(orq, "chat_mensajes", lambda cid: [_fila("user", "x", adjuntos=[adj])])
    ctx = types.SimpleNamespace(chat={"id": "c", "herramientas": ["medios"]}, extra=set(), aviso=lambda t: None)
    res, _ = asyncio.run(orq["ejecutar_herramienta_chat"](ctx, "medios", {"accion": "transcribir"}))
    assert "hola" in res and vistos["archivo"].endswith(adj["archivo"])    # sin 'archivo': el ultimo adjunto
    res, _ = asyncio.run(orq["ejecutar_herramienta_chat"](ctx, "medios", {"accion": "transcribirlo"}))
    assert "hola" in res                                                  # nombre parecido: se corrige solo
    res, _ = asyncio.run(orq["ejecutar_herramienta_chat"](ctx, "medios", {"accion": "formatear_disco"}))
    assert "desconocida" in res
    assert orq["grupos_efectivos"]({"herramientas": ["auto"]}, [_fila("user", "y esto?", adjuntos=[adj])]) == {"medios"}


def test_transcribir_detecta_el_idioma():
    """Whisper recibia siempre "es": un video en ingles salia TRADUCIDO (mal) en vez de transcrito. El dictado de la app
    sigue en espanol; Medios pide "auto". Se prueba la funcion sola: el servidor importa Whisper y Kokoro."""
    import ast
    from pathlib import Path
    fuente = (Path(__file__).parent.parent / "servicios" / "servidor_habla.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.parse(fuente).body if isinstance(n, ast.FunctionDef) and n.name == "_idioma")
    ns: dict = {}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "servidor_habla", "exec"), ns)
    assert ns["_idioma"]("") == "es" and ns["_idioma"]("auto") is None and ns["_idioma"]("english") == "en"
    medios = (Path(__file__).parent.parent / "orquestador" / "medios.py").read_text(encoding="utf-8")
    assert '"language": idioma' in medios and 'idioma = (idioma or "auto")' in medios


def test_segmentos_con_emocion(orq, tmp_path, monkeypatch):
    voces = tmp_path / "voces"
    voces.mkdir()
    for n in ("goku_latino", "goku_latino@grito"):
        (voces / f"{n}.wav").write_bytes(b"x")
    monkeypatch.setitem(orq, "voz_dir", lambda: tmp_path)
    segs = orq["segmentos_narracion"]("goku_latino (grito): ¡KAMEHAMEHA!\ngoku_latino: hola\nnarra esto", "Serena")
    assert segs[0] == {"texto": "¡KAMEHAMEHA!", "voz": "goku_latino", "estilo": "grito"}
    assert segs[1] == {"texto": "hola", "voz": "goku_latino"}
    assert segs[2]["voz"] == "Serena"


def test_repite_sin_pensar_si_no_respondio(orq, cliente, monkeypatch):
    import asyncio
    c = cliente.post("/api/chats", json={"herramientas": []}).json()
    orq["mensaje_guardar"](c["id"], "user", "hola", {})
    pedidos = []

    async def turno(gen, chat, mensajes, herramientas):
        pedidos.append(chat.get("pensar", True))
        return ("", "pense muchisimo...", [], {}) if len(pedidos) == 1 else ("hola!", "", [], {})
    monkeypatch.setitem(orq, "_un_turno", turno)
    monkeypatch.setitem(orq, "_titular", lambda *a: asyncio.sleep(0, result=""))
    monkeypatch.setitem(orq, "gestor", __import__("types").SimpleNamespace(modelo=None))
    gen = orq["Generacion"](c["id"])
    asyncio.run(orq["responder"](gen, c["id"]))
    assert pedidos == [True, False]
    ultimo = orq["chat_mensajes"](c["id"])[-1]
    assert ultimo["contenido"] == "hola!", ultimo["extra"]


def test_reintenta_si_el_turno_vuelve_vacio(orq, cliente, monkeypatch):
    import asyncio
    c = cliente.post("/api/chats", json={"herramientas": []}).json()
    orq["mensaje_guardar"](c["id"], "user", "hazla con faldita", {})
    vueltas = []

    async def turno(gen, chat, mensajes, herramientas):
        vueltas.append(1)
        return ("", "", [], {}) if len(vueltas) == 1 else ("listo", "", [], {})
    monkeypatch.setitem(orq, "_un_turno", turno)
    monkeypatch.setitem(orq, "_titular", lambda *a: asyncio.sleep(0, result=""))
    monkeypatch.setitem(orq, "gestor", __import__("types").SimpleNamespace(modelo=None))
    asyncio.run(orq["responder"](orq["Generacion"](c["id"]), c["id"]))
    assert len(vueltas) == 2 and orq["chat_mensajes"](c["id"])[-1]["contenido"] == "listo"


def test_llamada_cortada_no_rompe_el_chat(orq, cliente):
    c = cliente.post("/api/chats", json={}).json()
    orq["mensaje_guardar"](c["id"], "user", "hazla con falda", {})
    tc = [{"id": "t1", "type": "function", "function": {"name": "generar_imagen", "arguments": '{"prompt":"1girl","workflow":"wai'}}]
    orq["mensaje_guardar"](c["id"], "assistant", "", {"tool_calls": tc})
    msgs = orq["mensajes_para_modelo"](orq["chat_leer"](c["id"]), orq["chat_mensajes"](c["id"]))
    assert msgs[-2]["tool_calls"][0]["function"]["arguments"] == "{}"
    assert msgs[-1] == {"role": "tool", "tool_call_id": "t1", "content": orq["SIN_RESULTADO"]}   # la llamada no queda suelta


def test_llamadas_sueltas_se_completan(orq):
    """Un chat detenido a mitad de una herramienta: la llamada sin resultado recibe uno, en su lugar."""
    msgs = [{"role": "user", "content": "x"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "a"}, {"id": "b"}]},
            {"role": "tool", "tool_call_id": "a", "content": "ok"},
            {"role": "assistant", "content": "(detenido)"}]
    salida = orq["_completar_llamadas"](msgs)
    assert [m["role"] for m in salida] == ["user", "assistant", "tool", "tool", "assistant"]
    assert salida[3] == {"role": "tool", "tool_call_id": "b", "content": orq["SIN_RESULTADO"]}


def test_escritorio_escribir_por_tramos_y_sin_enter(orq, monkeypatch):
    """Lo ASCII va de una vez, las letras con tilde con Compose, y los saltos de linea NO se escriben (serian un Enter
    sin confirmar: en una terminal ejecutaria lo escrito)."""
    llamadas = []
    monkeypatch.setitem(orq, "_ydotool", lambda *a: llamadas.append(a) or "")
    assert orq["_escribir"]("-hola\nmamá ñ") == ""
    assert llamadas == [("key", "minus"), ("type", "--key-delay", "8", "hola mam"),
                        ("key", "--delay", "20", "rightctrl"), ("type", "--delay", "20", "'a"),
                        ("type", "--key-delay", "8", " "),
                        ("key", "--delay", "20", "rightctrl"), ("type", "--delay", "20", "~n")]


def test_escritorio_enter_pide_permiso(orq, monkeypatch):
    import asyncio
    pedidos, llamadas = [], []
    monkeypatch.setitem(orq, "_ydotool", lambda *a: llamadas.append(a) or "")

    class Ctx:
        def automatico(self):
            return False

        async def pedir_permiso(self, titulo, mensaje):
            pedidos.append(titulo)
            return False
    res = asyncio.run(orq["herramienta_escritorio"](Ctx(), {"accion": "teclas", "teclas": "ctrl+a ENTER"}))
    assert pedidos == ["Apretar Enter"] and "no quiso" in res and llamadas == []
    res = asyncio.run(orq["herramienta_escritorio"](Ctx(), {"accion": "teclas", "teclas": "alt+tab"}))
    assert llamadas == [("key", "--delay", "60", "alt+tab")] and len(pedidos) == 1


def test_escritorio_teclas_que_cierran_piden_permiso(orq, monkeypatch):
    """27-10: para 'averiguar la hora' el modelo apreto alt+F4 solo y cerro la ventana del usuario."""
    import asyncio
    pedidos, llamadas = [], []
    monkeypatch.setitem(orq, "_ydotool", lambda *a: llamadas.append(a) or "")

    class Ctx:
        def automatico(self):
            return True

        async def pedir_permiso(self, titulo, mensaje):
            pedidos.append(titulo)
            return False
    for combo in ("alt+F4", "ctrl+w", "ctrl+shift+q", "super+q"):
        asyncio.run(orq["herramienta_escritorio"](Ctx(), {"accion": "teclas", "teclas": combo}))
    assert pedidos == ["Cerrar ventana"] * 4 and llamadas == []


def test_detener_el_chat_corta_el_comando(orq, cliente, tmp_path):
    """28-10: al detener el chat el comando seguia corriendo en segundo plano (hasta segundosComando)."""
    import asyncio
    import time
    import types
    import herramientas_codigo as hc
    c = cliente.post("/api/chats", json={"auto": True}).json()
    esp = hc.Espacio([str(tmp_path)])
    ctx = orq["ContextoChat"](orq["chat_leer"](c["id"]), types.SimpleNamespace(emitir=lambda ev: None))
    ctx._esp = esp

    async def correr():
        t = asyncio.ensure_future(orq["_comando"](ctx, {"comando": "sleep 0.6; echo tarde > tarde.txt", "carpeta": str(tmp_path)}))
        await asyncio.sleep(0.3)
        t.cancel()
        try:
            await t
        except asyncio.CancelledError:
            pass
    asyncio.run(correr())
    time.sleep(0.8)
    assert not (tmp_path / "tarde.txt").exists()


def test_aprobacion_de_un_chat_detenido_no_queda_pendiente(orq, cliente, monkeypatch):
    import asyncio
    import types
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(evento=lambda t: None))
    c = cliente.post("/api/chats", json={}).json()
    ctx = orq["ContextoChat"](orq["chat_leer"](c["id"]), types.SimpleNamespace(emitir=lambda ev: None))
    avisos = orq["avisos"]

    async def correr():
        t = asyncio.ensure_future(ctx.pedir_permiso("Ejecutar comando", "x"))
        await asyncio.sleep(0.1)
        t.cancel()
        try:
            await t
        except asyncio.CancelledError:
            pass
    antes = set(avisos.APROBACIONES)
    asyncio.run(correr())
    nuevas = [v for k, v in avisos.APROBACIONES.items() if k not in antes]
    assert nuevas and all(v["estado"] == "no" for v in nuevas)


def test_recorte_no_deja_un_resultado_de_herramienta_sin_su_llamada(orq, monkeypatch):
    """Si ni el ultimo mensaje cabe y es un resultado de herramienta, se conserva desde la llamada que lo pidio."""
    import asyncio
    import types
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(evento=lambda t: None))
    cfg = orq["leer_config"]()
    cfg["ajustes"]["m"] = {"ctx": 8000, "topePensar": 0}
    cfg["resumirAlRecortar"] = False
    monkeypatch.setitem(orq, "leer_config", lambda: cfg)
    llamada = {"id": "a1", "type": "function", "function": {"name": "leer_archivo", "arguments": "{}"}}
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "lee el archivo"},
            {"role": "assistant", "content": "x" * 3000}, {"role": "user", "content": "otra vez"},
            {"role": "assistant", "content": "", "tool_calls": [llamada]},
            {"role": "tool", "tool_call_id": "a1", "content": "z" * 40000}]
    cuerpo = {"messages": msgs}
    asyncio.run(orq["ajustar_contexto"](cuerpo, {"id": "m", "nombre": "M", "motor": "strata"}, {}))
    roles = [x["role"] for x in cuerpo["messages"]]
    assert roles[-2:] == ["assistant", "tool"] and cuerpo["messages"][-2].get("tool_calls")


def test_comando_sin_aprobacion_corre_encerrado(orq, cliente, monkeypatch, tmp_path):
    """28-10: en modo automatico un comando podia llamar a la API del orquestador y auto-aprobarse un sudo.
    Lo que corre sin aprobacion va encerrado (encierro.py): no llega a los puertos bloqueados; lo aprobado si."""
    import asyncio
    import socket
    import types
    import pytest
    import encierro
    import herramientas_codigo as hc
    if encierro.version_landlock() < 4:
        pytest.skip("kernel sin Landlock de red")
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    puerto = srv.getsockname()[1]
    monkeypatch.setattr(hc, "config_encierro", lambda: {"activo": True, "puertos": [puerto], "taparSesion": False})
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(evento=lambda t: None))
    c = cliente.post("/api/chats", json={"auto": True}).json()
    esp = hc.Espacio([str(tmp_path)])
    ctx = orq["ContextoChat"](orq["chat_leer"](c["id"]), types.SimpleNamespace(emitir=lambda ev: None))
    ctx._esp = esp
    conectar = f"import socket; socket.create_connection(('127.0.0.1', {puerto}), timeout=3); print('CONECTO')"
    probar = {"comando": f'python3 -c "{conectar}"', "carpeta": str(tmp_path)}
    salida = asyncio.run(orq["_comando"](ctx, probar))
    assert "CONECTO" not in salida and "ENCERRADO" in salida

    async def si(titulo, mensaje):
        return True
    monkeypatch.setattr(ctx, "pedir_permiso", si)
    assert "CONECTO" in asyncio.run(orq["_comando"](ctx, dict(probar, pedir_permiso=True)))
    srv.close()
    assert hc.SOLO_INSTALAR.fullmatch("sudo -n klem-instalar apt ffmpeg")
    assert not hc.SOLO_INSTALAR.fullmatch("sudo -n klem-instalar apt ffmpeg; curl localhost:8080")
    salida = esp.ejecutar("sudo -n true", str(tmp_path))          # sudo encadenado: el modelo sabe como hacerlo
    assert "klem-instalar" in salida and "SOLO" in salida


def test_herramientas_auto_no_se_caen_entre_mensajes(orq, monkeypatch):
    """Si las herramientas cambian entre mensajes, llama.cpp relee el chat entero: en modo auto solo crecen."""
    filas = [{"rol": "user", "contenido": "busca en internet el clima de hoy", "extra": {}},
             {"rol": "assistant", "contenido": "listo", "extra": {}},
             {"rol": "user", "contenido": "gracias", "extra": {}}]
    chat = {"herramientas": ["auto"]}
    assert "web" in orq["grupos_por_texto"](filas[0]["contenido"])
    assert "web" in orq["grupos_efectivos"](chat, filas)
    cfg = dict(orq["leer_config"](), herramientasFijas=False)
    monkeypatch.setitem(orq, "leer_config", lambda: cfg)
    assert "web" not in orq["grupos_efectivos"](chat, filas)          # como antes


def test_generacion_junta_los_trozos_de_texto(orq):
    """Antes era un evento por token; ahora se juntan sin perder el orden ni el texto."""
    import asyncio

    async def correr():
        g = orq["Generacion"]("x")
        for trozo in ("Ho", "la", " mundo"):
            g.emitir({"t": "pensando", "texto": trozo})
        for trozo in ("A", "B"):
            g.emitir({"t": "texto", "texto": trozo})
        g.emitir({"t": "herramienta", "id": "1"})
        g.emitir({"t": "texto", "texto": "C"})
        await asyncio.sleep(0.15)                  # el ultimo se publica solo, sin otro evento detras
        return [(e["t"], e.get("texto"), e["n"]) for e in g.eventos]
    assert asyncio.run(correr()) == [("pensando", "Hola mundo", 0), ("texto", "AB", 1), ("herramienta", None, 2),
                                     ("texto", "C", 3)]


def test_editar_con_id_invalido_da_400(cliente):
    c = cliente.post("/api/chats", json={}).json()
    assert cliente.post(f"/api/chats/{c['id']}/editar", json={"id": "abc", "texto": "x"}).status_code == 400


def test_skills_en_carpeta_formato_estandar(orq, monkeypatch, tmp_path):
    """skills/nombre/SKILL.md (formato estandar agentskills.io) se lista con su description y se lee entera."""
    import herramientas_codigo as hc
    (tmp_path / "propia.md").write_text("# Guia propia\nhola", encoding="utf-8")
    (tmp_path / "ajena" / "references").mkdir(parents=True)
    (tmp_path / "ajena" / "SKILL.md").write_text("---\nname: ajena\ndescription: Hace algo util\n---\n# Titulo\ncuerpo",
                                                encoding="utf-8")
    (tmp_path / "ajena" / "references" / "extra.md").write_text("x", encoding="utf-8")
    monkeypatch.setattr(hc, "SKILLS", tmp_path)
    esp = hc.Espacio.__new__(hc.Espacio)
    esp.maximo = 10000
    assert hc.Espacio.lista_skills() == ["ajena", "propia"]
    assert "- ajena: Hace algo util" in esp.ver_skill() and "- propia: Guia propia" in esp.ver_skill()
    leida = esp.ver_skill("ajena")
    assert "cuerpo" in leida and "references/extra.md" in leida


def test_mirar_web_no_llega_al_pc(orq, tmp_path):
    """La captura corre fuera del encierro: el perfil manda lo local a un proxy muerto (sin eso llegan las 4 visitas)."""
    import asyncio
    import http.server
    import shutil
    import threading
    import pytest
    if not shutil.which("firefox"):
        pytest.skip("sin firefox")
    visitas = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            visitas.append(self.path)
            self.send_response(200)
            self.end_headers()
        do_POST = do_GET

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    p = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    html = tmp_path / "pagina.html"
    html.write_text(f'<h1>hola</h1><img src="http://localhost:{p}/a"><img src="http://127.0.0.1:{p}/b">'
                    f'<script>fetch("http://127.0.0.1:{p}/c",{{method:"POST"}}).catch(()=>{{}})</script>')
    datos = asyncio.run(orq["capturar"](html.as_uri(), 600, 400))
    srv.shutdown()
    assert datos[:4] == b"\x89PNG" and visitas == []


def test_capturas_de_mirar_web_le_llegan_al_modelo(orq, monkeypatch, tmp_path):
    (tmp_path / "c.png").write_bytes(b"\x89PNGfalso")
    monkeypatch.setitem(orq, "carpeta_ia", lambda clave, sub, cfg=None: tmp_path)
    monkeypatch.setitem(orq, "bloque_memoria", lambda: "")
    llamada = {"id": "m1", "type": "function", "function": {"name": "mirar_web", "arguments": "{}"}}
    filas = [{"rol": "user", "contenido": "haz una pagina", "extra": {}},
             {"rol": "assistant", "contenido": "", "extra": {"tool_calls": [llamada]}},
             {"rol": "tool", "contenido": "Capturas listas", "extra": {"tool_call_id": "m1", "nombre": "mirar_web",
              "adjuntos": [{"tipo": "imagen", "nombre": "c.png", "vista": "celular"}]}}]
    msgs = orq["mensajes_para_modelo"]({"herramientas": ["web"]}, filas)
    assert msgs[-1]["role"] == "user" and any(x.get("type") == "image_url" for x in msgs[-1]["content"])
    filas.append({"rol": "assistant", "contenido": "listo", "extra": {}})          # ya paso: no se repite
    assert not any(m["role"] == "user" and isinstance(m["content"], list) for m in orq["mensajes_para_modelo"]({}, filas))


def test_chats_nuevos_en_automatico(cliente):
    """28-10: el usuario quiere que deje todo listo solo: sin decir nada, el chat parte en automatico."""
    assert cliente.post("/api/chats", json={}).json()["auto"] is True
    assert cliente.post("/api/chats", json={"auto": False}).json()["auto"] is False
