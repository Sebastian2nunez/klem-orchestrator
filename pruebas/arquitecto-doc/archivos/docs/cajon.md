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

## Guardar, buscar, actualizar

```python
id_nuevo = caja.guardar("ejercicios", {"nombre": "Remo", "series": 3, "peso_kg": 10.0})
caja.confirmar()          # IMPORTANTE: sin confirmar() nada se escribe al disco

lista = caja.buscar("ejercicios", donde=lambda r: not r["archivado"])
caja.actualizar("ejercicios", id_nuevo, {"peso_kg": 12.5})
caja.confirmar()
```

- `guardar()` y `actualizar()` quedan pendientes hasta `confirmar()`. Si el programa se cierra antes, se pierden.
- `caja.deshacer()` descarta los cambios pendientes.

## Borrar

`caja.borrar(coleccion, id)` elimina el registro para siempre (no se puede recuperar).
Para ocultar registros sin perderlos, usa un campo `archivado` y `actualizar()`.
