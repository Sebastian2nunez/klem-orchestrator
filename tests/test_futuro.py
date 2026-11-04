"""Encargos, busqueda en chats y serie de tomas. Sin modelos ni tarjeta."""
import asyncio

import pytest


PLAN = {"objetivo": "o", "tareas": [{"id": 1, "titulo": "a", "estado": "hecha", "verificar": "pytest", "nota": "dice que si"},
                                    {"id": 2, "titulo": "b", "estado": "hecha", "verificar": ""}]}


def test_informe_no_dice_completo_sin_comprobar(orq):
    inf = orq["informe_encargo"]
    t, v = inf({"titulo": "x"}, PLAN, {1: {"ok": True, "texto": ""}}, "fin")
    assert v.startswith("HECHO SIN COMPROBAR") and "no comprobado" in t
    plan = {"tareas": [PLAN["tareas"][0]]}
    assert inf({}, plan, {1: {"ok": True, "texto": ""}}, "")[1].startswith("COMPLETO")
    t, v = inf({}, plan, {1: {"ok": False, "texto": "FALLO AQUI"}}, "")
    assert v.startswith("INCOMPLETO") and "FALLO AQUI" in t
    plan2 = {"tareas": [{"id": 1, "titulo": "a", "estado": "fallida"}]}
    t, v = inf({}, plan2, {}, "")
    assert v.startswith("INCOMPLETO") and "Pendiente" in t


def test_encargo_no_pisa_un_plan_a_medias(orq, tmp_path, monkeypatch):
    hc = orq["_hc"]()
    orig = hc.Espacio
    monkeypatch.setattr(hc, "Espacio", lambda *a: orig([str(tmp_path)]))
    monkeypatch.setitem(orq, "_hc", lambda: hc)
    val = orq["validar_encargo"]
    assert "objetivo" in val("app", "", "1. x")
    assert "tareas" in val("app", "algo", "")
    assert val("app", "algo", "1. Hacer x | verificar: true") == ""
    hc.crear_plan(hc.Espacio(), "app", "antes", "1. Otra cosa", True)
    assert "pendientes" in val("app", "algo", "1. Hacer x")


def test_encargo_no_toma_toda_la_zona_de_trabajo(orq, tmp_path, monkeypatch):
    """Un chat sin carpeta mandaba "." y el autopiloto hacia git init y "git add -A" de todos los proyectos."""
    hc = orq["_hc"]()
    orig = hc.Espacio
    monkeypatch.setattr(hc, "Espacio", lambda *a: orig([str(tmp_path)]))
    monkeypatch.setitem(orq, "_hc", lambda: hc)
    assert "UN proyecto" in orq["validar_encargo"](".", "algo", "1. Hacer x")
    assert not (tmp_path / ".ia").exists()
    hc.crear_plan(hc.Espacio(), ".", "o", "1. x", True)
    assert "UN proyecto" in orq["Autopiloto"]().iniciar(".", "constructor", 0)


def test_verificacion_sin_codigo_no_cuenta_como_aprobada(orq):
    falla = orq["verificacion_fallo"]
    assert not falla("[codigo 0, 0.1 s]\nok")
    assert falla("[codigo 1, 0.1 s]\nmal")
    assert falla("[codigo 0, 0.1 s]\nTraceback (most recent call last):")
    assert falla("Error: no ejecute el programa.")
    assert falla("")


def _encargo_real(orq, tmp_path, monkeypatch):
    import types
    hc = orq["_hc"]()
    orig = hc.Espacio
    monkeypatch.setattr(hc, "Espacio", lambda *a: orig([str(tmp_path)]))
    monkeypatch.setitem(orq, "_hc", lambda: hc)
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(evento=lambda t: None))

    async def avisar(*a, **k):
        return True
    monkeypatch.setattr(orq["avisos"], "avisar", avisar)
    return hc


def test_encargo_de_punta_a_punta_y_reintento(orq, tmp_path, monkeypatch):
    hc = _encargo_real(orq, tmp_path, monkeypatch)
    estados = iter([["hecha", "fallida"], ["hecha", "hecha"]])
    vistos = []

    async def autopiloto_falso(it, d):
        plan = hc.leer_plan(hc.Espacio(), d["ruta"])
        vistos.append([t["estado"] for t in plan["tareas"]])
        for t, e in zip(plan["tareas"], next(estados)):
            t["estado"] = e
        hc.guardar_plan(hc.Espacio(), d["ruta"], plan)
        it["mensaje"] = "fin"
    monkeypatch.setattr(orq["cola"], "_autopiloto", autopiloto_falso)
    it = {"id": "e1", "titulo": "T", "estado": "trabajando"}
    d = {"ruta": "app", "objetivo": "o", "tareas": "1. Uno | verificar: true\n2. Dos | verificar: false"}
    asyncio.run(orq["trabajo_encargo"](it, d))
    assert it["estado"] == "error" and it["mensaje"].startswith("INCOMPLETO")
    assert (tmp_path / "app" / "INFORME-ENCARGO.md").is_file()
    asyncio.run(orq["trabajo_encargo"](it, d))             # reintentar: lo que fallo vuelve a intentarse
    assert vistos[1] == ["hecha", "pendiente"]
    assert it["mensaje"].startswith("INCOMPLETO")          # la tarea 2 dice "hecha", pero su comprobacion (false) no paso
    assert "NO paso" in (tmp_path / "encargos" / "e1.md").read_text(encoding="utf-8")


class _ClienteFalso:
    """Responde a bucle_agente con la lista de respuestas del modelo."""
    def __init__(self, respuestas):
        self.respuestas, self.pedidos = list(respuestas), []

    def __call__(self, **k):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, json=None, headers=None):
        import copy
        import types
        self.pedidos.append(copy.deepcopy(json))
        datos = self.respuestas.pop(0)
        return types.SimpleNamespace(status_code=200, text="", json=lambda: {"choices": [datos]})


def _bucle(orq, monkeypatch, tmp_path, respuestas):
    import types
    falso = _ClienteFalso(respuestas)
    monkeypatch.setattr(orq["httpx"], "AsyncClient", falso)
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(id_servidor=lambda: "m", evento=lambda t: None))
    hc = orq["_hc"]()
    (tmp_path / "x.txt").write_text("hola", encoding="utf-8")
    herr = hc.ESQUEMAS_DELEGADO
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    final = asyncio.run(orq["bucle_agente"]({"id": "m", "nombre": "M"}, msgs, herr, hc.Espacio([str(tmp_path)]), 6, {}, []))
    return final, msgs, falso


def _dice(texto, fin="stop"):
    return {"message": {"content": texto}, "finish_reason": fin}


def test_bucle_rescata_llamada_escrita_como_texto(orq, monkeypatch, tmp_path):
    llamada = '<tool_call>{"name": "leer_archivo", "arguments": {"ruta": "x.txt"}}</tool_call>'
    final, msgs, _ = _bucle(orq, monkeypatch, tmp_path, [_dice(llamada), _dice("Listo, lo lei.")])
    assert final == "Listo, lo lei."
    assert any(m["role"] == "tool" and "hola" in m["content"] for m in msgs)


@pytest.mark.parametrize("primera", [_dice("Voy a leer el archivo."), _dice(""), _dice("Empece a escri", "length")])
def test_bucle_no_termina_si_anuncia_o_queda_cortado(orq, monkeypatch, tmp_path, primera):
    final, msgs, falso = _bucle(orq, monkeypatch, tmp_path, [primera, _dice("Hecho todo.")])
    assert final == "Hecho todo." and len(falso.pedidos) == 2
    assert "Mensaje del sistema" in falso.pedidos[1]["messages"][-1]["content"]


def test_bucle_insiste_solo_dos_veces(orq, monkeypatch, tmp_path):
    final, _, falso = _bucle(orq, monkeypatch, tmp_path, [_dice("Voy a mirar.")] * 3)
    assert final == "Voy a mirar." and len(falso.pedidos) == 3


@pytest.mark.parametrize("final,ok", [("(se acabaron los pasos permitidos antes de terminar) ", False), ("", False), ("Listo.", True)])
def test_tarea_sin_terminar_no_queda_hecha(orq, monkeypatch, tmp_path, final, ok):
    import collections
    import types
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(evento=lambda t: None, actividad=collections.deque()))

    async def bucle(*a, **k):
        return final
    monkeypatch.setitem(orq, "bucle_agente", bucle)
    hc = orq["_hc"]()
    tarea = {"id": 1, "titulo": "t", "estado": "en curso", "verificar": ""}
    plan = {"objetivo": "o", "tareas": [tarea]}
    r = asyncio.run(orq["Autopiloto"]()._hacer_tarea({"id": "m", "nombre": "M"}, hc.Espacio([str(tmp_path)]), tmp_path, plan, tarea, 5))
    assert r[0] is ok


class _Turno:
    def __init__(self):
        self.tomado = 0

    async def tomar(self, _):
        self.tomado += 1

    def soltar(self):
        self.tomado -= 1


def _bucle_con_caidas(orq, monkeypatch, tmp_path, respuestas, fallo_carga=None):
    import httpx
    import types
    gestor = types.SimpleNamespace(id_servidor=lambda: "m", evento=lambda t: None, turno=_Turno(), estado="listo", cargas=0, ultimo_uso=0)

    async def asegurar(m):
        gestor.cargas += 1
        if fallo_carga:
            raise fallo_carga
    gestor.asegurar = asegurar

    class Cli(_ClienteFalso):
        async def post(self, url, json=None, headers=None):
            if isinstance(self.respuestas[0], Exception):
                raise self.respuestas.pop(0)
            return await super().post(url, json, headers)
    monkeypatch.setattr(httpx, "AsyncClient", Cli(respuestas))
    monkeypatch.setitem(orq, "gestor", gestor)

    async def rapido(_):
        return None
    monkeypatch.setattr(orq["asyncio"], "sleep", rapido)
    hc = orq["_hc"]()
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    final = asyncio.run(orq["bucle_agente"]({"id": "m", "nombre": "M"}, msgs, hc.ESQUEMAS_DELEGADO, hc.Espacio([str(tmp_path)]),
                                            6, {}, [], con_turno=True))
    return final, gestor


def test_autopiloto_recarga_el_modelo_si_se_cae_y_sigue(orq, monkeypatch, tmp_path):
    import httpx
    caida = httpx.RemoteProtocolError("peer closed connection")
    final, g = _bucle_con_caidas(orq, monkeypatch, tmp_path, [caida, caida, _dice("Hecho.")])
    assert final == "Hecho." and g.estado == "caido" and g.cargas == 3 and g.turno.tomado == 0


def test_autopiloto_se_rinde_tras_tres_caidas_seguidas(orq, monkeypatch, tmp_path):
    import httpx
    final, g = _bucle_con_caidas(orq, monkeypatch, tmp_path, [httpx.ReadTimeout("colgado") for _ in range(3)])
    assert final.startswith("(el modelo devolvio un error") and g.turno.tomado == 0


def test_autopiloto_reintenta_si_no_carga_pero_no_en_modo_juego(orq, monkeypatch, tmp_path):
    final, g = _bucle_con_caidas(orq, monkeypatch, tmp_path, [], RuntimeError("se cerro al cargar"))
    assert final.startswith("(el modelo devolvio un error") and g.cargas == 3
    monkeypatch.setitem(orq["modo_estado"], "modo", "juego")
    with pytest.raises(RuntimeError):
        _bucle_con_caidas(orq, monkeypatch, tmp_path, [], RuntimeError("Modo juego activo"))


def test_cola_no_espera_tres_horas_un_trabajo_detenido(orq, monkeypatch):
    import types

    class Cli:
        def __init__(self, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **k):
            return types.SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"trabajo": {"id": "t"}})

        async def get(self, *a, **k):
            return types.SimpleNamespace(json=lambda: {"estado": "detenido", "mensaje": "Lo detuviste"})
    monkeypatch.setattr(orq["httpx"], "AsyncClient", Cli)

    async def rapido(_):
        return None
    monkeypatch.setattr(orq["asyncio"], "sleep", rapido)
    it = {"tipo": "video", "estado": "trabajando"}
    asyncio.run(asyncio.wait_for(orq["cola"]._estudio(it, {}), 5))
    assert it["estado"] == "error" and it["mensaje"] == "Lo detuviste"


def test_busqueda_no_le_da_lo_delicado_a_un_modelo_sin_filtros(orq, monkeypatch):
    import types
    filas = [{"trozo": "mi deuda con el banco"}, {"trozo": "instalamos el SSD"}]
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(modelo={"id": "x-abliterated"}))
    assert orq["sin_delicados"](filas) == ([filas[1]], 1)
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(modelo={"id": "tiel"}))
    assert orq["sin_delicados"](filas) == (filas, 0)


def test_pistas_de_juegos_y_noche(orq):
    skills = orq["skills_para"]
    assert "linux-sistema" in skills("el juego no abre con proton", [])
    assert "linux-sistema" in skills("mi juego crashea", [])
    assert "linux-sistema" not in skills("recomiendame un juego de estrategia", [])
    grupos = orq["grupos_por_texto"]
    assert "archivos" in grupos("dejalo trabajando para la noche")
    assert "archivos" not in grupos("esta noche voy al cine")


def test_busca_sin_tildes_prefijo_y_se_mantiene(cliente, orq):
    chat, guardar, buscar = orq["chat_crear"], orq["mensaje_guardar"], orq["buscar_en_chats"]
    a, b = chat({"titulo": "Disco"})["id"], chat({"titulo": "Otro"})["id"]
    guardar(a, "user", "Decidimos instalar el SSD en ext4")
    guardar(b, "user", "La canción está lista")
    guardar(b, "tool", "instalar secreto de herramienta")
    assert [x["chat"] for x in buscar("instal ssd")] == [a]
    assert [x["chat"] for x in buscar("cancion")] == [b]
    assert buscar("instalar", sin_chat=a) == []                # ni este chat ni resultados de herramientas
    assert buscar("ssd inexistente")[0]["chat"] == a           # si no estan todas, alguna
    guardar(a, "assistant", "anoto zapallo")                  # los mensajes nuevos entran solos
    assert buscar("zapallo")
    assert buscar('"; DROP') == []                            # lo raro no rompe la consulta


def _serie(orq, monkeypatch, tmp_path):
    import types
    monkeypatch.setitem(orq, "carpeta_ia", lambda *a, **k: tmp_path)
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(evento=lambda t: None))

    async def avisar(*a, **k):
        return True
    monkeypatch.setattr(orq["avisos"], "avisar", avisar)
    return orq["crear_serie"]("T", ["he walks slowly away", "she opens the door"], "anime", "red hair boy")


def test_serie_borradores_y_terminar(orq, monkeypatch, tmp_path):
    s = _serie(orq, monkeypatch, tmp_path)
    pedidos = []

    async def falso(c):
        pedidos.append(c)
        n = len(pedidos)
        return {"estado": "listo", "archivos": [{"url": f"/h3/view?filename=v{n}.mp4&subfolder=s", "remaster": f"r{n}"}]}
    monkeypatch.setitem(orq, "_pedir_video", falso)
    monkeypatch.setitem(orq, "unir_tomas", lambda r, d: None)
    asyncio.run(orq["trabajar_serie"](s["id"]))
    s = orq["leer_series"]()[s["id"]]
    assert s["estado"] == "eligiendo" and pedidos[0]["borrador"] is True
    assert pedidos[0]["prompt"].startswith("anime. red hair boy. he walks") and "red hair boy" in pedidos[1]["prompt"]
    s["estado"] = "remasterizando"
    orq["guardar_serie"](s)
    asyncio.run(orq["trabajar_serie"](s["id"]))
    s = orq["leer_series"]()[s["id"]]
    assert s["estado"] == "lista" and s["final"].endswith(".mp4") and pedidos[2]["remasterizar"] == "r1"


def test_serie_que_falla_queda_para_seguir(orq, monkeypatch, tmp_path):
    s = _serie(orq, monkeypatch, tmp_path)
    s["estado"] = "remasterizando"
    for t in s["tomas"]:
        t["estado"] = "borrador"
    orq["guardar_serie"](s)

    async def falso(c):
        return {"estado": "error", "mensaje": "se cayo"}
    monkeypatch.setitem(orq, "_pedir_video", falso)
    asyncio.run(orq["trabajar_serie"](s["id"]))
    s = orq["leer_series"]()[s["id"]]
    assert s["interrumpida"] and "se cayo" in s["mensaje"] and s["tomas"][0]["estado"] == "borrador"


def test_serie_tras_reiniciar_ofrece_seguir(orq, monkeypatch, tmp_path):
    s = _serie(orq, monkeypatch, tmp_path)
    s["tomas"][0]["estado"] = "trabajando"
    orq["guardar_serie"](s)
    assert orq["_serie_para_app"](s)["interrumpida"] is True
    s["estado"] = "eligiendo"
    assert orq["_serie_para_app"](s)["interrumpida"] is False


def test_serie_valida_tomas(orq, monkeypatch, tmp_path):
    monkeypatch.setitem(orq, "carpeta_ia", lambda *a, **k: tmp_path)
    with pytest.raises(ValueError):
        orq["crear_serie"]("T", ["prompt"])
    with pytest.raises(ValueError):
        orq["crear_serie"]("T", [])


def test_rutas_de_la_app(cliente, orq, tmp_path):
    assert cliente.get("/api/encargos").json() == {"encargos": []} or "encargos" in cliente.get("/api/encargos").json()
    assert cliente.get("/api/encargos/noexiste/informe").status_code == 404
    d = tmp_path / "encargos"
    d.mkdir()
    (d / "abc.md").write_text("# informe", encoding="utf-8")
    r = cliente.get("/api/encargos/abc/informe")
    assert r.status_code == 200 and "informe" in r.text
    assert cliente.get("/api/series").json() == {"series": []}
    assert cliente.post("/api/series", json={"tomas": "prompt"}).status_code == 400
    assert cliente.post("/api/encargos", json={"objetivo": ""}).status_code == 400


def _respaldo_falso(tmp_path, danado=False):
    import json
    import sqlite3
    d = tmp_path / "2026-11-02_0430"
    (d / "orquestador" / "registros").mkdir(parents=True)
    con = sqlite3.connect(d / "chats.sqlite3")
    con.executescript("""CREATE TABLE chats (id TEXT PRIMARY KEY, titulo TEXT, modelo TEXT, herramientas TEXT, carpeta TEXT, sistema TEXT,
        pensar INTEGER, archivado INTEGER, creado REAL, actualizado REAL, auto INTEGER);
        CREATE TABLE mensajes (id INTEGER PRIMARY KEY AUTOINCREMENT, chat TEXT, rol TEXT, contenido TEXT, extra TEXT, creado REAL);
        CREATE TABLE memoria (id INTEGER PRIMARY KEY AUTOINCREMENT, texto TEXT, origen TEXT, creado REAL);
        INSERT INTO chats (id, titulo, actualizado) VALUES ('a', 'Mi chat', 1);
        INSERT INTO mensajes (chat, rol, contenido, extra, creado) VALUES ('a', 'user', 'quiero instalar un disco nuevo', '{}', 1);""")
    con.commit()
    con.close()
    (d / "orquestador" / "orquestador.json").write_text(json.dumps({"roles": {}}), encoding="utf-8")
    if danado:
        (d / "chats.sqlite3").write_bytes(b"esto no es una base" * 100)
    return d


def _restaurar(d, *args, **env):
    import os
    import subprocess
    from pathlib import Path
    guion = Path(__file__).resolve().parent.parent / "linux" / "restaurar-respaldo.sh"
    return subprocess.run(["bash", str(guion), str(d), *args], capture_output=True, text=True, timeout=120, env={**os.environ, **env})


def test_respaldo_se_prueba_sin_tocar_nada(tmp_path):
    r = _restaurar(_respaldo_falso(tmp_path), "--probar")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "1 chats, 1 mensajes" in r.stdout and "Mi chat" in r.stdout and "busqueda en chats: funciona" in r.stdout


def test_respaldo_danado_se_detecta(tmp_path):
    assert _restaurar(_respaldo_falso(tmp_path, danado=True), "--probar").returncode != 0


def test_restaurar_guarda_lo_que_habia_y_aparta_el_wal(tmp_path):
    raiz = tmp_path / "raiz"
    datos = raiz / "orquestador" / "datos"
    datos.mkdir(parents=True)
    (datos / "chats.sqlite3").write_text("vieja")
    (datos / "chats.sqlite3-wal").write_text("wal viejo")
    r = _restaurar(_respaldo_falso(tmp_path), "--aplicar", KLEM_RESTAURAR_EN=str(raiz))
    assert r.returncode == 0, r.stdout + r.stderr
    assert not (datos / "chats.sqlite3-wal").exists()
    guardado = next((raiz / "para-borrar").glob("restaurado-*"))
    assert (guardado / "orquestador" / "datos" / "chats.sqlite3").read_text() == "vieja"
    assert (guardado / "orquestador" / "datos" / "chats.sqlite3-wal").read_text() == "wal viejo"


def test_avisa_si_el_respaldo_es_viejo(orq, tmp_path):
    import os
    aviso = orq["aviso_respaldo"]
    c = tmp_path / "respaldos"
    c.mkdir()
    assert "No hay respaldos" in aviso(c)[0]
    f = c / "2026-11-02_0430" / "chats.sqlite3"
    f.parent.mkdir()
    f.write_text("x")
    assert aviso(c) == []
    os.utime(f, (1, 1))
    assert "dias" in aviso(c)[0]


def _medios_falso(monkeypatch, tmp_path, separador=True, habla_con_musica=False, habla_sin_musica=True):
    import medios
    llamadas = {"separar": 0, "fuente": None}
    mezcla = tmp_path / "cancion.webm"
    mezcla.write_bytes(b"x")
    (tmp_path / "sep").mkdir()
    voz = tmp_path / "sep" / "voz.wav"
    voz.write_bytes(b"v")

    async def separar(f, aviso):
        llamadas["separar"] += 1
        return voz, tmp_path / "sep" / "fondo.wav"

    def hay_habla(f):
        return habla_sin_musica if f == voz else habla_con_musica

    async def transcribir(f, a, b, aviso, idioma=""):
        return "[00:01] hola que tal" if hay_habla(f) else ""

    async def segmentos(f, a, b, aviso, idioma=""):
        return [(1.0, 9.0, "hola que tal")] if f == voz or (hay_habla(f) and f.name != "x.wav") else []

    def ffmpeg(*args):
        llamadas["fuente"] = args[args.index("-i") + 1]
        Path(args[-1]).write_bytes(b"w")
    from pathlib import Path
    monkeypatch.setattr(medios, "D", {"voces_predefinidas": [], "voz_dir": lambda: tmp_path / "vozdir", "evento": lambda t: None})
    monkeypatch.setattr(medios, "resolver", lambda a: mezcla)
    monkeypatch.setattr(medios, "info", lambda f: {"audio": True, "video": False, "duracion": 200.0})
    monkeypatch.setattr(medios, "carpeta", lambda: tmp_path)
    monkeypatch.setattr(medios, "separador_instalado", lambda: separador)
    monkeypatch.setattr(medios, "_separar", separar)
    monkeypatch.setattr(medios, "transcribir_archivo", transcribir)
    monkeypatch.setattr(medios, "segmentos_habla", segmentos)
    monkeypatch.setattr(medios, "ffmpeg", ffmpeg)
    monkeypatch.setattr(medios, "entregar", lambda f, tipo="": {"nombre": f.name})
    return medios, llamadas, voz


def test_transcribir_separa_la_musica_si_no_oye_habla(monkeypatch, tmp_path):
    medios, llamadas, voz = _medios_falso(monkeypatch, tmp_path)
    r = asyncio.run(medios.a_transcribir({"archivo": "c"}, lambda t: None))
    assert "hola" in r["texto"] and llamadas["separar"] == 1 and not voz.parent.exists()


def test_transcribir_no_separa_si_ya_oye_habla(monkeypatch, tmp_path):
    medios, llamadas, _ = _medios_falso(monkeypatch, tmp_path, habla_con_musica=True)
    asyncio.run(medios.a_transcribir({"archivo": "c"}, lambda t: None))
    assert llamadas["separar"] == 0


def test_transcribir_sin_habla_ni_separando_da_error_claro(monkeypatch, tmp_path):
    medios, _, _ = _medios_falso(monkeypatch, tmp_path, habla_sin_musica=False)
    with pytest.raises(RuntimeError, match="ni separando"):
        asyncio.run(medios.a_transcribir({"archivo": "c"}, lambda t: None))


def test_clonar_usa_la_voz_separada_y_lo_avisa(monkeypatch, tmp_path):
    medios, llamadas, voz = _medios_falso(monkeypatch, tmp_path)
    r = asyncio.run(medios.a_clonar_voz({"archivo": "c", "nombre": "prueba"}, lambda t: None))
    assert llamadas["separar"] == 1 and llamadas["fuente"] == voz
    assert "musica separada" in r["texto"] and not voz.parent.exists()
    assert (tmp_path / "vozdir" / "voces" / "prueba.wav").is_file()


def test_clonar_sin_separador_mantiene_el_error(monkeypatch, tmp_path):
    medios, llamadas, _ = _medios_falso(monkeypatch, tmp_path, separador=False)
    with pytest.raises(RuntimeError, match="3 s de habla clara$"):
        asyncio.run(medios.a_clonar_voz({"archivo": "c", "nombre": "prueba"}, lambda t: None))
    assert llamadas["separar"] == 0


def test_pista_de_letras(orq):
    skills = orq["skills_para"]
    for texto in ("que haga un rap rapido de freezer de dragon ball", "hazme una cancion de mi perro", "dilo en chileno"):
        assert "letras-y-rap" in skills(texto, []), texto
    for texto in ("responde rapido", "que cancion es esta", "hay trampas en el juego"):
        assert "letras-y-rap" not in skills(texto, []), texto


def test_auto_manda_las_letras_a_tiel(orq, monkeypatch):
    import types
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(modelo=None))
    pide = lambda texto, **k: orq["elegir_rol"]({"messages": [{"role": "user", "content": texto}], **k})[0]
    assert pide("que haga un rap rapido de freezer de dragon ball") == "constructor"
    assert pide("hazme un rap", tools=orq["esquemas_chat"]({"herramientas": ["web"]})) == "constructor"
    assert pide("hola, como estas?") == "chat"


def _sin_escritorio_en_el_servicio(orq, monkeypatch, sesion):
    """El servicio no trae DISPLAY; lo que hay lo dice entorno_grafico (systemctl --user show-environment)."""
    abiertos = []
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setitem(orq, "entorno_grafico", lambda: dict(sesion))
    monkeypatch.setitem(orq, "popen_libre", lambda args, **k: abiertos.append((args, k)))
    monkeypatch.setattr(orq["shutil"], "which", lambda t: "/usr/bin/" + t if t in ("cosmic-term",) else None)
    return abiertos


def test_comparador_abre_ventana_aunque_el_servicio_no_vea_el_escritorio(orq, monkeypatch):
    sesion = {"WAYLAND_DISPLAY": "wayland-1"}
    abiertos = _sin_escritorio_en_el_servicio(orq, monkeypatch, sesion)
    assert orq["abrir_consola"]("motor/comparar.py") is True
    args, k = abiertos[0]
    assert args[0] == "cosmic-term" and k["env"] == sesion and "--auto" not in args


def test_terminal_de_sudo_abre_aunque_el_servicio_no_vea_el_escritorio(orq, monkeypatch, tmp_path):
    sesion = {"WAYLAND_DISPLAY": "wayland-1"}
    abiertos = _sin_escritorio_en_el_servicio(orq, monkeypatch, sesion)
    assert orq["abrir_terminal_usuario"]("sudo true", tmp_path, "prueba") is not None
    assert abiertos[0][1]["env"] == sesion


def test_comparador_sin_escritorio_avisa_y_no_descarga_el_modelo(orq, cliente, monkeypatch):
    _sin_escritorio_en_el_servicio(orq, monkeypatch, {})
    r = cliente.post("/api/comparar", json={})
    assert r.status_code == 409 and "sesion grafica" in r.json()["error"]


@pytest.mark.parametrize("texto,web", [
    ("a cuanto esta el dolar hoy", True), ("cuanto cuesta una rtx 5060", True), ("quien gano el mundial", True),
    ("quien es el presidente de chile", True), ("cuando sale gta 6", True), ("cuanto vale la uf", True),
    ("que paso ayer en chile", True), ("hola como estas", False), ("cuanto es 15% de 240", False),
    ("capital de francia", False), ("hoy estoy cansado", False), ("quien eres", False),
])
def test_lo_que_cambia_activa_la_busqueda(orq, texto, web):
    assert ("web" in orq["grupos_por_texto"](texto)) is web
    if web:
        cuerpo = {"messages": [{"role": "user", "content": texto}], "tools": orq["esquemas_chat"]({"herramientas": ["web"]})}
        assert orq["elegir_rol"](cuerpo)[0] == "investigador"


def _usuario(texto, **extra):
    return {"rol": "user", "contenido": texto, "extra": extra}


@pytest.mark.parametrize("texto,web", [
    ("describeme a luffy", True), ("quien es luffy", True), ("cuentame la historia de luffy", True),
    ("que poderes tiene luffy", True), ("que sabes de one piece", True),
    ("hola", False), ("quien eres", False), ("quien es mejor, goku o luffy", False), ("cuentame de ti", False),
    ("cuentame una historia de terror", False), ("describeme a rem, sensual y con caderas anchas", False),
])
def test_preguntas_de_datos_buscan(orq, texto, web):
    assert ("web" in orq["grupos_efectivos"]({"herramientas": ["auto"]}, [_usuario(texto)])) is web


def test_chats_de_imagen_o_adultos_siguen_igual(orq):
    g = orq["grupos_efectivos"]
    auto = {"herramientas": ["auto"]}
    assert "web" not in g(auto, [_usuario("voluptuosa y sensual"), _usuario("quien es rem")])
    assert "web" not in g(auto, [_usuario("hazme una imagen de rem"), _usuario("describeme a rem")])
    assert "web" not in g(auto, [_usuario("quien es esta persona", adjuntos=[{"tipo": "imagen"}])])
    assert "web" not in g({"herramientas": ["archivos"]}, [_usuario("quien es luffy")])    # lo marcado a mano se respeta


def test_pide_buscar_solo_en_preguntas_de_datos(orq):
    pista = orq["pista_skills"]

    def final(texto, *antes):
        msgs = [{"role": "user", "content": texto}]
        pista(msgs, [_usuario(x) for x in antes] + [_usuario(texto)])
        return msgs[0]["content"]
    assert "buscalo con investigar" in final("describeme a luffy")
    assert "buscalo con investigar" in final("a cuanto esta el dolar hoy")
    assert "buscalo con investigar" not in final("hola, como estas")
    assert "buscalo con investigar" not in final("capital de francia")
    assert "buscalo con investigar" not in final("quien es rem", "voluptuosa y sensual")


def _herramienta(nombre, contenido="ok"):
    return {"rol": "tool", "contenido": contenido, "extra": {"nombre": nombre}}


@pytest.mark.parametrize("texto,filas,reclama", [
    ("Segun https://ejemplo.cl/nota/1 sube.", [_usuario("x")], True),
    ("Segun https://ejemplo.cl/nota/1 sube.", [_usuario("x"), _herramienta("investigar", "URL: https://www.ejemplo.cl/nota/1\ntexto")], False),
    ("Mira https://ejemplo.cl/nota/1.", [_usuario("revisa https://ejemplo.cl/nota/1")], False),
    ("Entra a https://godotengine.org", [_usuario("x")], False),                   # sin ruta: no es un enlace inventado a una pagina
    ("Abre http://localhost:8080/app", [_usuario("x")], False),
    ("```\nurl = 'https://ejemplo.cl/api/v1'\n```", [_usuario("x")], False),      # en codigo no es una cita
    ("Lo leí en voz alta para que fluya.", [_usuario("x")], True),
    ("Lo leí en voz alta.", [_usuario("x"), _herramienta("leer_en_voz_alta")], False),
    ("Generé la imagen.", [_usuario("x")], True),
    ("Generé la imagen.", [_usuario("x"), _herramienta("generar_imagen")], False),
    ("No generé la imagen porque falló.", [_usuario("x")], False),
    ("¿Quieres que genere una imagen?", [_usuario("x")], False),
    ("Ejecuté los tests y pasaron.", [_usuario("x")], True),
    ("Ejecuté los tests.", [_usuario("a"), _herramienta("ejecutar_comando"), _usuario("y?")], False),   # fue en el mensaje anterior
    ("Ejecuté los tests.", [_usuario("a"), _herramienta("ejecutar_comando"), _usuario("b"), _usuario("c")], True),   # hace rato
    ("La capital de Francia es París.", [_usuario("x")], False),
])
def test_revisa_enlaces_y_acciones_contra_el_historial(orq, texto, filas, reclama):
    assert bool(orq["revisar_respaldo"](texto, filas)) is reclama


def test_chat_pide_corregir_una_sola_vez_y_avisa(orq, cliente, monkeypatch):
    import types
    respuestas = ["Lo leí en voz alta.", "Sigo diciendo que lo leí en voz alta."]
    pedidos, eventos = [], []

    async def turno(g, chat, mensajes, herr):
        pedidos.append(mensajes[-1]["content"])
        return respuestas.pop(0), "", [], {}

    async def titular(*a):
        return ""
    monkeypatch.setitem(orq, "_un_turno", turno)
    monkeypatch.setitem(orq, "_titular", titular)
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(modelo={"nombre": "M", "id": "m"}, estado="listo"))
    c = orq["chat_crear"]({"titulo": "T"})
    orq["mensaje_guardar"](c["id"], "user", "hola")

    async def correr():
        g = orq["Generacion"](c["id"])
        await orq["responder"](g, c["id"])
        eventos.extend(g.eventos)
    asyncio.run(correr())
    assert len(pedidos) == 2 and "Mensaje del sistema" in pedidos[1]
    assert any(e.get("texto", "").startswith("Revisando") for e in eventos)
    assert any(e.get("texto", "").startswith("Ojo") for e in eventos)
    assert any(e.get("t") == "fin" for e in eventos)


def _rvc_falso(monkeypatch, tmp_path, voces=("primo",)):
    import medios
    from pathlib import Path
    cancion = tmp_path / "cancion.mp3"
    cancion.write_bytes(b"x")
    sep = tmp_path / "sep"
    sep.mkdir()
    (sep / "voz.wav").write_bytes(b"v")
    (sep / "fondo.wav").write_bytes(b"f")
    for v in voces:
        c = tmp_path / "rvc" / "Applio" / "logs" / v
        c.mkdir(parents=True)
        (c / f"{v}_200e_3400s.pth").write_bytes(b"m")
        (c / f"{v}.index").write_bytes(b"i")
        (c / "G_2333333.pth").write_bytes(b"no")
    llamadas = []

    async def separar(f, aviso):
        return sep / "voz.wav", sep / "fondo.wav"

    async def rvc(texto, aviso, *args):
        llamadas.append(args)
        if args[0] == "infer":
            (sep / "convertida.wav").write_bytes(b"c")
        if args[0] == "train":
            c = tmp_path / "rvc" / "Applio" / "logs" / args[2]
            c.mkdir(parents=True, exist_ok=True)
            (c / f"{args[2]}_200e_3400s.pth").write_bytes(b"m")
            (c / f"{args[2]}.index").write_bytes(b"i")

    class Libre:
        def __init__(self, motivo):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False
    ffmpegs = []

    def ffmpeg(*args):
        ffmpegs.append(args)
        Path(args[-1]).write_bytes(b"s")
    monkeypatch.setattr(medios, "D", {"carpeta_ia": lambda clave, sub: tmp_path / sub, "tarjeta_libre": Libre})
    monkeypatch.setattr(medios, "resolver", lambda a: cancion)
    monkeypatch.setattr(medios, "info", lambda f: {"audio": True, "video": False, "duracion": 200.0})
    monkeypatch.setattr(medios, "carpeta", lambda: tmp_path)
    monkeypatch.setattr(medios, "_separar", separar)
    monkeypatch.setattr(medios, "_rvc", rvc)
    monkeypatch.setattr(medios, "ffmpeg", ffmpeg)
    monkeypatch.setattr(medios, "entregar", lambda f, tipo="": {"nombre": f.name})
    return medios, llamadas, ffmpegs, sep


def test_cambiar_voz_separa_convierte_y_une(monkeypatch, tmp_path):
    medios, llamadas, ffmpegs, sep = _rvc_falso(monkeypatch, tmp_path)
    assert list(medios.voces_rvc()) == ["primo"] and medios.voces_rvc()["primo"][0].name == "primo_200e_3400s.pth"
    r = asyncio.run(medios.a_cambiar_voz({"archivo": "c", "voz": "Primo", "tono": "-12"}, lambda t: None))
    a = llamadas[0]
    assert a[0] == "infer" and a[a.index("--pitch") + 1] == -12 and a[a.index("--input-path") + 1] == sep / "voz.wav"
    assert sep / "fondo.wav" in ffmpegs[0] and len(r["archivos"]) == 2 and not sep.exists()


def test_cambiar_voz_sin_nombre_y_voz_desconocida(monkeypatch, tmp_path):
    medios, llamadas, _, _ = _rvc_falso(monkeypatch, tmp_path, ("primo", "otro"))
    with pytest.raises(RuntimeError, match="Entrenadas: otro, primo"):
        asyncio.run(medios.a_cambiar_voz({"archivo": "c"}, lambda t: None))
    assert not llamadas


def test_entrenar_voz_pide_audio_y_no_pisa_otra(monkeypatch, tmp_path):
    medios, llamadas, _, _ = _rvc_falso(monkeypatch, tmp_path)
    with pytest.raises(RuntimeError, match="ya existe"):
        asyncio.run(medios.a_entrenar_voz({"archivo": "c", "nombre": "primo"}, lambda t: None))
    r = asyncio.run(medios.a_entrenar_voz({"archivo": "c", "nombre": "Mi Hermano"}, lambda t: None))
    assert [x[0] for x in llamadas] == ["preprocess", "extract", "train"] and "mi_hermano" in r["texto"]
    asyncio.run(medios.a_entrenar_voz({"archivo": "c", "nombre": "primo", "reemplazar": True, "epocas": 50}, lambda t: None))
    assert next((tmp_path / "rvc" / "_papelera").glob("primo_*"))                     # el modelo anterior no se borra
    monkeypatch.setattr(medios, "info", lambda f: {"audio": True, "video": False, "duracion": 30.0})
    with pytest.raises(RuntimeError, match="no alcanza"):
        asyncio.run(medios.a_entrenar_voz({"archivo": "c", "nombre": "x"}, lambda t: None))


def test_el_chat_conoce_cambiar_voz(orq):
    desc = next(e for e in orq["ESQ_MEDIOS"] if e["function"]["name"] == "medios")["function"]
    assert "cambiar_voz" in desc["description"] and "cambiar_voz" in desc["parameters"]["properties"]["accion"]["enum"]
    assert "medios" in orq["grupos_por_texto"]("ponle la voz de mi primo a esa cancion")
    assert "medios" in orq["grupos_por_texto"]("que la cante mi primo")


def test_el_modelo_sabe_que_voces_estan_entrenadas(orq, monkeypatch):
    pista = orq["pista_skills"]
    monkeypatch.setitem(orq, "voces_entrenadas", lambda: ["primo"])

    def final(texto):
        m = [{"role": "user", "content": texto}]
        pista(m, [_usuario(texto)])
        return m[0]["content"]
    assert "cambiar_voz" in final("ponle la voz de mi primo a esta cancion") and "primo" in final("que la cante mi primo")
    assert "cambiar_voz" not in final("hola como estas")
    monkeypatch.setitem(orq, "voces_entrenadas", lambda: [])
    assert "cambiar_voz" not in final("ponle la voz de mi primo")


def test_entrenar_voz_con_varios_videos_entrena_una_vez(monkeypatch, tmp_path):
    medios, llamadas, _, _ = _rvc_falso(monkeypatch, tmp_path)
    monkeypatch.setattr(medios, "info", lambda f: {"audio": True, "video": True, "duracion": 40.0})
    r = asyncio.run(medios.a_entrenar_voz({"archivos": ["a", "b"], "nombre": "juan"}, lambda t: None))
    assert [x[0] for x in llamadas].count("train") == 1 and "2 archivo(s)" in r["texto"]
    assert len(list((tmp_path / "rvc" / "datos" / "juan").glob("*.wav"))) == 2
    with pytest.raises(RuntimeError, match="no alcanza"):                # la duracion se suma: 40 s solos no bastan
        asyncio.run(medios.a_entrenar_voz({"archivos": ["a"], "nombre": "pedro"}, lambda t: None))
