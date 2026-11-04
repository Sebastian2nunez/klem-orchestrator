# Reglas del juego

## 1. Inventario
- El inventario tiene `max_casillas` casillas. Cada casilla guarda un solo tipo de objeto, hasta su `max_pila` (ver catalogo).
- Al agregar, primero se llenan las casillas existentes de ese objeto (en orden), y lo que sobre va a casillas nuevas al final.
- Si no cabe TODO lo que se quiere agregar, no se agrega nada y se lanza `InventarioLleno`.
- Cada casilla es un dict `{"id", "cantidad", "equipado"}`. Las casillas de objetos `equipable` llevan ademas `"durabilidad"`
  (al crearse, la del catalogo).
- Los objetos equipados no se pueden quitar, vender ni usar como material. `cantidad()` cuenta todos; `cantidad_libre()` solo
  los no equipados.

## 2. Monedero
- El oro va de 0 a 9999 (`Monedero.MAXIMO`).
- `recibir(n)` es para el botin: si se pasa del maximo, el exceso se pierde. `cabe(n)` dice si `n` entra sin perder nada.

## 3. Tienda
Todos los errores de la tienda son `TiendaError` con un atributo `codigo`:

| codigo              | cuando |
|---------------------|--------|
| `cantidad_invalida` | cantidad menor que 1 |
| `sin_oro`           | comprar sin oro suficiente |
| `sin_espacio`       | comprar algo que no cabe en el inventario |
| `no_vendible`       | vender un objeto de tipo `mision` o con `maldito: True` |
| `sin_stock`         | vender mas unidades de las que el jugador tiene SIN EQUIPAR |
| `bolsa_llena`       | la venta haria pasar el oro de 9999 |

- Comprar cuesta `precio * cantidad`. Si falla por cualquier motivo, no se cobra nada ni se agrega nada.
- Precio de venta: el 40% del precio, **redondeado hacia abajo POR UNIDAD**, multiplicado por la cantidad.
  Ej: hierba (precio 4) vale 1 de oro por unidad, asi que 7 hierbas = 7 de oro.
- Al vender nunca se toca lo equipado. `vender` devuelve el oro recibido.
- Si la venta falla, nada cambia (ni inventario ni oro).

## 4. Guardado
Formato actual (**version 2**):
```
{"version": 2, "oro": int, "casillas": int,
 "objetos": [{"id": str, "cantidad": int, "equipado": bool, "durabilidad": int}, ...]}
```
(`durabilidad` solo en objetos equipables.)

Formato viejo (**version 1**), que todavia tienen muchos jugadores:
```
{"version": 1, "oro": int, "casillas": int,
 "objetos": [[id, cantidad], ...],
 "equipado": [indices de "objetos" que estan equipados]}
```
Al cargar una version 1:
- Ids renombrados: `pocion` -> `pocion_menor`, `hierro` -> `mineral_hierro`. Los demas ids no cambiaron.
- En la version 1 la pocion tenia max_pila 30. Si una casilla supera el `max_pila` actual, se reparte en varias casillas
  (en orden, una tras otra).
- Los equipables reciben la durabilidad del catalogo.
- `cargar` acepta version 1 y 2; cualquier otra version lanza `ValueError`. Nunca modifica el diccionario que recibe.
- `guardar` siempre escribe la version 2.

## 5. Crafteo
Recetas (`id de receta`: ingredientes -> resultado):

| receta          | ingredientes                      | resultado          |
|-----------------|-----------------------------------|--------------------|
| `pocion_menor`  | 3 `hierba` + 1 `frasco`           | 1 `pocion_menor`   |
| `pocion_mayor`  | 2 `pocion_menor` + 2 `hierba`     | 1 `pocion_mayor`   |
| `espada_hierro` | 5 `mineral_hierro`                | 1 `espada_hierro`  |

- `craftear(inventario, receta_id, veces=1)` hace la receta `veces` veces y devuelve cuantas unidades produjo.
- Solo se usan materiales sin equipar. Los ingredientes se quitan ANTES de agregar el resultado (el espacio que liberan
  sirve para el resultado).
- Es atomico: si no se puede hacer las `veces` pedidas, no hace ninguna y lanza `CrafteoError` con `codigo`:
  `receta_desconocida`, `veces_invalida` (menor que 1), `faltan_materiales` o `sin_espacio`.
- `recetas_posibles(inventario)` devuelve la lista de ids de receta que se pueden hacer al menos una vez, en orden alfabetico.
