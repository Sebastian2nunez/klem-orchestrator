"""Cuanto pensar en cada pedido (parte 39)."""
import pytest

STRATA = {"id": "s", "motor": "strata", "piensa": True}
BONSAI = {"id": "b", "piensa": True, "archivo": "/no/existe.gguf"}


def pedido(*textos, **extra):
    return {"messages": [{"role": "user", "content": t} for t in textos], **extra}


@pytest.mark.parametrize("texto,nivel", [
    ("hola", 0), ("¿Qué hora es?", 0), ("traduce al ingles: buenos dias", 0),
    ("Cuéntame qué diferencias hay entre un departamento y una casa para vivir solo", 1),
    ("¿Cómo funciona una aspiradora robot?", 1), ("dame una receta de pan integral", 1), ("si tengo 3 cajas de 12, ¿cuántas son?", 1),
    ("¿17*23?", 1), ("dale, sigue", 0), ("recomiéndame un programa de televisión para la noche", 1),
    ("escribe una función que ordene una lista", 2), ("arregla este bug: la función devuelve None", 2), ("¿Por qué no compila?", 2), ("x" * 2000, 2)])
def test_nivel(orq, texto, nivel):
    assert orq["nivel_esfuerzo"](pedido(texto)) == nivel


def test_en_una_conversacion_solo_sube(orq):
    assert orq["nivel_esfuerzo"](pedido("optimiza este algoritmo", "gracias")) == 2


def test_strata_y_bonsai(orq, monkeypatch):
    monkeypatch.setitem(orq, "leer_config", lambda: {"ajustes": {}, "roles": {}})
    aplicar = orq["aplicar_esfuerzo"]
    c = pedido("hola")
    assert aplicar(c, STRATA) == "bajo" and c["reasoning_effort"] == "low"
    c = pedido("hola")
    assert aplicar(c, BONSAI) == "bajo" and c["chat_template_kwargs"] == {"enable_thinking": False}
    c = pedido("optimiza este algoritmo")
    assert aplicar(c, BONSAI) == "alto" and "chat_template_kwargs" not in c         # su plantilla no distingue niveles


def test_lo_elegido_a_mano_manda(orq, monkeypatch):
    aplicar = orq["aplicar_esfuerzo"]
    monkeypatch.setitem(orq, "leer_config", lambda: {"ajustes": {}, "roles": {}})
    c = pedido("hola", chat_template_kwargs={"reasoning_effort": "xhigh"})
    assert aplicar(c, STRATA) == "" and c["reasoning_effort"] == "high"
    c = pedido("optimiza este algoritmo", chat_template_kwargs={"enable_thinking": False})
    assert aplicar(c, STRATA) == "" and c["reasoning_effort"] == "none"
    monkeypatch.setitem(orq, "leer_config", lambda: {"ajustes": {"s": {"esfuerzo": "medium"}}, "roles": {}})
    c = pedido("hola")
    assert aplicar(c, STRATA) == "" and c["reasoning_effort"] == "medium"


def test_boton_de_pensar(cliente):
    cid = cliente.post("/api/chats", json={}).json()["id"]
    d = cliente.post(f"/api/chats/{cid}", json={"pensar": True, "aFondo": True}).json()
    assert d["pensar"] and d["aFondo"]
    d = cliente.post(f"/api/chats/{cid}", json={"pensar": True}).json()
    assert d["pensar"] and not d["aFondo"]
