from _base import caso, correr, inv_con, foto, cantidades, espera_error


@caso
def pila_respeta_maximo():
    inv = inv_con(3, ("pocion_menor", 18))
    inv.agregar("pocion_menor", 5)
    assert cantidades(inv) == [("pocion_menor", 20), ("pocion_menor", 3)], cantidades(inv)


@caso
def pila_reparte_en_varias():
    inv = inv_con(12, ("pocion_menor", 18))
    inv.agregar("pocion_menor", 45)
    assert [c for _, c in cantidades(inv)] == [20, 20, 20, 3], cantidades(inv)


@caso
def llena_casillas_existentes_en_orden():
    inv = inv_con(5, ("hierba", 99), ("frasco", 1))
    inv.casillas[0]["cantidad"] = 90
    inv.agregar("hierba", 15)
    assert cantidades(inv) == [("hierba", 99), ("frasco", 1), ("hierba", 6)], cantidades(inv)


@caso
def agregar_lleno_es_atomico():
    from juego.inventario import InventarioLleno
    inv = inv_con(2, ("hierba", 99), ("pocion_menor", 15))
    antes = foto(inv)
    espera_error(lambda: inv.agregar("pocion_menor", 10), InventarioLleno)
    assert foto(inv) == antes, f"cambio el inventario: {cantidades(inv)}"


@caso
def equipables_con_durabilidad():
    inv = inv_con(4, ("espada_hierro", 2))
    assert len(inv.casillas) == 2 and all(c["durabilidad"] == 40 and c["cantidad"] == 1 for c in inv.casillas), inv.casillas


@caso
def comprar_sin_espacio_no_cobra():
    from juego.monedero import Monedero
    from juego.tienda import Tienda, TiendaError
    inv, mon = inv_con(1, ("pocion_menor", 19)), Monedero(1000)
    antes = foto(inv, mon)
    espera_error(lambda: Tienda(inv, mon).comprar("pocion_menor", 5), TiendaError, "sin_espacio")
    assert foto(inv, mon) == antes, f"cambio algo: oro {mon.oro}, {cantidades(inv)}"


@caso
def comprar_ok():
    from juego.monedero import Monedero
    from juego.tienda import Tienda
    inv, mon = inv_con(2, ("pocion_menor", 19)), Monedero(1000)
    gasto = Tienda(inv, mon).comprar("pocion_menor", 3)
    assert gasto == 75 and mon.oro == 925, (gasto, mon.oro)
    assert [c for _, c in cantidades(inv)] == [20, 2], cantidades(inv)


@caso
def comprar_sin_oro_no_agrega():
    from juego.monedero import Monedero
    from juego.tienda import Tienda, TiendaError
    inv, mon = inv_con(3), Monedero(10)
    espera_error(lambda: Tienda(inv, mon).comprar("eter", 1), TiendaError, "sin_oro")
    assert mon.oro == 10 and inv.casillas == []


correr()
