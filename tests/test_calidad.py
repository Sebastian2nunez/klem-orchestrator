"""Parte 33: imagen correcta, prompt usado, y los logs de esperas."""
import asyncio
import base64
import json
import types


def _medios(orq, monkeypatch, tmp_path):
    (tmp_path / "subidas").mkdir()
    (tmp_path / "subidas" / "sub.png").write_bytes(b"subida")
    (tmp_path / "gen.png").write_bytes(b"generada")
    monkeypatch.setitem(orq, "carpeta_ia", lambda *a, **k: tmp_path)


SUBIDA = {"rol": "user", "contenido": "mira", "extra": {"adjuntos": [{"tipo": "imagen", "archivo": "sub.png"}]}}
GENERADA = {"rol": "tool", "contenido": "ok", "extra": {"adjuntos": [{"tipo": "imagen", "nombre": "gen.png"}]}}


def test_gana_la_imagen_mas_reciente(orq, monkeypatch, tmp_path):
    _medios(orq, monkeypatch, tmp_path)
    assert orq["ultima_imagen_chat"]([SUBIDA, GENERADA]).name == "gen.png"
    assert orq["ultima_imagen_chat"]([GENERADA, SUBIDA]).name == "sub.png"
    assert orq["ultima_imagen_chat"]([]) is None


def test_mensaje_final_trae_esa_imagen(orq, monkeypatch, tmp_path):
    _medios(orq, monkeypatch, tmp_path)
    monkeypatch.setitem(orq, "chat_mensajes", lambda _c: [SUBIDA, GENERADA])
    monkeypatch.setitem(orq, "_mensajes_sin_ultima", lambda ctx: [{"role": "user", "content": "animala"}])
    msgs = orq["_mensajes_del_chat"](types.SimpleNamespace(chat={"id": "c"}))
    assert msgs[-1]["content"][0]["text"] == "animala"
    assert msgs[-1]["content"][1]["image_url"]["url"].endswith(base64.b64encode(b"generada").decode())


def test_sin_imagen_en_el_chat_no_usa_la_de_otro(orq, monkeypatch):
    monkeypatch.setitem(orq, "_mensajes_del_chat", lambda ctx: [{"role": "user", "content": "anima"}])
    ctx = types.SimpleNamespace()
    assert "ninguna imagen" in asyncio.run(orq["_video"](ctx, {"prompt": "she slowly blinks", "desde_imagen": True}))[0]
    assert "ninguna imagen" in asyncio.run(orq["_imagen"](ctx, {"instruccion": "x"}, True))[0]


def test_modelo_recibe_el_prompt_de_la_imagen(orq, monkeypatch):
    async def falsa(ctx, a, editar=False):
        return "Imagen lista", [{"tipo": "imagen"}]
    monkeypatch.setitem(orq, "_imagen_con_otra", falsa)
    assert "a red cat" in asyncio.run(orq["_imagen"](types.SimpleNamespace(), {"prompt": "a red cat"}))[0]


def test_comandos_usan_la_misma_carpeta_que_los_archivos(orq):
    class Esp:
        def ruta(self, r):
            if r.startswith("/fuera"):
                raise ValueError("fuera")
            return r
    esp = Esp()
    assert orq["carpeta_comando"](esp, {}, {"carpeta": "/fuera/x"}) == "."
    assert orq["carpeta_comando"](esp, {}, {"carpeta": "/bien"}) == "/bien"
    assert orq["carpeta_comando"](esp, {"carpeta": "/otra"}, {"carpeta": "/bien"}) == "/otra"


def test_traza_dice_por_que_cargo(orq):
    f = orq["fila_traza"]({"hora": "1"}, {"_turno": 1.0, "_cargado": 41.0, "_antes": "estaba otro"})
    assert f["causaCarga"] == "estaba otro" and f["fecha"]
    assert "causaCarga" not in orq["fila_traza"]({}, {"_turno": 1.0, "_cargado": 1.1, "_antes": "x"})


def test_causa_carga(orq, monkeypatch):
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(modelo={"id": "a"}, eventos=[]))
    assert orq["causa_carga"]() == "estaba a"
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(modelo=None, eventos=[{"texto": "Video H3: descargo Tiel"}]))
    assert "Video H3" in orq["causa_carga"]()


def test_log_de_videos(orq, monkeypatch, tmp_path):
    log = tmp_path / "videos.jsonl"
    monkeypatch.setitem(orq, "VIDEOS_LOG", log)
    (tmp_path / "video.engine.json").write_text(json.dumps(
        {"sampling_passes": [{"step_seconds": [10, 20]}], "offload": {"pinned_layer_count": 40}, "load_seconds": 30, "sample_seconds": 200}))
    orq["resumen_motor_h3"](tmp_path)
    fila = json.loads(log.read_text())
    assert fila["pasos"] == [[10, 20]] and fila["bloquesFijos"] == 40 and fila["muestreo"] == 200
