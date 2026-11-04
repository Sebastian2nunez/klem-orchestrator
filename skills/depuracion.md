# Depurar un error

1. Reproducir: consigue el error exacto (comando y salida completa). Sin error a la vista, no adivines.
2. Ubicar: archivo y linea del mensaje. Lee esa zona y lo que la llama (`buscar_texto` del nombre).
3. Hipotesis: escribe en una frase que crees que pasa y por que. Si hay varias, empieza por la mas simple.
4. Comprobar: agrega un print/log temporal o lee el valor, en vez de cambiar codigo a ciegas.
5. Corregir lo minimo, verificar con el mismo comando del paso 1. Quita los prints temporales.
6. Si dos intentos no funcionan: vuelve al paso 2 con lo aprendido, o deshaz y prueba otro enfoque.
   No sigas acumulando parches encima.

Pistas frecuentes:
- "X is not defined / has no attribute": nombre mal escrito, import faltante o version distinta de la API.
- Funciona a veces: orden de ejecucion, asincronia, estado compartido, archivos que cambian.
- Despues de un cambio grande dejo de andar: mira el diff (`git diff`) o los respaldos (.ia-respaldos).
