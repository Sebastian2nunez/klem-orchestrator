# Como trabajar en un proyecto (leer siempre en tareas de varios pasos)

## Antes de tocar nada
1. `contexto_proyecto` en la carpeta del proyecto. Si hay NOTAS-IA.md, respetalo: son decisiones del usuario.
2. Lee los archivos que vas a cambiar y los que los usan (`buscar_texto` del nombre de la funcion/clase).
3. Si la tecnologia tiene skill (`ver_skill`), leela.
4. Si el pedido es grande, escribe un plan corto de pasos en el chat y haz el primero. Un paso = algo que se puede verificar.

## Al cambiar
- Cambios chicos con `editar_archivo`. `buscar` = texto exacto copiado de lo que leiste, con 2-3 lineas de contexto.
- Un archivo nuevo: `escribir_archivo`. No reescribas archivos enteros que ya existen.
- No cambies cosas que no te pidieron (formato, nombres, estilo). Respeta el estilo que ya tiene el codigo.
- No inventes funciones ni APIs. Si dudas si algo existe, buscalo en el codigo o en la documentacion (`leer_pagina_web`).

## Despues de cambiar
- Verifica SIEMPRE con `ejecutar_verificacion`: compila, corre los tests o el chequeo que corresponda (ver la skill de
  la tecnologia). Si no puedes verificar, dilo en el resumen.
- Si falla: lee el error completo, ve a la linea indicada, corrige y vuelve a verificar. Maximo 3 intentos por el
  mismo error; si sigue, explica al usuario que probaste y pide ayuda o consulta a otro modelo.
- Si rompiste algo y no sabes por que: `deshacer_cambio` (vuelve a antes de tu ultima edicion) o `git_restaurar`,
  y vuelve a intentarlo de otra forma.

## APIs y datos de afuera (precios, indicadores, clima, noticias...)
28-10, app de inversiones: el modelo invento la URL (api.mindicador.cl, no existe) y el formato ("resultado") de una
API, probo todo en modo demo y la app mostro la UF de ejemplo (34.000) como si fuera real (41.231). Para no repetirlo:
1. ANTES de escribir el cliente, llama a la API real con curl (tus comandos SI tienen internet) y mira la respuesta:
   `curl -s 'https://mindicador.cl/api/uf' | head -c 600`. Programa contra ESA respuesta, no contra lo que recuerdas.
   Si no conoces la URL, buscala (investigar) en la documentacion oficial.
2. Guarda un ejemplo real de la respuesta en el proyecto (tests/datos/ o un comentario) y prueba el parseo con el.
3. Prueba al menos una vez en modo REAL, no solo en demo/prueba, y compara un valor con la fuente ("la UF hoy es X").
4. Un respaldo (datos de ejemplo cuando falla la red) tiene que VERSE: rotulo "dato de ejemplo, sin conexion" y una
   linea en el log; nunca con el nombre de la fuente real. Si en modo real ves "demo", es un error: investigalo.

## Al terminar
- Resumen corto: que cambiaste, en que archivos, como lo verificaste, y que queda pendiente.
- Si aprendiste algo importante del proyecto (como se compila, estructura, decisiones), agregalo a NOTAS-IA.md
  (crealo si no existe, maximo ~40 lineas, solo lo que sirve para la proxima vez).

## Delegar
- `consultar_a_otro_modelo` con `trabajar=true` sirve para darle a otro modelo una parte acotada (un archivo, una
  funcion). Dale objetivo, archivos y criterios. Cuando vuelva, revisa sus cambios y compila tu.
- Sin `trabajar`, es solo una segunda opinion: pasale el codigo y el error en `contexto`.
