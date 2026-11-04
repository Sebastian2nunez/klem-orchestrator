# Investigar bien en internet: buscar, contrastar fuentes, fechas, citar y no inventar

Para cualquier pregunta que necesite datos actuales o verificables (precios, versiones, noticias, leyes, comparar
productos, "que es mejor"). Leer antes de usar investigar / leer_pagina en algo que importe.

## Antes de buscar
- Reformula la pregunta en lo que realmente hay que averiguar y que respuesta serviria ("que alternativas a X tienen
  doblaje en espanol y funcionan en Linux", no "alternativas a X").
- Piensa 2-3 busquedas DISTINTAS, no la misma con sinonimos: una en espanol, una en ingles (casi todo lo tecnico esta
  en ingles), y una con el nombre exacto del producto/ley/version. En investigar van en `busquedas`, separadas por ;.
- Si la pregunta depende de la fecha (precios, versiones, "lo ultimo"), ten presente la fecha de hoy (va en el
  mensaje del sistema) y busca con el ano.

## Que fuentes valen
- Primero las primarias: pagina oficial, documentacion, repositorio, el organismo (sii.cl, cmfchile.cl, bcn.cl para
  leyes), el paper. Despues medios serios. Al final foros (Reddit, foros de la comunidad) para experiencias reales.
- Desconfiar de: paginas sin fecha, "top 10" de sitios que viven de afiliados, agregadores que copian a otros, textos
  generados en serie. Si dos fuentes dicen lo mismo con las mismas palabras, son UNA fuente.
- Para algo importante, dos fuentes independientes que coincidan. Si se contradicen, decirlo y explicar cual es mas
  confiable y por que.

## Leer, no solo mirar los titulos
- Los resultados de busqueda traen fragmentos: para datos concretos (precio, version, requisito) abre la pagina con
  leer_pagina y un `enfoque` ("precio en Chile", "requisitos de sistema", "fecha de lanzamiento").
- Fijate en la fecha de la pagina y de la informacion. Un dato de hace 2 anos sobre algo que cambia rapido no sirve
  sin decirlo.

## Responder
- Primero la respuesta directa (1-3 lineas), despues el detalle.
- Cada dato con su fuente [1], [2] y la lista de fuentes al final (titulo + enlace). Solo enlaces que de verdad
  leiste o que salieron en la busqueda: NUNCA inventar una URL ni un titulo.
- Separar lo encontrado de lo que deduces ("no lo dice ninguna fuente, pero por X probablemente...").
- Si no se encontro, decirlo: "no encontre informacion confiable sobre X" es mejor que rellenar. Proponer donde
  mirar o que buscar despues.
- Para comparar opciones: tabla (opcion | lo bueno | lo malo | precio | fuente) y una recomendacion para el caso del
  usuario, no "depende".

## Herramientas en Klem
- `investigar(pregunta, busquedas)`: busca, lee varias paginas y devuelve parrafos con fuentes numeradas. Una
  llamada bien hecha vale mas que cinco seguidas con la misma busqueda.
- `leer_pagina(url, enfoque)`: para una pagina concreta.
- Si una herramienta falla o no trae nada, no inventes el resultado: prueba otra busqueda o dilo.
- Llama a la herramienta en el formato de llamada (no escribas el JSON como texto) y no anuncies "voy a buscar"
  sin buscar.
