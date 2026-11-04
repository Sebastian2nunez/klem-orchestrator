import copy
from _base import caso, correr, cantidades, espera_error

V1 = {"version": 1, "oro": 340, "casillas": 6,
      "objetos": [["pocion", 25], ["hierro", 7], ["espada_hierro", 1], ["hierba", 12], ["llave_torre", 1]],
      "equipado": [2]}


def cargar(d):
    from juego.guardado import cargar as c
    return c(d)


@caso
def v1_renombra_y_reparte():
    inv, mon = cargar(copy.deepcopy(V1))
    assert mon.oro == 340 and inv.max_casillas == 6
    assert cantidades(inv) == [("pocion_menor", 20), ("pocion_menor", 5), ("mineral_hierro", 7),
                               ("espada_hierro", 1), ("hierba", 12), ("llave_torre", 1)], cantidades(inv)


@caso
def v1_equipado_y_durabilidad():
    inv, _ = cargar(copy.deepcopy(V1))
    esp = [c for c in inv.casillas if c["id"] == "espada_hierro"]
    assert len(esp) == 1 and esp[0]["equipado"] is True and esp[0]["durabilidad"] == 40, esp
    assert sum(1 for c in inv.casillas if c["equipado"]) == 1, inv.casillas
    assert all("durabilidad" not in c for c in inv.casillas if c["id"] != "espada_hierro"), inv.casillas


@caso
def no_modifica_lo_que_recibe():
    d = copy.deepcopy(V1)
    cargar(d)
    assert d == V1, "cargar modifico el diccionario recibido"


@caso
def guarda_version_2():
    from juego.guardado import guardar
    inv, mon = cargar(copy.deepcopy(V1))
    g = guardar(inv, mon)
    assert g["version"] == 2 and g["oro"] == 340 and g["casillas"] == 6, g
    assert g["objetos"][3] == {"id": "espada_hierro", "cantidad": 1, "equipado": True, "durabilidad": 40}, g["objetos"][3]
    assert g["objetos"][0] == {"id": "pocion_menor", "cantidad": 20, "equipado": False}, g["objetos"][0]
    assert "equipado" not in g, "la version 2 no usa la lista 'equipado'"


@caso
def ida_y_vuelta_conserva_durabilidad():
    from juego.guardado import guardar
    import json
    inv, mon = cargar(copy.deepcopy(V1))
    inv.casillas[3]["durabilidad"] = 13
    g = json.loads(json.dumps(guardar(inv, mon)))
    inv2, mon2 = cargar(g)
    assert inv2.casillas == inv.casillas and mon2.oro == mon.oro, (inv2.casillas, inv.casillas)


@caso
def version_desconocida():
    d = copy.deepcopy(V1)
    d["version"] = 3
    espera_error(lambda: cargar(d), ValueError)


correr()
