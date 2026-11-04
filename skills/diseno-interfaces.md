# Diseno de interfaces que no parecen hechas por una IA (web, apps, paneles, UI de juegos)

Leela antes de disenar o redisenar cualquier pantalla, pagina, logo de texto o panel. Lo que hace que "se note IA" no
es la falta de habilidad: es elegir siempre el PROMEDIO. Cada decision por defecto es razonable; juntas dan la cara
de mil productos iguales. Disenar es tomar decisiones que un promedio no tomaria, y sostenerlas.

## Lo que delata a una IA (no lo hagas salvo que tengas una razon escrita)
- Paletas de moda: crema + terracota/naranja quemado, degradado violeta->azul, negro + verde neon,
  "glassmorphism" (vidrio borroso), sombras suaves en todo.
- Tipografia: Inter/Geist/Poppins para todo + una serif italica "elegante" solo en el logo.
- Etiquetas en MAYUSCULAS CHICAS CON ESPACIADO sobre cada seccion ("MODELO EN LA TARJETA", "HOY", "SERVICIOS").
- Todo es una tarjeta: mismo borde de 1 px, mismo radio, mismo relleno, misma sombra, en grilla de 3 iguales.
- Botones todos del mismo tamano y peso; fila de iconos sueltos sin texto (el usuario adivina que hace cada uno).
- Hero centrado: titulo grande + subtitulo gris + dos botones + 3 tarjetas con icono, titulo y 2 lineas.
- Emojis como iconos; iconos de linea (Lucide) en todo, incluso donde una palabra se entiende mejor.
- Textos de relleno: "Potencia tu productividad", "Desbloquea", "Sin esfuerzo", "Todo en un solo lugar", "magia".
- Pantallas vacias que solo dicen "Sin datos" o quedan en blanco. Notas tecnicas crudas mostradas al usuario.
- Que el producto no tenga voz: una app llamada "Klem" con la seriedad de un banco.

## Proceso (en este orden; escribe las respuestas antes de tocar codigo)
1. **Quien y cuando**: quien lo usa, en que aparato, en que momento del dia, que quiere lograr en 5 segundos.
2. **Lo mas importante**: UNA cosa por pantalla que tiene que verse primero. Si todo es importante, nada lo es.
3. **Personalidad en 3 palabras** concretas y con tension (ej. "taller, nocturno, preciso"; "cuaderno, calido,
   desordenado a proposito"). Nunca "moderno, limpio, minimalista": eso es el promedio.
4. **Una referencia FUERA del software**: senaletica de metro, un manual de los 80, una revista, el HUD de un juego,
   un instrumento de audio, un ticket de feria, un mapa. Saca de ahi 2 o 3 rasgos (una tipografia, una forma de
   ordenar, un color raro). Copiar otra app da el mismo promedio.
5. **Una decision audaz** y sostenida en toda la interfaz: una tipografia con caracter, un color de acento
   inesperado, una reticula visible, todo alineado a la izquierda con asimetria, numeros enormes, bordes duros.
   Una sola: si son cinco, es ruido.
6. **Disena con contenido real** (los textos, numeros y nombres verdaderos, largos y cortos), nunca con lorem ipsum.
7. **Quita**: al terminar, saca 3 cosas (un borde, una sombra, una etiqueta, un color). Revisa con la lista final.

## Reglas de oficio
**Tipografia** (es el 80% de una interfaz)
- Maximo 2 familias. Busca una con caracter para titulos o para todo: IBM Plex, Space Grotesk, Manrope, Archivo,
  Fraunces, Recursive, JetBrains Mono, Atkinson Hyperlegible, Bricolage Grotesque... (Google Fonts o local).
- Escala con contraste FUERTE, no 14/15/16/18: por ejemplo 13 / 16 / 21 / 34 / 56. La jerarquia sale del tamano y
  del peso, no de poner cajas alrededor.
- Largo de linea 55-75 caracteres para leer; interlineado 1,4-1,6 en texto, 1,1-1,2 en titulos grandes.
- Numeros que se comparan o cambian (precios, VRAM, t/s): `font-variant-numeric: tabular-nums`.

**Color**
- Neutros con un tinte (no gris puro), 1 color de acento usado en menos del 10% de la pantalla: solo para la accion
  principal y lo que necesita atencion. Rojo/verde/amarillo solo con significado (error, listo, aviso).
- Contraste minimo 4,5:1 en texto (WCAG). El modo oscuro se disena aparte: fondo no negro puro, menos saturacion,
  sombras que no se ven -> separar con tonos.
- Todo en variables CSS (`--fondo`, `--texto`, `--suave`, `--acento`, `--borde`...) definidas una vez.

**Espacio y orden**
- Agrupa por cercania: lo relacionado junto, grupos separados por MAS espacio que el de adentro (ej. 8 adentro, 32
  entre grupos). Una escala de espacios (4, 8, 12, 16, 24, 32, 48, 64) y nada fuera de ella.
- Alinea a una reticula; los bordes de todo deben coincidir con algo. Una sola linea de alineacion a la izquierda
  ordena mas que 10 tarjetas.
- Densidad segun el uso: herramienta de trabajo diario = densa (como un editor o una planilla); pagina para
  convencer = aireada. Un panel tecnico no es una landing.
- No todo es tarjeta: usa listas con separadores, tablas, columnas, texto suelto bien alineado. Tarjeta solo para
  algo que se mueve, se elige o se abre como unidad.

**Componentes**
- Un solo boton primario por vista. Secundarios con menos peso; acciones raras dentro de un menu.
- Iconos con su palabra al lado, salvo los universales (cerrar, buscar, enviar, menu). Mismo tamano y grosor.
- Estados: vacio (que hacer ahora, con 1 accion y la voz del producto), cargando (esqueleto o progreso real),
  error (que paso y como seguir), exito. Disenalos; no los dejes para despues.
- Formularios: etiqueta arriba, ayuda corta debajo, error en rojo junto al campo, ancho segun lo esperado.
- Lo tecnico (logs, mediciones, ids) va escondido detras de "Detalles", en monoespaciada y mas chico.

**Movimiento**: 120-250 ms, ease-out al entrar, solo para explicar un cambio (aparece, se mueve, se confirma).
Respeta `prefers-reduced-motion`. Nada que rebote ni brille "porque si".

**Escritura (microcopy)**: verbos concretos ("Cargar modelo", no "Continuar"), frases cortas, la voz del producto
(si se llama "Klem", puede hablar como chileno y con humor). Cero frases de marketing vacias.

## Celular (revisar SIEMPRE a 360 px de ancho)
- Una columna; la accion principal abajo, al alcance del pulgar; areas tactiles de 44 px minimo.
- Nada de filas de iconos que se cortan por el borde: menos opciones visibles, el resto en un menu.
- Texto de 16 px minimo en los campos (si no, el iPhone hace zoom).

## UI de juegos
- Legible sobre cualquier fondo: contorno, sombra dura o panel; prueba sobre la escena mas clara y la mas oscura.
- Que pertenezca al mundo del juego (diegetica o con su misma direccion de arte): pixel art -> fuente bitmap y
  escalado entero (sin suavizado); nada de UI "de app" encima de un juego retro.
- Lo vital (vida, municion) en los bordes, grande y sin texto; el resto aparece solo cuando importa.
- Ver tambien godot-ui (como armarla en Godot) y diseno-de-juegos.

## Para imagenes y logos generados
Ver prompts-imagenes. En logos: forma simple que funcione en 16 px y en una sola tinta; pocas letras; evita el
"icono redondeado con degradado" de app generica.

## Lista final: si respondes "si" a alguna, todavia se nota IA
- Se parece a la app promedio de 2024 (crema/terracota, violeta, vidrio, Inter + serif italica)?
- Hay etiquetas en mayusculas espaciadas o todo esta dentro de tarjetas iguales?
- Hay mas de un boton que grita? Hay iconos sin texto que no son universales?
- Mirando 2 segundos, NO queda claro que es lo mas importante?
- Algun texto podria estar en cualquier otro producto?
- Esta en blanco o roto algun estado (vacio, cargando, error) o el ancho de 360 px?
- No puedes decir en una frase cual fue la decision audaz?
