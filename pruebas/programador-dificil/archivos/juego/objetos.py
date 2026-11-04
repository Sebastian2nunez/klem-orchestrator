"""Catalogo de objetos. Los ids no se cambian: los usan las partidas guardadas."""

CATALOGO = {
    "pocion_menor":   {"nombre": "Pocion menor", "tipo": "consumible", "precio": 25, "max_pila": 20},
    "pocion_mayor":   {"nombre": "Pocion mayor", "tipo": "consumible", "precio": 90, "max_pila": 10},
    "eter":           {"nombre": "Eter", "tipo": "consumible", "precio": 150, "max_pila": 10},
    "hierba":         {"nombre": "Hierba", "tipo": "material", "precio": 4, "max_pila": 99},
    "frasco":         {"nombre": "Frasco vacio", "tipo": "material", "precio": 6, "max_pila": 99},
    "mineral_hierro": {"nombre": "Mineral de hierro", "tipo": "material", "precio": 12, "max_pila": 99},
    "espada_hierro":  {"nombre": "Espada de hierro", "tipo": "equipable", "precio": 300, "max_pila": 1, "durabilidad": 40},
    "escudo_roble":   {"nombre": "Escudo de roble", "tipo": "equipable", "precio": 180, "max_pila": 1, "durabilidad": 30},
    "anillo_sombrio": {"nombre": "Anillo sombrio", "tipo": "equipable", "precio": 500, "max_pila": 1, "durabilidad": 99,
                       "maldito": True},
    "llave_torre":    {"nombre": "Llave de la torre", "tipo": "mision", "precio": 0, "max_pila": 1},
}


def info(objeto_id: str) -> dict:
    try:
        return CATALOGO[objeto_id]
    except KeyError:
        raise KeyError(f"objeto desconocido: {objeto_id}") from None
