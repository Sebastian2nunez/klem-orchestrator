"""Oro del jugador."""


class SinOro(Exception):
    pass


class Monedero:
    MAXIMO = 9999

    def __init__(self, oro: int = 0):
        self.oro = max(0, min(self.MAXIMO, int(oro)))

    def cabe(self, n: int) -> bool:
        return self.oro + n <= self.MAXIMO

    def recibir(self, n: int) -> None:
        """Para el botin: lo que pase de MAXIMO se pierde."""
        self.oro = min(self.MAXIMO, self.oro + n)

    def pagar(self, n: int) -> None:
        if n > self.oro:
            raise SinOro(f"faltan {n - self.oro} de oro")
        self.oro -= n
