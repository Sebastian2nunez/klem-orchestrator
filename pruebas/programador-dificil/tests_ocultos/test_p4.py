from _base import caso, correr, inv_con, foto, cantidades, espera_error


def cr():
    from juego import crafteo
    return crafteo


@caso
def basico():
    inv = inv_con(5, ("hierba", 7), ("frasco", 2))
    assert cr().craftear(inv, "pocion_menor", 2) == 2
    assert inv.cantidad("hierba") == 1 and inv.cantidad("frasco") == 0 and inv.cantidad("pocion_menor") == 2, cantidades(inv)


@caso
def faltan_es_atomico():
    inv = inv_con(5, ("hierba", 5), ("frasco", 2))
    antes = foto(inv)
    espera_error(lambda: cr().craftear(inv, "pocion_menor", 2), cr().CrafteoError, "faltan_materiales")
    assert foto(inv) == antes, cantidades(inv)


@caso
def errores_simples():
    inv = inv_con(5, ("hierba", 9), ("frasco", 9))
    espera_error(lambda: cr().craftear(inv, "elixir", 1), cr().CrafteoError, "receta_desconocida")
    espera_error(lambda: cr().craftear(inv, "pocion_menor", 0), cr().CrafteoError, "veces_invalida")


@caso
def usa_el_espacio_liberado():
    inv = inv_con(3, ("hierba", 3), ("frasco", 1), ("eter", 5))
    assert cr().craftear(inv, "pocion_menor") == 1
    assert sorted(cantidades(inv)) == [("eter", 5), ("pocion_menor", 1)], cantidades(inv)


@caso
def sin_espacio_es_atomico():
    inv = inv_con(2, ("hierba", 6), ("frasco", 2))
    antes = foto(inv)
    espera_error(lambda: cr().craftear(inv, "pocion_menor"), cr().CrafteoError, "sin_espacio")
    assert foto(inv) == antes, cantidades(inv)


@caso
def espadas_con_durabilidad():
    inv = inv_con(4, ("mineral_hierro", 10))
    assert cr().craftear(inv, "espada_hierro", 2) == 2
    esp = [c for c in inv.casillas if c["id"] == "espada_hierro"]
    assert len(esp) == 2 and all(c["durabilidad"] == 40 for c in esp), inv.casillas
    assert inv.cantidad("mineral_hierro") == 0


@caso
def pocion_mayor():
    inv = inv_con(4, ("pocion_menor", 4), ("hierba", 4))
    assert cr().craftear(inv, "pocion_mayor", 2) == 2
    assert cantidades(inv) == [("pocion_mayor", 2)], cantidades(inv)


@caso
def recetas_posibles():
    inv = inv_con(6, ("hierba", 3), ("frasco", 1), ("mineral_hierro", 5))
    assert cr().recetas_posibles(inv) == ["espada_hierro", "pocion_menor"], cr().recetas_posibles(inv)
    assert cr().recetas_posibles(inv_con(3)) == []


correr()
