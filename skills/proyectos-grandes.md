# Proyectos grandes: plan + autopiloto

Cuando el pedido es grande (un juego, una app, un mod completo, muchas pantallas o sistemas), NO lo hagas todo en
el chat: el contexto se llena y el modelo empieza a olvidar. La memoria vive en archivos:
- PLAN.md (lo maneja crear_plan / ver_plan): las tareas y su estado.
- NOTAS-IA.md: decisiones, estructura, como compilar. Cada tarea lo lee y lo actualiza (agregar_nota).

## Pasos
1. Entiende el pedido. Si falta algo importante (motor, plataforma, alcance), pregunta 1-3 cosas concretas.
2. contexto_proyecto en la carpeta (si es un proyecto nuevo, en la carpeta donde ira).
3. Anota en NOTAS-IA.md las decisiones base: tecnologia, estructura de carpetas, convenciones, comando de verificacion.
4. crear_plan con tareas que cumplan TODO esto:
   - Chicas: algo que una persona haria en 15-60 minutos. Mejor 30 tareas chicas que 8 enormes.
   - Concretas: "Crear player.gd con movimiento WASD y salto" y no "Hacer el jugador".
   - En orden: cada una usa solo lo que hicieron las anteriores. La 1 suele ser el esqueleto del proyecto.
   - Verificables: " | verificar: comando" que falle si algo esta mal (compilar, tests, godot --headless --quit).
     Usa el mismo comando en todas si sirve. Sin verificacion solo si no hay forma (textos, assets).
   - Sin tareas que requieran al usuario (probar en VR, poner claves, comprar assets): esas van al final del
     resumen como "para el usuario", no en el plan.
   - Detalle en lineas con sangria: archivos a crear, funciones, criterios de "listo".
   - Tareas de DISENO (niveles, jefes, enemigos, balance, historia): empiezan con "[diseño]" y las hace el arquitecto
     (Bonsai, mejor disenador); las de codigo las haces tu. Van ANTES del codigo que las usa. El arquitecto escribe en
     DISENO.md y en archivos de datos (ej niveles/nivel1.txt, ver skill godot-niveles), no programa.
     Ej: "4. [diseño] Disenar nivel 1: ritmo por zonas en DISENO.md y mapa en niveles/nivel1.txt | verificar: <test de mapas>"
5. Cuando el usuario apruebe, dile que puede pedir "ejecuta el plan" (o hazlo si ya lo pidio): ejecutar_plan.
6. Seguimiento: estado_autopiloto / ver_plan. Si una tarea quedo [!] fallida: lee su nota, arregla tu en el chat o
   divide la tarea (marcar_tarea ... saltada y agrega tareas nuevas con un plan actualizado), luego vuelve a ejecutar.

## Ejemplo de tareas (Godot)
1. Crear proyecto base: project.godot, escena main.tscn con Node3D raiz y main.gd vacio | verificar: godot --headless --path . --quit
   Carpetas: scenes/, scripts/, assets/. Anotar en NOTAS-IA.md la estructura.
2. Jugador: scripts/player.gd (CharacterBody3D) con movimiento y gravedad | verificar: godot --headless --path . --quit
3. ...

## Ritmo
- Cada tarea termina con un commit de git: si algo salio mal, se puede volver atras tarea por tarea.
- El autopiloto para solo si 3 tareas seguidas fallan. Mejor revisar a mitad de camino (max_tareas=5 la primera vez).
