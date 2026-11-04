from _base import caso, correr, inv_con, foto, cantidades, espera_error
from juego.monedero import Monedero


def tienda(inv, oro=0):
    from juego.tienda import Tienda
    mon = Monedero(oro)
    return Tienda(inv, mon), mon


@caso
def redondeo_por_unidad():
    inv = inv_con(3, ("hierba", 7))
    t, mon = tienda(inv)
    assert t.vender("hierba", 7) == 7 and mon.oro == 7, mon.oro
    assert inv.casillas == [], cantidades(inv)


@caso
def precio_normal():
    inv = inv_con(3, ("pocion_menor", 5), ("espada_hierro", 1))
    t, mon = tienda(inv, 100)
    assert t.vender("pocion_menor", 3) == 30
    assert t.vender("espada_hierro") == 120
    assert mon.oro == 250 and cantidades(inv) == [("pocion_menor", 2)], (mon.oro, cantidades(inv))


@caso
def mision_no_vendible():
    from juego.tienda import TiendaError
    inv = inv_con(3, ("llave_torre", 1))
    t, mon = tienda(inv, 50)
    antes = foto(inv, mon)
    espera_error(lambda: t.vender("llave_torre"), TiendaError, "no_vendible")
    assert foto(inv, mon) == antes


@caso
def maldito_no_vendible():
    from juego.tienda import TiendaError
    inv = inv_con(3, ("anillo_sombrio", 1))
    t, mon = tienda(inv)
    espera_error(lambda: t.vender("anillo_sombrio"), TiendaError, "no_vendible")
    assert inv.cantidad("anillo_sombrio") == 1 and mon.oro == 0


@caso
def equipado_no_se_vende():
    from juego.tienda import TiendaError
    inv = inv_con(3, ("espada_hierro", 2))
    inv.equipar("espada_hierro")
    t, mon = tienda(inv)
    assert t.vender("espada_hierro") == 120
    assert len(inv.casillas) == 1 and inv.casillas[0]["equipado"], inv.casillas
    antes = foto(inv, mon)
    espera_error(lambda: t.vender("espada_hierro"), TiendaError, "sin_stock")
    assert foto(inv, mon) == antes


@caso
def sin_stock():
    from juego.tienda import TiendaError
    inv = inv_con(3, ("hierba", 3))
    t, mon = tienda(inv)
    espera_error(lambda: t.vender("hierba", 5), TiendaError, "sin_stock")
    espera_error(lambda: t.vender("eter", 1), TiendaError, "sin_stock")
    assert inv.cantidad("hierba") == 3 and mon.oro == 0


@caso
def bolsa_llena():
    from juego.tienda import TiendaError
    inv = inv_con(3, ("espada_hierro", 1))
    t, mon = tienda(inv, 9990)
    antes = foto(inv, mon)
    espera_error(lambda: t.vender("espada_hierro"), TiendaError, "bolsa_llena")
    assert foto(inv, mon) == antes, (mon.oro, cantidades(inv))


@caso
def bolsa_justa():
    inv = inv_con(3, ("espada_hierro", 1))
    t, mon = tienda(inv, 9879)
    assert t.vender("espada_hierro") == 120 and mon.oro == 9999


@caso
def cantidad_invalida():
    from juego.tienda import TiendaError
    inv = inv_con(3, ("hierba", 3))
    t, _ = tienda(inv)
    espera_error(lambda: t.vender("hierba", 0), TiendaError, "cantidad_invalida")


correr()
