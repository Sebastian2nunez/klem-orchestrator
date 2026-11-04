"""Guardar y cargar la partida como diccionarios listos para JSON (ver docs/reglas.md, seccion 4)."""
from juego.inventario import Inventario
from juego.monedero import Monedero

VERSION = 1


def guardar(inventario: Inventario, monedero: Monedero) -> dict:
    return {
        "version": VERSION,
        "oro": monedero.oro,
        "casillas": inventario.max_casillas,
        "objetos": [[c["id"], c["cantidad"]] for c in inventario.casillas],
        "equipado": [i for i, c in enumerate(inventario.casillas) if c["equipado"]],
    }


def cargar(datos: dict) -> tuple[Inventario, Monedero]:
    inv = Inventario(datos["casillas"])
    for i, (objeto_id, cantidad) in enumerate(datos["objetos"]):
        c = inv._casilla_nueva(objeto_id, cantidad)
        c["equipado"] = i in datos.get("equipado", [])
        inv.casillas.append(c)
    return inv, Monedero(datos["oro"])
