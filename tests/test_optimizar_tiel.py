"""Esperas de Tiel: no sacarlo de la tarjeta ni releer el chat sin necesidad."""
import asyncio
import types


def _rol(orq, texto, grupos):
    return orq["elegir_rol"]({"messages": [{"role": "user", "content": texto}],
                              "tools": orq["esquemas_chat"]({"herramientas": grupos})})[0]


def test_revisar_a_mitad_de_trabajo_no_saca_al_constructor(orq, monkeypatch):
    cfg = orq["leer_config"]()
    cfg["roles"].update(constructor="tiel", revisor="otro", arquitecto="otro2")
    monkeypatch.setitem(orq, "leer_config", lambda: cfg)
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(modelo={"id": "tiel"}))
    assert _rol(orq, "revisa si quedo bien", ["archivos"]) == "constructor"
    assert _rol(orq, "dame un plan para esto", ["archivos"]) == "constructor"
    assert _rol(orq, "revisa si quedo bien", []) == "revisor"       # sin herramientas de trabajo sigue igual
    monkeypatch.setitem(orq, "gestor", types.SimpleNamespace(modelo={"id": "otro3"}))
    assert _rol(orq, "revisa si quedo bien", ["archivos"]) == "revisor"     # con Tiel fuera tampoco cambia


def test_trabajo_trae_la_web_desde_el_inicio(orq):
    chat = {"herramientas": ["auto"]}
    filas = [{"rol": "user", "contenido": "arregla el bug en main.py"}]
    assert {"archivos", "terminal", "web"} <= orq["grupos_efectivos"](chat, filas)
    assert "web" not in orq["grupos_efectivos"](chat, [{"rol": "user", "contenido": "hola"}])


def test_avisa_chat_largo(orq):
    assert orq["chat_largo"]([{"role": "user", "content": "x" * 310000}])
    assert not orq["chat_largo"]([{"role": "user", "content": "x" * 1000}])
