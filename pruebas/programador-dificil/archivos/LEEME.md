# Mini RPG: inventario, tienda y crafteo

Logica (sin interfaz) del inventario de un RPG. Python 3.11, **solo libreria estandar**.

## Estructura
- `juego/objetos.py`    catalogo de objetos (ids, tipo, precio, max_pila, durabilidad...).
- `juego/inventario.py` inventario por casillas.
- `juego/monedero.py`   oro del jugador.
- `juego/tienda.py`     comprar y vender.
- `juego/guardado.py`   guardar y cargar la partida (diccionarios listos para JSON).
- `docs/reglas.md`      REGLAS DEL JUEGO. Es la especificacion: el codigo debe cumplirla al pie de la letra.

## Convenciones
- No usar `print` en la logica: los errores se avisan con excepciones (cada modulo tiene las suyas).
- No cambiar la API publica existente (nombres de clases, metodos y parametros), solo agregar.
- Las operaciones son atomicas: si una operacion falla, el inventario y el oro quedan EXACTAMENTE como estaban.
- La documentacion (`docs/`) no se modifica.
