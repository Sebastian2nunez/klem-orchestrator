"""Temas delicados no van a modelos sin filtros (parte 27)."""
import types

SIN = {"id": "bonsai2-27b-abliterated", "nombre": "Bonsai 2 27B sin filtros", "archivo": "x-Abliterated-PTQ1_0.gguf"}
TIEL = {"id": "tiel-coder-q4-k-xl", "nombre": "Tiel-Coder 35B-A3B Q4_K_XL", "archivo": "Tiel.gguf"}


def u(*textos):
    return {"messages": [{"role": "user", "content": t} for t in textos]}


def test_sin_filtros_y_temas(orq):
    assert orq["es_sin_filtros"](SIN) and not orq["es_sin_filtros"](TIEL)
    assert not orq["es_sin_filtros"](dict(SIN, sinFiltros=False))            # se puede marcar a mano
    t = orq["tema_delicado"]
    assert t(u("analiza mis gastos de la cartola")) == "plata"
    assert t(u("tengo deudas en la tarjeta de credito", "ok", "y si fueran 3 millones?")) == "plata"   # sigue el tema
    assert t(u("me duele el pecho, que medicamento tomo?")) == "salud"
    assert t(u("me llego el finiquito, esta bien calculado?")) == "legal"
    assert t(u("cuentame un chiste", "otro")) == ""


def test_desvia_solo_lo_delicado_del_sin_filtros(orq, monkeypatch):
    modelos = {"chat": SIN, "constructor": TIEL}
    falso = types.SimpleNamespace(resolver=lambda n: modelos.get(n) or {SIN["id"]: SIN, TIEL["id"]: TIEL}.get(n),
                                  evento=lambda *_: None)
    monkeypatch.setitem(orq, "gestor", falso)
    monkeypatch.setitem(orq, "leer_config", lambda: {"roles": {"chat": SIN["id"], "constructor": TIEL["id"]}})
    d = orq["desviar_si_delicado"]
    m, et = d(SIN, u("quiero invertir 2 millones"), "bonsai2-27b-abliterated")
    assert m is TIEL and "tema delicado: plata" in et
    assert d(SIN, u("hola"), "x") == (SIN, "x")                     # conversacion normal: sigue en el que eligio
    assert d(TIEL, u("quiero invertir"), "x") == (TIEL, "x")       # ya es uno con filtros: no se toca


def test_revisa_y_arregla_va_al_constructor(orq):
    """28-10: "Revisa como se ve la app y arregla lo que este mal" iba al revisor (Swift) y daba vueltas."""
    rol = lambda t: orq["elegir_rol"]({"messages": [{"role": "user", "content": t}]})[0]
    assert rol("revisa este codigo, hay algun error?") == "revisor"
    assert rol("Revisa como se ve la app y arregla lo que este mal") != "revisor"
    assert rol("disena la arquitectura del proyecto") == "arquitecto"
    assert rol("disena la pantalla y crea los archivos") != "arquitecto"


def test_codigo_de_finanzas_no_es_delicado(orq, monkeypatch):
    """28-10: "tengo un proyecto de inversiones, revisalo..." se desviaba como tema delicado (plata)."""
    import types
    falso = types.SimpleNamespace(resolver=lambda n: {"constructor": TIEL}.get(n, TIEL), evento=lambda *_: None)
    monkeypatch.setitem(orq, "gestor", falso)
    monkeypatch.setitem(orq, "leer_config", lambda: {"roles": {"constructor": TIEL["id"]}, "consultas": {}})
    d = orq["desviar_si_delicado"]
    assert d(SIN, u("tengo un proyecto de inversiones, revisalo y que se vea bien"), "x") == (SIN, "x")
    assert d(SIN, u("quiero invertir mis ahorros"), "x")[0] is TIEL
    rol = lambda t: orq["elegir_rol"]({"messages": [{"role": "user", "content": t}]})[0]
    assert rol("puedes revisarlo, sacarle pantallazos y que todo funcione y se vea bien?") != "revisor"


def test_captura_en_trabajo_de_codigo_va_al_constructor(orq, monkeypatch):
    """28-10: las capturas de mirar_web mandaban el trabajo de Tiel al modelo de chat (Bonsai sin filtros, 32k)."""
    monkeypatch.setitem(orq, "leer_config", lambda: {"roles": {"chat": "bonsai", "constructor": "tiel"},
                                                     "ajustes": {"bonsai": {"vision": True}, "tiel": {"vision": True}}})
    monkeypatch.setitem(orq, "leer_modelos", lambda: [{"id": "bonsai", "mmproj": "x"}, {"id": "tiel", "mmproj": "y"}])
    monkeypatch.setitem(orq, "gestor", None)
    img = {"role": "user", "content": [{"type": "text", "text": "Captura"},
                                       {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}}]}
    codigo = [{"type": "function", "function": {"name": "escribir_archivo"}}]
    assert orq["elegir_rol"]({"messages": [img], "tools": codigo})[0] == "constructor"
    assert orq["elegir_rol"]({"messages": [img]})[0] == "chat"                  # una foto en un chat normal: el de chat
