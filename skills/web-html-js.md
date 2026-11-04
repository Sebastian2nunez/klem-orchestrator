# Web: HTML, CSS y JavaScript

- Pagina simple: un solo index.html con <style> y <script> si no hay herramientas de build.
- Verificar JS sin navegador: `node --check archivo.js` (sintaxis). Para logica, escribe una funcion pura y pruebala con node.
- Proyectos con package.json: mira "scripts" para saber como se construye y prueba (`npm run build`, `npm test`).
  No ejecutes `npm run dev` (no termina): pidele al usuario que lo abra.
- DOM: espera a que exista (`<script defer>` o DOMContentLoaded). Usa `addEventListener`, no `onclick=` en atributos.
- fetch: siempre con manejo de error (`if (!r.ok) ...`) y `await r.json()`.
- CSS: variables en `:root`, layout con flex/grid, que funcione en celular (`<meta name="viewport" ...>`).

## Que se vea bien (leer tambien diseno-interfaces ANTES de escribir el CSS)
- Primero las variables: colores (`--fondo --texto --suave --acento --borde`), escala de espacios y de tipografia en
  `:root`, y su version oscura en `@media (prefers-color-scheme: dark)`. Nada de colores sueltos en el CSS.
- Fuentes: maximo 2, con `font-display: swap`; cargar solo los pesos que se usan. Numeros: `tabular-nums`.
- Layout: `grid` para la pagina, `flex` para filas; `max-width` en el texto (60-75ch); `clamp()` para tamanos que
  se adaptan (`font-size: clamp(2rem, 5vw, 3.5rem)`). Mobile primero: probar a 360 px, sin scroll horizontal.
- HTML semantico (`header main nav section button label`): accesible y mas facil de estilar. Botones son `<button>`,
  links son `<a>`. Todo usable con teclado y con `:focus-visible` visible.
- Estados: `:hover`, `:active`, `:disabled`, cargando, vacio y error para cada cosa que se pueda tocar o pedir.
- Transiciones cortas (150-200 ms) solo en `transform`/`opacity`; `@media (prefers-reduced-motion: reduce)`.
- Imagenes: `width`/`height` puestos (no saltan al cargar), `loading="lazy"`, `alt` util; SVG para iconos y logos.

## Ver como quedo (sin abrir el navegador del usuario)
- Captura de pantalla sin ventana (usa un perfil aparte para no chocar con el Firefox abierto):
  `firefox --headless --no-remote --profile /tmp/ff-captura --window-size=1400,900 --screenshot /tmp/web.png URL`
  y otra con `--window-size=390,844` (celular). Muestrasela al usuario o, si tienes vision, revisala tu.
