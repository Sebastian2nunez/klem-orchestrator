"""Inventario por casillas (ver docs/reglas.md, seccion 1)."""
from juego import objetos


class InventarioLleno(Exception):
    pass


class Inventario:
    def __init__(self, max_casillas: int = 12):
        self.max_casillas = max_casillas
        self.casillas: list[dict] = []

    # ---------------------------------------------------------------- consultas
    def cantidad(self, objeto_id: str) -> int:
        return sum(c["cantidad"] for c in self.casillas if c["id"] == objeto_id)

    def cantidad_libre(self, objeto_id: str) -> int:
        return sum(c["cantidad"] for c in self.casillas if c["id"] == objeto_id and not c["equipado"])

    def casillas_libres(self) -> int:
        return self.max_casillas - len(self.casillas)

    # ---------------------------------------------------------------- cambios
    def _casilla_nueva(self, objeto_id: str, cantidad: int) -> dict:
        datos = objetos.info(objeto_id)
        c = {"id": objeto_id, "cantidad": cantidad, "equipado": False}
        if datos["tipo"] == "equipable":
            c["durabilidad"] = datos["durabilidad"]
        return c

    def agregar(self, objeto_id: str, cantidad: int = 1) -> None:
        maxp = objetos.info(objeto_id)["max_pila"]
        restante = cantidad
        for c in self.casillas:
            if c["id"] == objeto_id and c["cantidad"] < maxp:
                c["cantidad"] += restante
                restante = 0
                break
        while restante > 0:
            if len(self.casillas) >= self.max_casillas:
                raise InventarioLleno(objeto_id)
            n = min(maxp, restante)
            self.casillas.append(self._casilla_nueva(objeto_id, n))
            restante -= n

    def quitar(self, objeto_id: str, cantidad: int = 1) -> None:
        """Quita unidades NO equipadas, empezando por las ultimas casillas."""
        if self.cantidad_libre(objeto_id) < cantidad:
            raise ValueError(f"no hay {cantidad} de {objeto_id} sin equipar")
        restante = cantidad
        for c in reversed(self.casillas):
            if restante and c["id"] == objeto_id and not c["equipado"]:
                n = min(c["cantidad"], restante)
                c["cantidad"] -= n
                restante -= n
        self.casillas = [c for c in self.casillas if c["cantidad"] > 0]

    def equipar(self, objeto_id: str) -> None:
        for c in self.casillas:
            if c["id"] == objeto_id and not c["equipado"]:
                if objetos.info(objeto_id)["tipo"] != "equipable":
                    raise ValueError(f"{objeto_id} no se puede equipar")
                c["equipado"] = True
                return
        raise ValueError(f"no hay {objeto_id} para equipar")
