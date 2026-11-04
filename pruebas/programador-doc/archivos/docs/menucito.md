# menucito 1.1 — menús de consola

```python
from menucito import Menu

menu = Menu("Mi programa")

@menu.opcion("Saludar")
def saludar(ctx):
    nombre = ctx.preguntar("¿Cómo te llamas?")          # devuelve texto
    ctx.decir(f"Hola {nombre}")

menu.correr()   # muestra el menú hasta que el usuario elige "Salir"
```

- Cada función de opción recibe `ctx`. No uses `input()` ni `print()`: usa los métodos de `ctx`.

## Métodos de ctx

- `ctx.preguntar(texto)` devuelve texto.
- `ctx.preguntar_entero(texto, min=None, max=None)` devuelve siempre un `int`.
- `ctx.preguntar_numero(texto, min=None, max=None)` devuelve `int` o `float` según lo que escriba el usuario (si escribe "3.5", es float).
- `ctx.elegir(texto, opciones, mostrar=str)` muestra una lista numerada y devuelve el elemento elegido (no su número). `mostrar` es una función que convierte cada opción en el texto que se ve. Si `opciones` está vacía devuelve `None`.
- `ctx.confirmar_si_no(texto)` devuelve True o False.
- `ctx.tabla(filas, columnas=[...])` muestra una lista de diccionarios como tabla.
- `ctx.decir(texto)` muestra un mensaje.
