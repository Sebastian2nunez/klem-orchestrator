"""Utilidades del nucleo: rutas entre sistemas, prompts por rol, linea de llama-server, informe del motor H3."""
import json
from pathlib import Path


def test_ruta_os_traduce_rutas_con_letra_de_disco(orq, monkeypatch):
    monkeypatch.setitem(orq["DISCOS"], "D", "/mnt/d")
    assert orq["ruta_os"](r"D:\IA\modelos-llm\x.gguf") == "/mnt/d/IA/modelos-llm/x.gguf"
    assert orq["ruta_os"]("/home/yo/x.gguf") == "/home/yo/x.gguf"
    assert orq["ruta_os"](r"Z:\nada") == r"Z:\nada"            # disco sin montar: se deja igual


def test_carpeta_ia_usa_config_seccion_linux_y_defecto(orq, monkeypatch, tmp_path):
    monkeypatch.setitem(orq["DISCOS"], "D", str(tmp_path))
    assert orq["carpeta_ia"]("kvDir", "kv-cache", {}) == tmp_path / "IA" / "kv-cache"
    assert orq["carpeta_ia"]("kvDir", "kv-cache", {"kvDir": "/datos/kv"}) == Path("/datos/kv")
    cfg = {"kvDir": r"D:\IA\kv", "linux": {"kvDir": "/home/yo/ia/kv"}}
    assert orq["carpeta_ia"]("kvDir", "kv-cache", cfg) == Path("/home/yo/ia/kv")
    monkeypatch.delitem(orq["DISCOS"], "D")
    assert orq["carpeta_ia"]("kvDir", "kv-cache", {}) == orq["IA_LINUX"] / "kv-cache"


def test_prompt_rol(orq):
    texto = orq["prompt_rol"]("revisor")
    assert texto.startswith("[Rol: revisor]") and "<!--" not in texto
    assert orq["prompt_rol"]("no-existe") == ""
    assert orq["prompt_rol"]("../../etc/passwd") == ""


def test_comando_llama_basico(orq, monkeypatch):
    monkeypatch.setitem(orq, "ayuda_llama", lambda exe: "--api-key --cache-reuse --n-cpu-moe")
    m = {"id": "m", "archivo": "/x/modelo.gguf", "cpuMoe": 30, "hilos": 6, "ubatch": 2048, "piensa": True}
    aj = {"ctx": 32768, "kv": "q8_0", "topePensar": -1, "esfuerzo": "high"}
    args, _ = orq["comando_llama"](m, aj)
    linea = " ".join(args)
    assert "-c 32768" in linea and "--cache-type-k q8_0" in linea
    assert "--n-cpu-moe 30" in linea and "-ub 2048" in linea and "-t 6" in linea
    assert "--api-key" in linea and "--host 127.0.0.1" in linea


def test_reserva_de_pensamiento_sin_tope(orq, monkeypatch):
    """topePensar -1 (sin tope) antes RESTABA 1 a la reserva: ahora guarda espacio para pensar."""
    import asyncio
    import types
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(evento=lambda t: None))
    cfg = orq["leer_config"]()
    cfg["ajustes"]["m"] = {"ctx": 16000, "topePensar": -1}
    monkeypatch.setitem(orq, "leer_config", lambda: cfg)
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "x" * 30000},
            {"role": "assistant", "content": "y" * 3000}, {"role": "user", "content": "z"}]
    cuerpo, reg = {"messages": msgs}, {}
    asyncio.run(orq["ajustar_contexto"](cuerpo, {"id": "m", "nombre": "M", "piensa": True, "motor": "strata"}, reg))
    assert "recorte" in reg                      # con la reserva correcta, 13k tokens no caben en 16k


def test_resumen_motor_h3(orq, tmp_path):
    d = {"sampling_passes": [{"step_seconds": [20, 14, 14]}], "offload": {"pinned_layer_count": 25, "streamed_layer_count": 25},
         "sampling_memory": {"steps": [{"process_delta": {"read_bytes": 4 * 2**30}}, {"process_delta": {"read_bytes": 2**31}}]},
         "config": {"attention": "sage2/sage2"}, "load_seconds": 29.4}
    (tmp_path / "video.engine.json").write_text(json.dumps(d))
    linea = orq["resumen_motor_h3"](tmp_path, "video.mp4")
    assert "3×16.0 s" in linea and "25/50" in linea and "2.0 GB/paso" in linea and "sage2" in linea
    assert orq["resumen_motor_h3"](tmp_path / "nada") == ""


def test_todas_las_partes_bajo_610_lineas():
    partes = Path(__file__).resolve().parent.parent / "orquestador" / "partes"
    largas = {f.name: n for f in partes.glob("*.py") if (n := len(f.read_text(encoding="utf-8").splitlines())) >= 610}
    assert not largas, f"partes muy largas (AGENTS.md pide < 610 lineas): {largas}"


def test_proyecto_con_nombre_invalido_da_400_y_no_500(cliente, orq, monkeypatch, tmp_path):
    """11_proyectos usaba HTTPException sin importarla: un nombre raro terminaba en error 500."""
    monkeypatch.setitem(orq, "_raices_proyectos", lambda: [tmp_path])
    assert cliente.get("/api/proyectos/.oculto").status_code == 400
    assert cliente.get("/api/proyectos/noexiste").status_code == 404


def test_apagar_en_modo_ia_devuelve_lo_cerrado(orq, monkeypatch):
    """Al apagar en modo IA se llamaba a la funcion de Windows: no se reabrian los programas ni volvia el perfil."""
    import asyncio
    import types
    llamadas = []
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(proc=None, evento=lambda t: None))
    monkeypatch.setitem(orq, "matar_por_puerto", lambda *a: False)
    monkeypatch.setitem(orq, "detener_servicio", lambda n: "detenido")
    monkeypatch.setitem(orq, "restaurar_modo", lambda: llamadas.append("restaurar"))
    monkeypatch.setitem(orq["modo_estado"], "modo", "ia")
    monkeypatch.setattr(orq["os"], "_exit", lambda c: llamadas.append("salir"))

    async def correr():
        await orq["api_apagar"]()
        await asyncio.sleep(0.6)
    asyncio.run(correr())
    assert llamadas == ["restaurar", "salir"]


def test_auto_no_manda_todo_al_constructor(orq, monkeypatch):
    """Los chats de la app traen 'web': antes eso bastaba para que 'auto' eligiera el constructor hasta para un 'hola'."""
    import types
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(modelo=None))
    web = orq["esquemas_chat"]({"herramientas": ["web"]})
    archivos = orq["esquemas_chat"]({"herramientas": ["archivos"]})
    hola = [{"role": "user", "content": "hola, como estas?"}]
    assert orq["elegir_rol"]({"messages": hola, "tools": web})[0] == "investigador"   # con web, nunca el sin filtros
    assert orq["elegir_rol"]({"messages": hola})[0] == "chat"
    assert orq["elegir_rol"]({"messages": hola, "tools": archivos})[0] == "constructor"
    assert orq["elegir_rol"]({"messages": [{"role": "user", "content": "arregla el error en main.py"}], "tools": web})[0] == "constructor"


def test_metodo_de_trabajo_solo_con_archivos_y_una_vez(orq):
    import herramientas_codigo as hc
    marca = hc.REGLAS_HERRAMIENTAS.splitlines()[0]
    m = {"id": "x", "nombre": "X"}
    con = {"messages": [{"role": "user", "content": "hola"}], "tools": orq["esquemas_chat"]({"herramientas": ["archivos"]})}
    orq["agregar_contexto_sistema"](con, m, "constructor")
    orq["agregar_contexto_sistema"](con, m, "constructor")          # el chat lo vuelve a mandar en cada paso
    assert con["messages"][0]["content"].count(marca) == 1
    sin = {"messages": [{"role": "user", "content": "hola"}], "tools": orq["esquemas_chat"]({"herramientas": ["web"]})}
    orq["agregar_contexto_sistema"](sin, m, "chat")
    assert marca not in sin["messages"][0]["content"] and "[Como trabajar]" in sin["messages"][0]["content"]


def test_metodo_solo_nombra_herramientas_que_existen():
    """El metodo y la skill mandaban a usar deshacer_cambio, que no existia como herramienta."""
    import re
    import herramientas_codigo as hc
    nombres = {e["function"]["name"] for e in hc.ESQUEMAS_DELEGADO + [hc.ESQUEMA_VERIFICAR]}
    citadas = set(re.findall(r"\b([a-z]+_[a-z_]+)\b", hc.REGLAS_HERRAMIENTAS)) - {"tal_cual"}
    assert citadas - nombres <= {"consultar_a_otro_modelo"}, citadas - nombres


def test_deshacer_cambio_devuelve_el_respaldo(tmp_path):
    import herramientas_codigo as hc
    esp = hc.Espacio([str(tmp_path)])
    (tmp_path / "a.py").write_text("x = 1\n")
    assert "Listo" in hc.despachar(esp, "editar_archivo", {"ruta": "a.py", "buscar": "x = 1", "reemplazar": "x = 2"})
    assert (tmp_path / "a.py").read_text() == "x = 2\n"
    assert "volvio" in hc.despachar(esp, "deshacer_cambio", {"ruta": "a.py"})
    assert (tmp_path / "a.py").read_text() == "x = 1\n"


def test_ruta_sin_la_barra_del_inicio_no_duplica_la_carpeta(tmp_path):
    """El modelo escribia 'datos/x/proyecto' (sin la / inicial) y salia /datos/x/proyecto/datos/x/proyecto."""
    import herramientas_codigo as hc
    proyecto = tmp_path / "proyecto"
    proyecto.mkdir()
    esp = hc.Espacio([str(proyecto)])
    assert esp.ruta(str(proyecto).lstrip("/")) == proyecto.resolve()
    assert esp.ruta(str(proyecto / "a.py").lstrip("/")) == (proyecto / "a.py").resolve()
    assert esp.ruta("sub/a.py") == (proyecto / "sub" / "a.py").resolve()


def test_git_guardar_en_el_proyecto_del_chat(tmp_path):
    import shutil
    import herramientas_codigo as hc
    if not shutil.which("git"):
        return
    esp = hc.Espacio([str(tmp_path)])
    (tmp_path / "a.py").write_text("x = 1\n")
    assert "UN proyecto" in esp.git_guardar(".", "primera")       # zona de trabajo general: se sigue pidiendo un proyecto
    esp.raiz_es_proyecto = True                                     # chat con carpeta: la raiz es el proyecto
    assert "Error" not in esp.git_guardar(".", "primera")


def test_reposo_de_la_voz_no_apaga_una_voz_en_curso(orq, monkeypatch):
    """Una voz de mas de 45 s era apagada a la mitad por la tarea de reposo de la voz anterior."""
    import asyncio
    import types
    apagados = []
    monkeypatch.setitem(orq, "ESPERA_VOZ", 0.05)
    monkeypatch.setitem(orq, "liberar_voz", lambda: apagados.append(1) or asyncio.sleep(0))
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(modelo=object()))
    monkeypatch.setitem(orq, "reposo_voz", {"ultimo": 0.0, "previo": None, "en_uso": 1})
    asyncio.run(orq["_reposo_voz"]())
    assert apagados == []                                # hay una voz trabajando: no se toca
    orq["reposo_voz"]["en_uso"] = 0
    asyncio.run(orq["_reposo_voz"]())
    assert apagados == [1]                               # ya nadie la usa y paso el tiempo: se libera


def test_internet_va_al_investigador_y_no_al_modelo_sin_filtros(orq, monkeypatch):
    """El de chat es sin filtros: sirve para conversar e imagenes, pero investigando inventa y cita mal."""
    import types
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(modelo=None))
    rol = lambda texto, grupos: orq["elegir_rol"]({"messages": [{"role": "user", "content": texto}],
                                                   "tools": orq["esquemas_chat"]({"herramientas": grupos})})[0]
    assert rol("busca el precio del dolar hoy", ["web"]) == "investigador"
    assert rol("hazme una imagen de un gato", ["imagen"]) == "chat"
    assert rol("instalame este mod de lethal company", ["terminal", "web"]) == "constructor"
    assert orq["leer_config"]()["roles"]["investigador"]                 # configs viejas lo reciben solas


def test_detecta_moe_por_la_cabecera_del_gguf(orq, tmp_path):
    """MiroThinker es MoE (128 expertos) pero no dice "-A3B" en el nombre: se agregaba como "mas grande que la tarjeta"."""
    import struct

    def cadena(s):
        b = s.encode()
        return struct.pack("<Q", len(b)) + b
    kv = [cadena("general.architecture") + struct.pack("<I", 8) + cadena("qwen3moe"),
          cadena("general.tags") + struct.pack("<IIQ", 9, 8, 2) + cadena("a") + cadena("bb"),
          cadena("qwen3moe.block_count") + struct.pack("<II", 4, 48),
          cadena("qwen3moe.expert_count") + struct.pack("<II", 4, 128)]
    f = tmp_path / "MiroThinker.gguf"
    f.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, len(kv)) + b"".join(kv))
    assert orq["gguf_expertos"](f) == 128
    densa = tmp_path / "denso.gguf"
    densa.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, 1) + kv[0])
    assert orq["gguf_expertos"](densa) == 0 and orq["gguf_expertos"](tmp_path / "no-existe.gguf") == 0


def test_modo_juego_automatico_detecta_juegos_de_steam(orq, monkeypatch):
    """Con el modelo cargado (6,5 GB de 8) un juego quedaba sin VRAM si no apretabas "modo juego"."""
    import asyncio
    procesos = {"reaper": []}
    monkeypatch.setitem(orq, "_procesos_de", lambda n: procesos.get(n, []))
    juego = (1, ["reaper", "SteamLaunch", "AppId=3722330", "--", "proton", "ShiftAtMidnight.exe"])
    steamvr = (2, ["reaper", "SteamLaunch", "AppId=250820", "--", "vrstartup.sh"])
    assert orq["juego_de_steam"]() == ""
    procesos["reaper"] = [steamvr]
    assert orq["juego_de_steam"]() == ""                       # SteamVR solo: la IA sirve dentro del visor
    procesos["reaper"] = [steamvr, juego]
    assert orq["juego_de_steam"]() == "3722330"

    import types
    llamadas = []
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(evento=lambda *a: None))
    monkeypatch.setitem(orq, "restaurar_modo", lambda: llamadas.append("restaurar"))
    monkeypatch.setitem(orq["modo_estado"], "modo", "juego")
    monkeypatch.setitem(orq["modo_estado"], "auto", "3722330")
    asyncio.run(orq["salir_de_modo"]("juego"))
    assert llamadas == ["restaurar"] and orq["modo_estado"].get("ignorar") == "3722330"   # salio a mano: no re-entrar
    orq["modo_estado"].pop("ignorar", None)


def test_en_ram_y_plan_ram(orq, tmp_path, monkeypatch):
    f = tmp_path / "modelo.gguf"
    f.write_bytes(b"x" * 3 * 2**20)
    dentro, total = orq["en_ram"](f)
    assert total == 3 * 2**20 and 0 <= dentro <= total
    ahora = __import__("time").time()
    monkeypatch.setitem(orq["ram_estado"], "uso", {"a": [ahora] * 5, "b": [ahora] * 3, "c": [ahora]})
    ms = [{"id": x} for x in "abcd"]
    gb = 2**30
    # el cargado va primero aunque no se use; despues por uso, saltando lo que no cabe
    plan = orq["plan_ram"](ms, {"id": "d"}, 10 * gb, {"a": 8 * gb, "b": 3 * gb, "c": 1 * gb, "d": 2 * gb})
    assert [m["id"] for m in plan] == ["d", "a"]
    plan = orq["plan_ram"](ms, None, 10 * gb, {"a": 8 * gb, "b": 3 * gb, "c": 1 * gb, "d": 2 * gb})
    assert [m["id"] for m in plan] == ["a", "c"]
    # 28-10: el constructor va antes que los mas usados y, si no cabe entero, en parte (Tiel 25 GB, presupuesto ~20)
    monkeypatch.setitem(orq, "leer_config", lambda: {"roles": {"constructor": "t"}})
    plan = orq["plan_ram"](ms + [{"id": "t"}], None, 10 * gb, {"a": 8 * gb, "b": 3 * gb, "c": 1 * gb, "t": 25 * gb})
    assert [m["id"] for m in plan] == ["t"] and plan[0]["_hasta"] == 10 * gb
    plan = orq["plan_ram"](ms + [{"id": "t"}], None, 30 * gb, {"a": 8 * gb, "b": 3 * gb, "c": 1 * gb, "t": 25 * gb})
    assert [m["id"] for m in plan] == ["t", "b", "c"] and "_hasta" not in plan[0]


def test_galeria_borra_varios_de_una_vez(cliente, orq, monkeypatch, tmp_path):
    for n in ("a.png", "b.png", "c.wav"):
        (tmp_path / n).write_bytes(b"x")
    monkeypatch.setitem(orq, "raices_galeria", lambda: {"m": tmp_path})
    r = cliente.post("/api/galeria/borrar", json={"items": [{"raiz": "m", "ruta": "a.png"}, {"raiz": "m", "ruta": "c.wav"},
                                                            {"raiz": "m", "ruta": "no-existe.png"}, {"raiz": "m", "ruta": "../x"}]})
    assert r.status_code == 200 and r.json()["movidos"] == 2 and len(r.json()["fallidos"]) == 2
    assert sorted(p.name for p in (tmp_path / "_papelera").iterdir()) == ["a.png", "c.wav"]
    assert (tmp_path / "b.png").exists()
    # la forma de uno solo sigue andando
    assert cliente.post("/api/galeria/borrar", json={"raiz": "m", "ruta": "b.png"}).json()["movidos"] == 1


def test_pedido_invalido_no_deja_el_turno_tomado(orq, cliente, monkeypatch):
    """26-10: "messages": ["hola"] reventaba despues de tomar el turno y todos los pedidos siguientes esperaban para siempre."""
    g = orq["Gestor"]()

    async def asegurar(m):
        pass
    g.asegurar = asegurar
    monkeypatch.setitem(orq, "gestor", g)
    monkeypatch.setattr(g, "resolver", lambda nombre: {"id": "m", "nombre": "M"})
    r = cliente.post("/v1/chat/completions", json={"model": "chat", "messages": ["hola"]})
    assert r.status_code == 503 and "pedido invalido" in r.json()["error"]["message"]
    assert not g.turno.ocupado
    assert cliente.post("/v1/chat/completions", json=[1, 2]).status_code == 400


def test_auto_no_confunde_palabras_con_codigo(orq):
    assert not orq["es_de_codigo"]("necesito terapia de pareja")
    assert orq["es_de_codigo"]("tengo un bug en el login") and orq["es_de_codigo"]("def suma(a, b):")
    assert orq["es_de_codigo"]("como uso esta api")


def test_leer_config_devuelve_copia(orq):
    a = orq["leer_config"]()
    a["roles"]["chat"] = "otro-modelo-que-no-existe"
    assert orq["leer_config"]()["roles"].get("chat") != "otro-modelo-que-no-existe"


def test_aprobacion_no_manda_el_comando_a_ntfy(orq, monkeypatch):
    import asyncio
    import avisos
    mandados = []

    async def avisar(titulo, texto, *a, **k):
        mandados.append(texto)
    monkeypatch.setattr(avisos, "avisar", avisar)
    monkeypatch.setitem(avisos.D, "leer_config", lambda: {"avisos": {"activo": True, "tema": "t"}, "urlPublica": "https://pc.ts.net"})
    monkeypatch.setitem(avisos.D, "evento", lambda t: None)

    async def probar():
        avisos.nueva_aprobacion("Ejecutar comando", "Carpeta: /home/yo/secreto\n\ncat clave.txt")
        await asyncio.sleep(0)
    asyncio.run(probar())
    assert mandados and "secreto" not in mandados[0] and "clave" not in mandados[0]


def test_comando_llama_binario_cache_de_expertos_y_dflash(orq, monkeypatch, tmp_path):
    exe = tmp_path / "llama-server"
    exe.write_text("")
    drafter = tmp_path / "d.gguf"
    drafter.write_text("")
    monkeypatch.setitem(orq, "LLAMA_MAINLINE", str(exe))
    monkeypatch.setitem(orq, "ayuda_llama", lambda e: "--n-cpu-moe moe-cache-mib draft-dflash ngram-mod draft-mtp")
    m = {"id": "m", "archivo": "/x/tiel-mtp.gguf", "cpuMoe": 36, "binario": "mainline", "moeCacheMib": 2048}
    args, _ = orq["comando_llama"](m, {"ctx": 8192, "kv": "q8_0"})
    assert args[0] == str(exe) and args[args.index("--moe-cache-mib") + 1] == "2048"
    args, _ = orq["comando_llama"](m, {"ctx": 8192, "kv": "q8_0", "moeCacheFalla": True})
    assert "--moe-cache-mib" not in args
    b = {"id": "b", "archivo": "/x/bonsai.gguf", "dflash": str(drafter), "dflashN": 3, "specNgram": True}
    args, _ = orq["comando_llama"](b, {"ctx": 8192, "kv": "q4_0"})
    assert args[args.index("-md") + 1] == str(drafter) and "draft-dflash,ngram-mod" in args
    assert args[args.index("--spec-draft-n-max") + 1] == "3"
    m2 = dict(m, binario="no-existe")
    assert orq["comando_llama"](m2, {"ctx": 8192, "kv": "q8_0"})[0][0] == orq["LLAMA_EXE"]   # vuelve al de PrismML


def test_opcional_que_fallo(orq):
    f = orq["opcional_que_fallo"]
    assert f(["-md", "x", "--spec-type", "draft-dflash,ngram-mod"], {})[0] == "dflashFalla"
    assert f(["--moe-cache-mib", "2048", "--spec-type", "draft-mtp,ngram-mod"], {})[0] == "moeCacheFalla"
    assert f(["--spec-type", "draft-mtp,ngram-mod"], {})[0] == "mtpIntegradoFalla"      # antes no lo veia con ngram
    assert f(["--spec-type", "ngram-mod"], {}) is None



def test_cliente_que_se_va_justo_al_cargar_suelta_el_turno(orq, monkeypatch):
    """28-10: si el modelo terminaba de cargar mientras el cliente no leia y el cliente se iba, nadie soltaba el turno."""
    import asyncio
    import types
    g = orq["Gestor"]()
    async def asegurar(m):
        await asyncio.sleep(0.8)
    g.asegurar = asegurar
    monkeypatch.setitem(orq, "gestor", g)
    monkeypatch.setattr(g, "resolver", lambda nombre: {"id": "m", "nombre": "M", "motor": "strata"})
    pedido = types.SimpleNamespace(body=lambda: asyncio.sleep(0, json.dumps(
        {"model": "chat", "stream": True, "messages": [{"role": "user", "content": "hola"}]}).encode()))

    async def correr():
        resp = await orq["_proxy"](pedido, "/v1/chat/completions")
        gen = resp.body_iterator
        assert (await gen.__anext__()).startswith(b":")      # espera la carga
        await asyncio.sleep(1)                                # ya cargo, pero el cliente no volvio a leer
        await gen.aclose()                                    # y se fue
        await asyncio.sleep(0.05)
        return g.turno.ocupado
    assert asyncio.run(correr()) is False


def test_vigilante_suelta_un_turno_perdido_y_no_uno_vivo(orq, monkeypatch, tmp_path):
    """Si la tarea que tenia el turno termino sin soltarlo, la cola quedaba trabada; uno largo pero vivo no se toca."""
    import asyncio
    import types
    eventos = []
    monkeypatch.setitem(orq, "LOGDIR", tmp_path)

    async def correr():
        g = types.SimpleNamespace(turno=orq["Turno"](), evento=eventos.append, modelo=None)
        monkeypatch.setitem(orq, "gestor", g)
        orq["revisar_turno_perdido"].visto = None
        vivo = asyncio.ensure_future(g.turno.tomar("video"))         # sigue vivo: no se suelta
        await vivo
        largo = asyncio.ensure_future(asyncio.sleep(5))
        g.turno.dueno(largo)
        orq["revisar_turno_perdido"]()
        orq["revisar_turno_perdido"]()
        assert g.turno.ocupado and not eventos
        largo.cancel()
        await asyncio.sleep(0)
        espera = asyncio.ensure_future(g.turno.tomar("chat"))
        await asyncio.sleep(0)
        orq["revisar_turno_perdido"]()                              # la primera vez solo lo anota
        assert g.turno.ocupado
        orq["revisar_turno_perdido"]()
        await asyncio.wait_for(espera, 1)                           # el que esperaba recibe el turno
        assert g.turno.motivo == "chat" and "Turno perdido" in eventos[0]
    asyncio.run(correr())


def test_cada_pedido_deja_su_traza(orq, cliente, monkeypatch, tmp_path):
    """registros/pedidos.jsonl: cuanto tardo cada etapa; /api/trazas lo devuelve con medianas."""
    g = orq["Gestor"]()

    async def asegurar(m):
        pass
    g.asegurar = asegurar
    monkeypatch.setitem(orq, "gestor", g)
    monkeypatch.setitem(orq, "TRAZAS", tmp_path / "pedidos.jsonl")
    monkeypatch.setattr(g, "resolver", lambda nombre: {"id": "m", "nombre": "M"})
    for _ in range(2):
        cliente.post("/v1/chat/completions", json={"model": "chat", "messages": ["hola"]})
    r = cliente.get("/api/trazas").json()
    assert len(r["pedidos"]) == 2 and r["pedidos"][0]["estado"] == "error"
    assert isinstance(r["pedidos"][0]["cola"], float) and r["resumen"]["carga"]["n"] == 2


def test_memoria_sobrevive_al_reinicio(orq, monkeypatch):
    """28-10: tras cada reinicio Tiel releia 50-90k tokens (2-3 min) porque lo guardado solo se anotaba en la RAM."""
    import asyncio
    llamadas = []

    async def slot(accion, archivo, **_):
        llamadas.append((accion, archivo))
        return {"n_saved": 5000} if accion == "save" else {"n_restored": 5000}

    monkeypatch.setitem(orq, "slot_accion", slot)
    monkeypatch.setitem(orq, "puerto_abierto", lambda _: True)
    cfg = {"ajustes": {"m1": {"ctx": 1000, "kv": "q8_0"}}}
    monkeypatch.setitem(orq, "leer_config", lambda: cfg)
    m = {"id": "m1", "archivo": "m1.gguf", "nombre": "M1"}

    async def probar():
        g = orq["Gestor"]()
        g.modelo, g.estado = m, "listo"
        await g._guardar_memoria()
        tras_reinicio = orq["Gestor"]()               # el proceso nuevo lo lee del disco
        await tras_reinicio._restaurar_memoria(m)
        assert llamadas[-1][0] == "restore"
        assert tras_reinicio.memoria == {} and orq["Gestor"]().memoria == {}     # se usa una sola vez

        llamadas.clear()
        g2 = orq["Gestor"]()
        g2.modelo, g2.estado = m, "listo"
        await g2._guardar_memoria()
        cfg["ajustes"]["m1"]["ctx"] = 2000            # con otro contexto el slot no sirve: ni se intenta
        await orq["Gestor"]()._restaurar_memoria(m)
        assert [a for a, _ in llamadas] == ["save"]

    asyncio.run(probar())


def test_recortes_sobreviven_al_reinicio(orq, monkeypatch):
    """La clave y la huella no pueden depender de hash(), que cambia en cada arranque de Python."""
    assert orq["_huella"]({"role": "user", "content": "hola"}) == orq["_huella"]({"role": "user", "content": "hola"})
    assert len(orq["_huella"]({"role": "user", "content": "hola"})) == 40
    monkeypatch.setitem(orq, "CORTES", {"c": 7})
    monkeypatch.setitem(orq, "RESUMENES", {"c": (7, "resumen", "huella")})
    orq["guardar_recortes"]()
    orq["CORTES"].clear()
    orq["RESUMENES"].clear()
    orq["cargar_recortes"]()
    assert orq["CORTES"] == {"c": 7}
    previo = orq["RESUMENES"]["c"]
    assert previo[0] == 7 and previo[1] == "resumen" and previo[2] == "huella"
