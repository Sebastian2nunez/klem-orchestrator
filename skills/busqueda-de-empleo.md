# Busqueda de empleo (Chile): CV que pase los filtros, adaptar a cada oferta, carta, LinkedIn y entrevistas

Para postular a trabajos: revisar o adaptar el CV, escribir la carta, preparar entrevistas, comparar ofertas.
Redactar correos y mensajes: redaccion. Proyectos de portafolio de datos: ciencia-de-datos.

## Antes de opinar: lee lo real
- El CV del usuario esta en sus carpetas: buscalo con buscar_mis_archivos ("cv", "curriculum", el nombre) y leelo con
  leer_mi_archivo (lee PDF, Word y .zip). Nunca le pidas que lo suba ni lo copie.
- Si hay una oferta, pide el texto o el enlace (leer_pagina) y trabaja contra ESA oferta, no contra "un puesto tipico".
- No inventes experiencia, cifras ni titulos. Si un logro no tiene numero, pregunta el numero o dejalo sin numero;
  nunca lo rellenes. Un reclutador que pregunta por un dato falso termina la entrevista.

## Filtros automaticos (ATS): lo que hace que un CV ni se lea
- El ATS lee el TEXTO del PDF, no lo que se ve. Comprobarlo: `pdftotext cv.pdf - | less`. Si faltan letras, el
  filtro tambien las pierde. Caso real: LaTeX con fuentes Type 3 perdia "fi" y "fl" ("Perl Profesional",
  "Certicaciones"). Arreglo en el preambulo: `\usepackage[T1]{fontenc}` + `\usepackage{lmodern}` (o
  `\input{glyphtounicode}` y `\pdfgentounicode=1` con pdflatex). Volver a compilar y volver a revisar con pdftotext.
- Una columna, titulos estandar (Experiencia, Educacion, Habilidades, Certificaciones, Idiomas), fechas en un formato
  (mm/aaaa). Nada importante dentro de tablas, cuadros de texto, encabezados/pies de pagina ni imagenes.
- Palabras clave: las de la oferta, escritas igual ("Power BI", no "PowerBI"; "SQL" y tambien el motor si lo piden:
  PostgreSQL, BigQuery). Ponerlas donde de verdad se usaron (en la experiencia), no una lista de relleno.
- Archivo: PDF con texto (no escaneado), nombre `Nombre_Apellido_Cargo.pdf`, 1 pagina con menos de ~5 anos de
  experiencia, 2 como maximo.

## Adaptar el CV a una oferta
1. Saca de la oferta: requisitos obligatorios, deseables, herramientas, tipo de trabajo (analisis, ingenieria, ML).
2. Cruza con el CV: que cumple (y donde se demuestra), que cumple pero no se ve, que falta de verdad.
3. Reescribe: titular y perfil (2-3 lineas) con el cargo de la oferta; reordena vinetas para que lo pedido vaya
   primero; habilidades en el orden de la oferta. Lo que falta, no se inventa: se nombra en la carta si hay algo
   cercano ("use X, que es equivalente a Y").
4. Entrega el cambio como diferencias concretas (antes -> despues) y, si es LaTeX/Word, el archivo listo.
- Vinetas: verbo de accion + que hiciste + con que + resultado medible. "Automatice el reporte semanal de ventas con
  Python y SQL: de 6 horas a 10 minutos". Evitar "responsable de", "apoyo en", "participe en".

## Carta de presentacion y mensajes a reclutadores
- Carta: 3 parrafos, menos de una pagina. (1) por que ESA empresa y cargo, con algo especifico de ellos; (2) 2-3
  pruebas de que puede hacer el trabajo, con numeros; (3) cierre con disponibilidad. Sin frases de plantilla ("me
  apasiona", "soy proactivo", "en el dinamico mundo de los datos").
- Mensaje en LinkedIn a un reclutador o alguien del equipo: 3-4 lineas, cargo exacto, un dato que lo haga relevante,
  una pregunta concreta. No pegar el CV en el mensaje.

## LinkedIn
- Titular = cargo objetivo + 2-3 herramientas ("Data Analyst | SQL, Python, Power BI"). "Acerca de" en primera
  persona, 4-6 lineas, con logros. Experiencia igual que el CV (mismas fechas). Activar "Open to work" (visible solo a
  reclutadores si esta trabajando). Enlaces a GitHub con proyectos que tengan README.

## Entrevistas
- Conductuales: metodo STAR (Situacion, Tarea, Accion, Resultado), respuestas de 1-2 minutos, con numero al final.
  Preparar 5-6 historias que sirvan para varias preguntas (conflicto, error, plazo, liderazgo, aprender algo rapido).
- Tecnicas de datos: SQL en vivo (joins, GROUP BY, funciones de ventana, NULL), estadistica basica (media vs mediana,
  p-valor, A/B test), caso de negocio (que metrica miro y por que), y explicar un proyecto propio de punta a punta.
  Para practicar: hacer de entrevistador, una pregunta a la vez, y corregir despues de cada respuesta.
- Siempre llevar 2-3 preguntas para ellos (equipo, como miden el exito del cargo, stack, proximos pasos).

## Chile: portales, sueldo y contrato
- Portales: LinkedIn, GetOnBoard (tecnologia y datos, muestra rango de sueldo), Laborum, Trabajando.com, Computrabajo,
  Bumeran; sector publico en empleospublicos.cl. Postular tambien directo en la pagina de la empresa.
- Sueldo: preguntar si es **liquido o bruto**. Del bruto se descuenta AFP (10% + comision de la AFP), salud (7% Fonasa
  o el plan de Isapre), seguro de cesantia (con contrato indefinido) e impuesto unico segun tramo. Los porcentajes y
  tramos cambian: sacarlos de sii.cl / spensiones.cl (investigar) y mostrar la cuenta con el monto real.
- Honorarios (boleta) vs contrato: a honorarios no hay vacaciones pagadas ni seguro de cesantia, y hay retencion de
  la boleta; para comparar dos ofertas, llevar las dos a liquido mensual y sumar beneficios.
- Rango de sueldo: mirar GetOnBoard y encuestas salariales del rubro (con fecha); dar un rango, no un numero.

## Seguimiento
- Ofrecer una planilla de postulaciones (empresa, cargo, fecha, enlace, version del CV, estado, proximo paso, fecha
  de seguimiento). Seguimiento por correo a los 7-10 dias si no hay respuesta.
