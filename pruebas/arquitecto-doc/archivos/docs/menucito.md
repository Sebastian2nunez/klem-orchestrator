# menucito 1.1 — menús de consola

```python
from menucito import Menu

menu = Menu("Mi programa")

@menu.opcion("Saludar")
def saludar(ctx):
    nombre = ctx.preguntar("¿Cómo te llamas?")          # devuelve texto
    edad = ctx.preguntar_numero("¿Edad?", min=0)       # devuelve int o float
    ctx.decir(f"Hola {nombre}")

menu.correr()   # muestra el menú hasta que el usuario elige "Salir"
```

- Cada función de opción recibe `ctx`. No uses `input()` ni `print()`: usa `ctx.preguntar*` y `ctx.decir`.
- `ctx.tabla(filas, columnas=[...])` muestra una lista de diccionarios como tabla.
- `ctx.confirmar_si_no("¿Seguro?")` devuelve True o False.
