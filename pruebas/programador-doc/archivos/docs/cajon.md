# cajon 2.3 — guardado local de datos

`cajon` guarda colecciones de registros en un archivo local. No usa internet.

## Abrir y cerrar

```python
import cajon
caja = cajon.abrir("datos.cajon")   # crea el archivo si no existe
...
caja.cerrar()
```

## Esquemas (obligatorio)

Antes de guardar en una colección hay que registrar su esquema. Si no, `guardar()` lanza `cajon.ErrorSinEsquema`.

```python
caja.registrar_esquema("ejercicios", cajon.Esquema({
    "nombre": cajon.Texto(max=60),
    "series": cajon.Entero(min=1),
    "peso_kg": cajon.Decimal(min=0),
    "archivado": cajon.Logico(defecto=False),
}))
```

Tipos: `cajon.Texto(max=)`, `cajon.Entero(min=, max=)`, `cajon.Decimal(min=, max=)`, `cajon.Logico(defecto=)`, `cajon.Fecha()`.
`cajon.hoy()` devuelve la fecha de hoy, lista para un campo `cajon.Fecha()`.

- Un campo `cajon.Entero` solo acepta `int`. Si recibe un `float` (aunque sea 3.0), `guardar()` y `actualizar()` lanzan `cajon.ErrorTipo`.
- Registrar **el mismo** esquema otra vez es seguro (no hace nada): por eso se puede registrar en cada arranque.
- Registrar un esquema **distinto** para una colección que ya existe lanza `cajon.ErrorEsquemaDistinto`. Para cambiar un esquema existente se usa `migrar()` (ver más abajo).

## Guardar, buscar, actualizar

```python
id_nuevo = caja.guardar("ejercicios", {"nombre": "Remo", "series": 3, "peso_kg": 10.0})
caja.confirmar()          # IMPORTANTE: sin confirmar() nada se escribe al disco

lista = caja.buscar("ejercicios", donde=lambda r: not r["archivado"])
caja.actualizar("ejercicios", id_nuevo, {"peso_kg": 12.5})
caja.confirmar()
```

- `buscar(coleccion, donde=None, orden=None, desc=False, limite=None)` devuelve una lista de diccionarios. Cada uno trae además la clave `"id"` del registro.
  Ejemplo: `caja.buscar("ejercicios", orden="peso_kg", desc=True, limite=3)` devuelve los 3 más pesados.
- `actualizar(coleccion, id, cambios)` cambia solo los campos indicados.
- `guardar()` y `actualizar()` quedan pendientes hasta `confirmar()`. Si el programa se cierra antes, se pierden.
- `caja.deshacer()` descarta los cambios pendientes.

## Transacciones (varias escrituras que deben ocurrir juntas)

```python
with caja.transaccion():
    caja.actualizar("cuentas", id_a, {"saldo": 50})
    caja.guardar("movimientos", {"cuenta": id_a, "monto": -50})
# Al salir del bloque se confirma todo solo. Si ocurre una excepción adentro, se deshace todo.
```

- **No llames `confirmar()` dentro de una transacción**: lanza `cajon.ErrorTransaccion`.

## Migraciones (cambiar el esquema de una colección que ya tiene datos)

```python
def agregar_pais(registro):
    registro["pais"] = "Chile"
    return registro

caja.migrar("clientes", cajon.Esquema({
    "nombre": cajon.Texto(max=60),
    "pais": cajon.Texto(max=40),
}), agregar_pais, version=2)
```

- `migrar(coleccion, esquema_nuevo, funcion, version=)` aplica `funcion` a cada registro existente y deja `esquema_nuevo` como el esquema de la colección. Se confirma solo.
- Si la colección ya está en esa versión, no hace nada: se puede llamar en cada arranque.
- Después de `migrar()` no registres el esquema viejo de esa colección: lanzaría `cajon.ErrorEsquemaDistinto`.
- `caja.version_esquema(coleccion)` devuelve la versión actual (1 si nunca se migró).

## Borrar

`caja.borrar(coleccion, id)` elimina el registro para siempre (no se puede recuperar).
Para ocultar registros sin perderlos, usa un campo `archivado` y `actualizar()`.
