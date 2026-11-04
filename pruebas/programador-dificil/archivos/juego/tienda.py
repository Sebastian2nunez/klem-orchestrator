"""Tienda: comprar y vender (ver docs/reglas.md, seccion 3)."""
from juego import objetos
from juego.inventario import Inventario
from juego.monedero import Monedero, SinOro


class TiendaError(Exception):
    def __init__(self, codigo: str, mensaje: str = ""):
        super().__init__(mensaje or codigo)
        self.codigo = codigo


class Tienda:
    def __init__(self, inventario: Inventario, monedero: Monedero):
        self.inventario = inventario
        self.monedero = monedero

    def comprar(self, objeto_id: str, cantidad: int = 1) -> int:
        """Compra y devuelve el oro gastado."""
        if cantidad < 1:
            raise TiendaError("cantidad_invalida")
        total = objetos.info(objeto_id)["precio"] * cantidad
        try:
            self.monedero.pagar(total)
        except SinOro as e:
            raise TiendaError("sin_oro", str(e)) from None
        self.inventario.agregar(objeto_id, cantidad)
        return total

    def vender(self, objeto_id: str, cantidad: int = 1) -> int:
        """Vende y devuelve el oro recibido."""
        raise NotImplementedError("pendiente")
