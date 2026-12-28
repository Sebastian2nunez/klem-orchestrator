"""La pagina de esperas: cuentas por semana, sin datos y sin contar lo que se escribio."""
import asyncio
import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "orquestador"))
import esperas  # noqa: E402

HOY = dt.date(2026, 3, 18)                       # miercoles


def _filas(tmp_path):
    chat = {"modelo": "Qwen", "estado": "listo", "cola": 2.0, "preparar": 0.5, "primerToken": 1.5, "generar": 10.0, "total": 34.0, "tokens": 300}
    x = [{**chat, "fecha": "2026-03-04", "hora": "10:00:00", "carga": 0.0},
         {**chat, "inicio": "2026-03-16T09:00:00", "carga": 20.0, "causaCarga": "estaba bonsai"},
         {**chat, "inicio": "2026-03-17T09:00:00", "carga": 24.0, "causaCarga": "sin modelo: 0317-secreto: descargo Qwen", "trasTrabajo": "afinado"},
         {"inicio": "2026-03-17T08:00:00", "clase": "3D", "trabajo": "casa.py", "cola": 5.0, "duro": 60.0, "total": 65.0, "sigueDeOtro": True, "codigo": 0}]
    (tmp_path / "pedidos.jsonl").write_text("roto\n" + "".join(json.dumps(f) + "\n" for f in x), encoding="utf-8")
    return esperas.leer(tmp_path, {"bonsai": "Bonsai"})


def test_resumen_por_semana(tmp_path):
    r = esperas.resumen(_filas(tmp_path), 12, HOY)
    assert [s["semana"] for s in r["semanas"]] == ["2026-03-02", "2026-03-09", "2026-03-16"]
    assert r["semanas"][1]["pedidos"] == 0 and r["semanas"][2] == {
        "semana": "2026-03-16", "pedidos": 2, "trabajos": 1, "cola_s": 4.0, "carga_s": 44.0, "leer_s": 4.0, "escribir_s": 20.0}
    assert [(c["de"], c["a"], c["total_s"]) for c in r["cambios"]] == [("un trabajo de la tarjeta", "Qwen", 24.0), ("Bonsai", "Qwen", 20.0)]
    assert r["ahorro"] == {"recargas": 1, "carga_s": 22.0, "segundos": 22}
    assert len(esperas.resumen(_filas(tmp_path), 1, HOY)["semanas"]) == 1


def test_sin_datos(tmp_path):
    r = esperas.resumen(esperas.leer(tmp_path), 12, HOY)
    assert r["semanas"] == [] and r["pedidos"] == 0 and r["primera_palabra_s"] is None
    assert esperas.a_csv([]).count("\n") == 1


def test_exportar_sin_nombres_de_trabajos(tmp_path):
    filas = _filas(tmp_path)
    assert "secreto" not in esperas.a_csv(filas) and "casa.py" not in esperas.a_csv(filas)
    esperas.a_sqlite(filas, tmp_path / "e.sqlite")
    esperas.a_sqlite(filas, tmp_path / "e.sqlite")
    con = sqlite3.connect(tmp_path / "e.sqlite")
    assert con.execute("SELECT sum(carga_s) FROM esperas WHERE semana = '2026-03-16'").fetchone() == (44.0,)
    con.close()


def test_lo_que_no_es_chat_tambien_se_anota(orq, monkeypatch, tmp_path):
    g = orq["_soltar_con_esperas"].__globals__
    monkeypatch.setitem(g, "TRAZAS", tmp_path / "pedidos.jsonl")
    monkeypatch.setitem(g, "leer_modelos", lambda: [{"id": "qwen", "nombre": "Qwen"}])

    async def usar():
        t = orq["Turno"]()
        for motivo in ("modelo 3D", "qwen", "trabajo 0317-casa", "modo-juego"):
            await t.tomar(motivo)
            t.soltar()
        assert not t.ocupado
    asyncio.run(usar())
    assert [x["clase"] for x in esperas.leer(tmp_path)] == ["3D"]


def test_la_pagina_y_sus_datos(orq, cliente, monkeypatch, tmp_path):
    monkeypatch.setitem(orq, "TRAZAS", tmp_path / "pedidos.jsonl")
    assert cliente.get("/api/esperas").json()["semanas"] == []
    _filas(tmp_path)
    assert cliente.get("/api/esperas?semanas=104").json()["pedidos"] == 3
    assert cliente.get("/api/esperas.csv").text.count("\n") == 5
    assert "/api/esperas" in cliente.get("/esperas").text
