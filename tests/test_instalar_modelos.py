"""Instalar modelos GGUF desde el chat (parte 29). Sin red: Hugging Face es un transporte falso."""
import asyncio
import hashlib
import json
import shutil
import types

import httpx
import pytest

GGUF = b"GGUF" + b"x" * 2000
SHA = hashlib.sha256(GGUF).hexdigest()
_CLIENTE_REAL = httpx.AsyncClient


def _arbol(sha=SHA):
    lfs = lambda n: {"oid": sha, "size": n}
    return [
        {"type": "file", "path": "README.md", "size": 10},
        {"type": "file", "path": "m-abliterated-Q4.gguf", "size": len(GGUF), "lfs": lfs(len(GGUF))},
        {"type": "file", "path": "mmproj-F16.gguf", "size": len(GGUF), "lfs": lfs(len(GGUF))},
    ]


def _preparar(orq, tmp_path, monkeypatch, cuerpo=GGUF, arbol=None, config=None):
    """Hugging Face falso, carpetas en tmp y sin esperar reintentos."""
    pedidos = []

    def responder(req):
        pedidos.append(req)
        if "/tree/main" in req.url.path:
            return httpx.Response(200, json=arbol if arbol is not None else _arbol())
        rango = req.headers.get("range")
        if rango:
            desde = int(rango.split("=")[1].split("-")[0])
            return httpx.Response(206, content=cuerpo[desde:])
        return httpx.Response(200, content=cuerpo)

    monkeypatch.setitem(orq, "_cliente_hf", lambda timeout=30: httpx.AsyncClient(transport=httpx.MockTransport(responder)))
    monkeypatch.setitem(orq, "carpeta_ia", lambda clave, sub, cfg=None: tmp_path / sub)
    monkeypatch.setitem(orq, "KLEM", tmp_path)
    monkeypatch.setitem(orq, "MODFILE", tmp_path / "modelos.json")
    monkeypatch.setitem(orq, "leer_config", lambda: config or {})
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(evento=lambda *_: None))

    async def aviso(*a, **k):
        return True
    monkeypatch.setitem(orq, "avisos", types.SimpleNamespace(avisar=aviso))
    monkeypatch.setitem(orq, "preguntar_afinar", lambda *a: aviso())
    monkeypatch.setitem(orq, "tras_instalar", lambda *a: aviso())
    monkeypatch.setitem(orq, "CURADOR_ESTADO", tmp_path / "curador.json")
    (tmp_path / "modelos.json").write_text('{"modelos": []}')
    (tmp_path / "modelos-descarga.json").write_text('{"modelos": []}')
    orq["_descargas_modelos"].clear()
    orq["_deteccion"]["t"] = 0.0
    return pedidos


@pytest.fixture(autouse=True)
def _disco_con_espacio(monkeypatch):
    """02-11: el disco real decidia el resultado: GitHub tiene 15 GB libres y se exigen 20 de reserva."""
    monkeypatch.setattr(shutil, "disk_usage", lambda _r: types.SimpleNamespace(total=2 * 10**12, used=10**12, free=10**12))


def _instalar(orq, repo="org/M-abliterated-GGUF", archivo=""):
    async def correr():
        orq["_turno_descarga"]._loop = None      # el candado se creo fuera de este loop de prueba
        txt = await orq["_instalar"](repo, archivo)
        tareas = list(orq["_tareas_modelos"].values())
        await asyncio.gather(*[t for t in tareas if t.get_loop() is asyncio.get_running_loop()])
        return txt
    return asyncio.run(correr())


def test_agrupa_partes_y_elige_lo_que_cabe(orq):
    gb = 10 ** 9
    arbol = [{"type": "file", "path": p, "size": s} for p, s in [
        ("a-Q2.gguf", 3 * gb), ("a-Q4.gguf", 6 * gb), ("a-Q8.gguf", 9 * gb), ("mmproj-a.gguf", gb),
        ("mtp-a.gguf", gb), ("big/a-00001-of-00002.gguf", 10 * gb), ("big/a-00002-of-00002.gguf", 10 * gb), ("n.txt", 1)]]
    modelos, visiones = orq["agrupar_gguf"](arbol)
    assert [g["nombre"] for g in modelos] == ["a-Q2.gguf", "a-Q4.gguf", "a-Q8.gguf", "a.gguf"]
    assert modelos[-1]["bytes"] == 20 * gb and len(modelos[-1]["archivos"]) == 2
    assert len(visiones) == 1
    assert orq["elegir_gguf"](modelos)["nombre"] == "a-Q4.gguf"          # el mejor que cabe en la tarjeta
    assert orq["elegir_gguf"](modelos[2:])["nombre"] == "a-Q8.gguf"      # si ninguno cabe, el mas chico


def test_instala_registra_y_no_cambia_roles(orq, tmp_path, monkeypatch):
    _preparar(orq, tmp_path, monkeypatch)
    assert "Bajando" in _instalar(orq)
    est = next(iter(orq["_descargas_modelos"].values()))
    assert est["estado"] == "listo", est.get("error")
    carpeta = tmp_path / "modelos-llm" / "hf" / "org__M-abliterated-GGUF"
    assert (carpeta / "m-abliterated-Q4.gguf").read_bytes() == GGUF and not list(carpeta.glob("*.parcial"))
    m = json.loads((tmp_path / "modelos.json").read_text())["modelos"][0]
    assert m["id"] == est["id"] and m["mmproj"].endswith("mmproj-F16.gguf")
    assert orq["es_sin_filtros"](m)                  # la parte 27 lo reconoce: temas delicados no pasan por el
    manifiesto = json.loads((tmp_path / "modelos-descarga.json").read_text())["modelos"]
    assert {x["ruta"] for x in manifiesto} == {"m-abliterated-Q4.gguf", "mmproj-F16.gguf"}


def test_repo_sin_filtros_se_reconoce_por_la_carpeta(orq, tmp_path, monkeypatch):
    arbol = [{"type": "file", "path": "m-Q4.gguf", "size": len(GGUF), "lfs": {"oid": SHA, "size": len(GGUF)}}]
    _preparar(orq, tmp_path, monkeypatch, arbol=arbol)
    _instalar(orq)
    m = json.loads((tmp_path / "modelos.json").read_text())["modelos"][0]
    assert orq["es_sin_filtros"](m)


def test_sha_malo_no_deja_archivo(orq, tmp_path, monkeypatch):
    _preparar(orq, tmp_path, monkeypatch, arbol=_arbol(sha="0" * 64))
    _instalar(orq)
    est = next(iter(orq["_descargas_modelos"].values()))
    assert est["estado"] == "error" and "SHA256" in est["error"]
    assert not list((tmp_path / "modelos-llm").rglob("*.gguf"))
    assert json.loads((tmp_path / "modelos.json").read_text())["modelos"] == []


def test_no_gguf_se_rechaza(orq, tmp_path, monkeypatch):
    malo = b"#!/bin/sh echo hola" + b"x" * 100
    arbol = [{"type": "file", "path": "m.gguf", "size": len(malo), "lfs": {"oid": hashlib.sha256(malo).hexdigest(), "size": len(malo)}}]
    _preparar(orq, tmp_path, monkeypatch, cuerpo=malo, arbol=arbol)
    _instalar(orq)
    est = next(iter(orq["_descargas_modelos"].values()))
    assert est["estado"] == "error" and "no es un GGUF" in est["error"]
    assert not list((tmp_path / "modelos-llm").rglob("*.gguf"))


def test_reanuda_lo_parcial(orq, tmp_path, monkeypatch):
    pedidos = _preparar(orq, tmp_path, monkeypatch)
    carpeta = tmp_path / "modelos-llm" / "hf" / "org__M-abliterated-GGUF"
    carpeta.mkdir(parents=True)
    (carpeta / "m-abliterated-Q4.gguf.parcial").write_bytes(GGUF[:500])
    _instalar(orq)
    assert (carpeta / "m-abliterated-Q4.gguf").read_bytes() == GGUF
    assert any(r.headers.get("range") == "bytes=500-" for r in pedidos)


def test_topes_de_disco_y_tamano(orq, tmp_path, monkeypatch):
    _preparar(orq, tmp_path, monkeypatch, config={"modelosReservaGB": 10 ** 7})
    assert "no alcanza el disco" in _instalar(orq)
    assert not orq["_descargas_modelos"]
    gb40 = [{"type": "file", "path": "m.gguf", "size": 40 * 10 ** 9}]
    _preparar(orq, tmp_path, monkeypatch, arbol=gb40)
    assert "el tope" in _instalar(orq)


def test_herramienta_valida_y_se_activa_por_texto(orq, monkeypatch):
    monkeypatch.setitem(orq, "leer_config", lambda: {})
    ctx = types.SimpleNamespace(aviso=lambda *_: None, chat={})
    h = orq["herramienta_instalar_modelo"]
    assert "Error" in asyncio.run(h(ctx, {"accion": "ver", "repo": "../../etc"}))[0]
    assert "Error" in asyncio.run(h(ctx, {"accion": "ver", "repo": "a/.."}))[0]
    monkeypatch.setitem(orq, "leer_config", lambda: {"instalarModelos": False})
    assert "apagado" in asyncio.run(h(ctx, {"accion": "buscar", "consulta": "x"}))[0]
    g = orq["grupos_por_texto"]
    assert "modelos" in g("instalame un modelo de qwen") and "modelos" in g("baja este gguf")
    assert "modelos" not in g("instala un modelo 3d de la silla") and "modelos" not in g("hola, como estas")
    assert "instalar_modelo" in {e["function"]["name"] for e in orq["esquemas_chat"]({"herramientas": ["modelos"]})}
    assert orq["_grupo_de"]("instalar_modelo") == "modelos"


def test_cabecera_rota_no_tumba_la_deteccion(orq, tmp_path):
    """01-11: con una cabecera falsa gguf_expertos intentaba reservar exabytes (MemoryError) y cortaba la deteccion."""
    f = tmp_path / "roto.gguf"
    f.write_bytes(GGUF)
    assert orq["gguf_expertos"](f) == 0


def _kv(clave, tipo, valor):
    import struct
    c = clave.encode()
    return struct.pack("<Q", len(c)) + c + struct.pack("<I", tipo) + valor


def _cabecera(arq=b"qwen3moe", expertos=8):
    import struct
    kvs = [_kv("general.architecture", 8, struct.pack("<Q", len(arq)) + arq),
           _kv("x.context_length", 4, struct.pack("<I", 262144)),
           _kv("x.expert_count", 4, struct.pack("<I", expertos)),
           _kv("tokenizer.ggml.model", 8, struct.pack("<Q", 3) + b"gpt")]
    return b"GGUF" + struct.pack("<I", 3) + struct.pack("<Q", 0) + struct.pack("<Q", len(kvs)) + b"".join(kvs)


def test_lee_cabecera_y_tolera_basura(orq):
    c = orq["leer_cabecera_gguf"](_cabecera())
    assert c["general.architecture"] == "qwen3moe" and orq["expertos_de"](c) == 8 and orq["contexto_de"](c) == 262144
    assert "tokenizer.ggml.model" not in c
    assert orq["leer_cabecera_gguf"](GGUF) == {} and orq["leer_cabecera_gguf"](b"nada") == {}
    assert orq["leer_cabecera_gguf"](_cabecera()[:30]) == {}            # cortada: sin caerse
    gb = 10 ** 9
    m = [{"nombre": "q4", "bytes": 20 * gb}, {"nombre": "q8", "bytes": 30 * gb}]
    assert orq["elegir_gguf"](m, True)["nombre"] == "q4"                # MoE: elige el que entra en la RAM


def test_binario_segun_arquitectura(orq, tmp_path, monkeypatch):
    for n, cont in (("p", b"\0viejo\0"), ("m", b"\0viejo\0\0nuevo\0")):
        (tmp_path / n).mkdir()
        (tmp_path / n / "libllama.so").write_bytes(cont)
    monkeypatch.setitem(orq, "LLAMA_EXE", str(tmp_path / "p" / "llama-server"))
    monkeypatch.setitem(orq, "LLAMA_MAINLINE", str(tmp_path / "m" / "llama-server"))
    assert orq["binario_para"]("viejo") == (True, "")
    assert orq["binario_para"]("nuevo") == (True, "mainline")
    assert orq["binario_para"]("rara") == (False, "")
    assert orq["binario_para"]("") == (True, "")


def test_arquitectura_desconocida_no_se_baja(orq, tmp_path, monkeypatch):
    pedidos = _preparar(orq, tmp_path, monkeypatch, cuerpo=_cabecera(b"rara"))
    monkeypatch.setitem(orq, "binario_para", lambda a: (False, ""))
    assert "no lo bajo" in _instalar(orq) and not orq["_descargas_modelos"]
    assert all("bytes=0-" in (r.headers.get("range") or "") or "tree" in r.url.path for r in pedidos)


def test_pregunta_antes_de_afinar(orq, monkeypatch):
    enc = []
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(evento=lambda *_: None))
    monkeypatch.setitem(orq, "encolar_afinado", lambda *a: enc.append(a))
    for resp, esperado in (("no", []), ("si", [("m", "M")])):
        ap = {"id": "a", "estado": resp}
        monkeypatch.setitem(orq, "avisos", types.SimpleNamespace(nueva_aprobacion=lambda *_: ap, APROBACIONES={"a": ap}))
        enc.clear()
        asyncio.run(orq["preguntar_afinar"]("m", "M"))
        assert enc == esperado
    assert {"afinar", "comparar"} <= set(orq["COLA_TIPOS"])


def test_resumen_de_comparacion(orq, tmp_path, monkeypatch):
    monkeypatch.setitem(orq, "KLEM", tmp_path)
    d = tmp_path / "pruebas" / "programador" / "resultados"
    d.mkdir(parents=True)
    fila = lambda t, b: {"tps": t, "texto": f"**Verificacion automatica:** {b}/4\n"}
    (d / "n.json").write_text(json.dumps({"respuestas": [fila(50, 3), fila(70, 4)]}))
    (d / "t.json").write_text(json.dumps({"respuestas": [fila(40, 2)]}))
    txt = orq["texto_comparacion"]("programador", "n", "t")
    assert "n: 60.0 t/s, 7/8" in txt and "t: 40.0 t/s, 2/4" in txt


def _limpieza(orq, tmp_path, monkeypatch, uso=None, roles=None):
    import os
    raiz = tmp_path / "modelos-llm"
    raiz.mkdir(exist_ok=True)
    f = raiz / "m.gguf"
    with open(f, "wb") as h:
        h.truncate(6 * 10 ** 9)                          # disperso: no ocupa disco
    os.utime(f, (1000, 1000))
    monkeypatch.setitem(orq, "carpeta_ia", lambda c, s, cfg=None: tmp_path / s)
    monkeypatch.setitem(orq, "KLEM", tmp_path)
    monkeypatch.setitem(orq, "CURADOR_ESTADO", tmp_path / "c.json")
    monkeypatch.setitem(orq, "leer_config", lambda: {"roles": roles or {}})
    monkeypatch.setitem(orq, "leer_modelos", lambda: [{"id": "m", "archivo": str(f)}])
    monkeypatch.setitem(orq, "_uso", lambda: uso or {})
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(evento=lambda *_: None, actual=None))
    (tmp_path / "modelos-descarga.json").write_text(json.dumps({"modelos": [{"destino": "modelos-llm/m.gguf"}]}))
    return f


def test_limpieza_solo_lo_que_se_puede_bajar(orq, tmp_path, monkeypatch):
    import time
    f = _limpieza(orq, tmp_path, monkeypatch)
    c = orq["candidato_limpieza"]()
    assert c and c["id"] == "m"
    orq["borrar_modelo"](c)
    assert not f.exists()
    _limpieza(orq, tmp_path, monkeypatch, roles={"chat": "m"})
    assert orq["candidato_limpieza"]() is None           # tiene un rol
    _limpieza(orq, tmp_path, monkeypatch, uso={"m": [time.time() - 86400]})
    assert orq["candidato_limpieza"]() is None           # lo usaste ayer
    _limpieza(orq, tmp_path, monkeypatch)
    (tmp_path / "modelos-descarga.json").write_text('{"modelos": []}')
    assert orq["candidato_limpieza"]() is None           # no se podria volver a bajar


def test_no_borra_si_cambio_mientras_esperaba(orq, tmp_path, monkeypatch):
    import pytest
    f = _limpieza(orq, tmp_path, monkeypatch)
    c = orq["candidato_limpieza"]()
    monkeypatch.setitem(orq, "leer_config", lambda: {"roles": {"chat": "m"}})
    with pytest.raises(RuntimeError):
        orq["borrar_modelo"](c)
    assert f.exists()


def test_novedades_primera_vez_solo_memoriza(orq, tmp_path, monkeypatch):
    lista = [{"id": "a/uno", "downloads": 5}]
    arbol = [{"type": "file", "path": "m.gguf", "size": 3 * 10 ** 9}]

    def resp(req):
        return httpx.Response(200, json=arbol if "/tree/" in req.url.path else lista)
    monkeypatch.setitem(orq, "_cliente_hf", lambda timeout=30: httpx.AsyncClient(transport=httpx.MockTransport(resp)))
    monkeypatch.setitem(orq, "CURADOR_ESTADO", tmp_path / "c.json")
    monkeypatch.setitem(orq, "leer_config", lambda: {"vigiaConsultas": ["x"]})
    monkeypatch.setitem(orq, "leer_modelos", lambda: [])
    assert asyncio.run(orq["buscar_novedades"]()) == []
    lista.append({"id": "b/dos", "downloads": 9})
    assert [x["id"] for x in asyncio.run(orq["buscar_novedades"]())] == ["b/dos"]
    assert asyncio.run(orq["buscar_novedades"]()) == []  # ya avisado


def test_baja_del_commit_fijado_y_lo_anota(orq, tmp_path, monkeypatch):
    pedidos = _preparar(orq, tmp_path, monkeypatch)
    real = orq["_cliente_hf"]
    monkeypatch.setitem(orq, "_commit_hf", lambda repo: _valor("abc123"))
    _instalar(orq)
    assert any("/resolve/abc123/" in r.url.path for r in pedidos)
    m = json.loads((tmp_path / "modelos-descarga.json").read_text())["modelos"][0]
    assert m["revision"] == "abc123" and m["sha256"] == SHA
    assert real


async def _valor(v):
    return v


def _plantilla(tmp_path, texto):
    import struct
    t = texto.encode()
    tokens = _kv("tokenizer.ggml.tokens", 9, struct.pack("<I", 8) + struct.pack("<Q", 2) + struct.pack("<Q", 1) + b"a" + struct.pack("<Q", 1) + b"b")
    kvs = [tokens, _kv("tokenizer.chat_template", 8, struct.pack("<Q", len(t)) + t)]
    f = tmp_path / "p.gguf"
    f.write_bytes(b"GGUF" + struct.pack("<I", 3) + struct.pack("<Q", 0) + struct.pack("<Q", len(kvs)) + b"".join(kvs))
    return f


def test_piensa_lo_dice_la_plantilla(orq, tmp_path):
    p = orq["piensa_segun_plantilla"]
    assert p(_plantilla(tmp_path, "{% if enable_thinking %}<think>{% endif %}"), False) is True
    assert p(_plantilla(tmp_path, "{{ messages }}"), True) is False
    roto = tmp_path / "r.gguf"
    roto.write_bytes(GGUF)
    assert p(roto, True) is True                     # sin plantilla legible: por el nombre


def _respuestas(*rs):
    lista = list(rs)

    def h(req):
        return lista.pop(0)
    return httpx.MockTransport(h)


def _probar(orq, monkeypatch, *rs):
    trans = _respuestas(*rs)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **k: _CLIENTE_REAL(transport=trans))
    return asyncio.run(orq["probar_modelo"]("m"))


def _chat(texto="", llamadas=None, tps=50.0):
    return httpx.Response(200, json={"choices": [{"message": {"content": texto, "tool_calls": llamadas or []}}],
                                     "timings": {"predicted_per_second": tps}})


def test_prueba_del_modelo(orq, monkeypatch):
    bien = _probar(orq, monkeypatch, _chat("listo"), _chat("", [{"function": {"name": "sumar"}}]))
    assert bien["ok"] and bien["herramientas"] and bien["tps"] == 50
    sin = _probar(orq, monkeypatch, _chat("listo"), _chat("son 5"))
    assert sin["ok"] and not sin["herramientas"]
    assert "vacio" in _probar(orq, monkeypatch, _chat("  "))["problema"]
    assert "marcas" in _probar(orq, monkeypatch, _chat("listo<|im_end|>"))["problema"]
    assert "HTTP 500" in _probar(orq, monkeypatch, httpx.Response(500, text="fallo"))["problema"]


def test_modelo_roto_no_ofrece_afinar(orq, tmp_path, monkeypatch):
    preg, avisado = [], []

    async def resultado(mid):
        return {"ok": False, "problema": "respondio vacio"}

    async def afinar(*a):
        preg.append(a)

    async def av(*a, **k):
        avisado.append(a)
    monkeypatch.setitem(orq, "leer_config", lambda: {})
    monkeypatch.setitem(orq, "motivo_ocupado", lambda: "")
    monkeypatch.setitem(orq, "probar_modelo", resultado)
    monkeypatch.setitem(orq, "preguntar_afinar", afinar)
    monkeypatch.setitem(orq, "_anotar_prueba", lambda *a: None)
    monkeypatch.setitem(orq, "avisos", types.SimpleNamespace(avisar=av))
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(evento=lambda *_: None, modelo=None))
    asyncio.run(orq["tras_instalar"]("m", "M"))
    assert not preg and avisado
    monkeypatch.setitem(orq, "probar_modelo", lambda mid: _valor({"ok": True, "tps": 5, "herramientas": True}))
    asyncio.run(orq["tras_instalar"]("m", "M"))
    assert preg == [("m", "M")]


def test_propuesta_y_volver_de_rol(orq, tmp_path, monkeypatch):
    d = tmp_path / "pruebas" / "programador" / "resultados"
    d.mkdir(parents=True)
    fila = lambda t, b: {"tps": t, "texto": f"**Verificacion automatica:** {b}/4\n"}
    (d / "n.json").write_text(json.dumps({"respuestas": [fila(30, 4)]}))
    (d / "t.json").write_text(json.dumps({"respuestas": [fila(40, 3)]}))
    (d / "malo.json").write_text(json.dumps({"respuestas": [fila(90, 1)]}))
    (d / "lento.json").write_text(json.dumps({"respuestas": [fila(5, 4)]}))
    monkeypatch.setitem(orq, "KLEM", tmp_path)
    v = orq["conviene_cambiar"]
    assert v("programador", "n", "t") and not v("programador", "malo", "t") and not v("programador", "lento", "t")
    cfg = tmp_path / "o.json"
    cfg.write_text(json.dumps({"roles": {"constructor": "t"}}))
    monkeypatch.setitem(orq, "CONFIG", cfg)
    monkeypatch.setitem(orq, "CURADOR_ESTADO", tmp_path / "c.json")
    monkeypatch.setitem(orq, "leer_modelos", lambda: [{"id": "n"}])
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(evento=lambda *_: None))
    orq["cambiar_rol"]("constructor", "n")
    assert json.loads(cfg.read_text())["roles"]["constructor"] == "n"
    assert "volvio" in orq["volver_rol"]()
    assert json.loads(cfg.read_text())["roles"]["constructor"] == "t"
    assert "No hay" in orq["volver_rol"]()


def test_sin_respuesta_no_es_un_no(orq, tmp_path, monkeypatch):
    monkeypatch.setitem(orq, "CURADOR_ESTADO", tmp_path / "c.json")
    orq["anotar_propuesta"]("n", "constructor", "x")
    ap = {"id": "a", "estado": "pendiente"}
    monkeypatch.setitem(orq, "avisos", types.SimpleNamespace(nueva_aprobacion=lambda *_: ap, APROBACIONES={"a": ap}))
    monkeypatch.setitem(orq, "_esperar_respuesta", lambda i: _valor("sin respuesta"))
    p = orq["_curador"]()["propuestas"]["n"]
    asyncio.run(orq["preguntar_propuesta"]("n", p))
    assert "n" in orq["_curador"]()["propuestas"]        # se repregunta
    monkeypatch.setitem(orq, "_esperar_respuesta", lambda i: _valor("no"))
    asyncio.run(orq["preguntar_propuesta"]("n", p))
    assert "n" not in orq["_curador"]()["propuestas"]


def test_loras_familia_y_permisos(orq):
    f = orq["familia_lora"]
    assert f("Illustrious") == "sdxl" and f("NoobAI") == "sdxl" and f("Qwen Image 2.1") == "qwen-2.1"
    assert f("Qwen Image 1") == "" and f("SD 1.5") == "" and f("Pony") == ""
    p = orq["lora_permitida"]
    assert p({"type": "LORA"}) and not p({"type": "LORA", "poi": True}) and not p({"type": "LORA", "minor": True})
    assert not p({"type": "Checkpoint"})
    v = {"files": [{"name": "a.ckpt", "primary": True}, {"name": "b.safetensors"}]}
    assert orq["archivo_lora"](v)["name"] == "b.safetensors"     # nunca el .ckpt, aunque sea el principal
    assert orq["archivo_lora"]({"files": [{"name": "a.pt"}]}) is None


def _st():
    import struct
    h = b'{"a": {}}'
    return struct.pack("<Q", len(h)) + h + b"datos"


def _civitai(orq, tmp_path, monkeypatch, modelo=None, base="Illustrious", cuerpo=None, sha=None):
    cuerpo = _st() if cuerpo is None else cuerpo
    version = {"modelId": 7, "baseModel": base, "trainedWords": ["rem | x", "maid\n"], "files": [{
        "name": "../rem.safetensors", "primary": True, "sizeKB": 1, "downloadUrl": "https://civitai.com/api/download/models/9",
        "hashes": {"SHA256": (sha or hashlib.sha256(cuerpo).hexdigest()).upper()}}]}

    def h(req):
        if "/model-versions/" in req.url.path:
            return httpx.Response(200, json=version)
        if "/api/v1/models/" in req.url.path:
            return httpx.Response(200, json=modelo or {"type": "LORA", "name": "Rem"})
        return httpx.Response(200, content=cuerpo)
    monkeypatch.setitem(orq, "_cliente_civitai", lambda timeout=30: httpx.AsyncClient(transport=httpx.MockTransport(h)))
    monkeypatch.setitem(orq, "carpeta_ia", lambda c, s, cfg=None: tmp_path / s)
    monkeypatch.setitem(orq, "KLEM", tmp_path)
    monkeypatch.setitem(orq, "leer_config", lambda: {})
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(evento=lambda *_: None))
    (tmp_path / "comfy-workflows").mkdir(exist_ok=True)
    orq["_descargas_modelos"].clear()

    async def correr():
        orq["_turno_descarga"]._loop = None
        txt = await orq["_instalar_lora"](9)
        await asyncio.gather(*[t for t in orq["_tareas_modelos"].values() if t.get_loop() is asyncio.get_running_loop()])
        return txt
    return asyncio.run(correr())


def test_instala_lora_y_la_anota(orq, tmp_path, monkeypatch):
    assert "Bajando" in _civitai(orq, tmp_path, monkeypatch)
    f = tmp_path / "comfy-modelos" / "loras" / "rem.safetensors"     # sin el ../ que traia el nombre
    assert f.read_bytes() == _st()
    linea = (tmp_path / "comfy-workflows" / "loras.md").read_text().strip()
    assert "base: sdxl" in linea and "civitai: 9" in linea and linea.count("|") == 5   # palabras sin romper el formato
    assert "Ya esta" in _civitai(orq, tmp_path, monkeypatch)


def test_lora_rechazadas(orq, tmp_path, monkeypatch):
    assert "persona real" in _civitai(orq, tmp_path, monkeypatch, modelo={"type": "LORA", "poi": True})
    assert "no serviria" in _civitai(orq, tmp_path, monkeypatch, base="Qwen Image 1")
    _civitai(orq, tmp_path, monkeypatch, cuerpo=b"x" * 200)
    assert "no es un safetensors" in next(iter(orq["_descargas_modelos"].values()))["error"]
    assert not list((tmp_path / "comfy-modelos" / "loras").glob("*.safetensors"))
    _civitai(orq, tmp_path, monkeypatch, sha="0" * 64)
    assert "SHA256" in next(iter(orq["_descargas_modelos"].values()))["error"]


def test_api_curador(orq, cliente, tmp_path, monkeypatch):
    monkeypatch.setitem(orq, "CURADOR_ESTADO", tmp_path / "c.json")
    monkeypatch.setitem(orq, "leer_modelos", lambda: [{"id": "m", "prueba": {"ok": True, "tps": 5}}, {"id": "n"}])
    d = cliente.get("/api/curador").json()
    assert d["pruebas"] == [{"id": "m", "nombre": "m", "ok": True, "tps": 5}] and "discoLibreGB" in d


def test_tamano_legible(orq):
    assert orq["tam_legible"](1185376) == "1.2 MB" and orq["tam_legible"](6 * 10 ** 9) == "6.0 GB"


def test_busqueda_prueba_palabra_por_palabra(orq, monkeypatch):
    vistos = []

    def h(req):
        q = req.url.params["search"]
        vistos.append(q)
        return httpx.Response(200, json=[{"id": "a/b", "downloads": 3}] if q == "coding" else [])
    monkeypatch.setitem(orq, "_cliente_hf", lambda timeout=30: httpx.AsyncClient(transport=httpx.MockTransport(h)))
    assert "a/b" in asyncio.run(orq["_buscar_modelos"]("small coding model"))
    assert vistos == ["small coding model", "coding"]


def test_retoma_lo_que_bajaba(orq, tmp_path, monkeypatch):
    llamadas = []
    monkeypatch.setitem(orq, "CURADOR_ESTADO", tmp_path / "c.json")
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(evento=lambda *_: None))
    monkeypatch.setitem(orq, "_instalar", lambda r, a: _valor(llamadas.append((r, a)) or "ok"))
    orq["_anotar_instalando"]("k", {"repo": "o/r", "archivo": "m.gguf"})
    asyncio.run(orq["retomar_instalaciones"]())
    assert llamadas == [("o/r", "m.gguf")]
    orq["_anotar_instalando"]("k", None)
    llamadas.clear()
    asyncio.run(orq["retomar_instalaciones"]())
    assert not llamadas
