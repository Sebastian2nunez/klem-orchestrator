"""Ayudas de los tests ocultos de programador-dificil. El comparador copia los archivos que dejo el modelo y estos tests a
una carpeta temporal y corre:  python test_pN.py NOMBRE_DEL_CASO   (codigo 0 = paso, otro = fallo).
No usa los metodos internos del modelo: arma inventarios directo con los datos de juego/objetos.py."""
import copy
import sys
import traceback

_CASOS: dict = {}


def caso(f):
    """Registra un caso de prueba (se corre por su nombre)."""
    _CASOS[f.__name__] = f
    return f


def correr() -> None:
    nombre = sys.argv[1] if len(sys.argv) > 1 else ""
    if nombre not in _CASOS:
        print(f"no existe el caso '{nombre}'. Hay: {', '.join(_CASOS)}")
        sys.exit(2)
    try:
        _CASOS[nombre]()
    except AssertionError as e:
        print(f"FALLA {nombre}: {e}")
        sys.exit(1)
    except Exception as e:                       # el codigo del modelo se cayo
        print(f"ERROR {nombre}: {type(e).__name__}: {e}")
        traceback.print_exc(limit=3)
        sys.exit(1)
    print(f"OK {nombre}")
    sys.exit(0)


def inv_con(max_casillas: int, *pilas):
    """Inventario con casillas armadas a mano: (objeto_id, cantidad) se reparte en casillas de su max_pila."""
    from juego import objetos
    from juego.inventario import Inventario
    inv = Inventario(max_casillas)
    for objeto_id, cantidad in pilas:
        datos = objetos.info(objeto_id)
        while cantidad > 0:
            n = min(cantidad, datos["max_pila"])
            c = {"id": objeto_id, "cantidad": n, "equipado": False}
            if datos["tipo"] == "equipable":
                c["durabilidad"] = datos["durabilidad"]
            inv.casillas.append(c)
            cantidad -= n
    return inv


def cantidades(inv) -> list:
    return [(c["id"], c["cantidad"]) for c in inv.casillas]


def foto(inv, mon=None):
    """Estado completo para comparar antes/despues (una operacion que falla no debe cambiar nada)."""
    return copy.deepcopy(inv.casillas), (mon.oro if mon is not None else None)


def espera_error(fn, tipo, codigo: str | None = None) -> None:
    try:
        fn()
    except tipo as e:
        if codigo is not None:
            assert getattr(e, "codigo", None) == codigo, f"se esperaba codigo '{codigo}' y fue '{getattr(e, 'codigo', None)}'"
        return
    except Exception as e:
        raise AssertionError(f"se esperaba {tipo.__name__} y salio {type(e).__name__}: {e}")
    raise AssertionError(f"se esperaba {tipo.__name__}{f' ({codigo})' if codigo else ''} y no hubo error")
