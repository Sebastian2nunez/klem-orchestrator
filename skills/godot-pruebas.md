# Verificar un proyecto Godot sin abrir el editor

GODOT = `godot`  (o `godot4`; en Linux la salida ya va a la terminal)

## Niveles de verificacion (de rapido a completo)
1. Importar assets nuevos: `GODOT --headless --path . --import`
2. Que cargue (parse de todos los scripts de la escena principal + autoloads): `GODOT --headless --path . --quit`
3. Que corra: `GODOT --headless --path . --quit-after 300` (300 frames: atrapa errores de _ready, _process, colisiones)
4. Revisar un solo script: `GODOT --headless --path . --check-only --script res://scripts/jugador.gd`
5. Pruebas propias (abajo).
Leer la salida: `SCRIPT ERROR`, `Parse Error`, `ERROR:`, `Invalid call`, `null instance` = hay que arreglar. `WARNING:` revisar.

## Leer los errores (y no quedarse en loop)
1. **Siempre salida NUEVA.** Corre Godot y lee lo que imprime en ese momento. NO guardes la salida en .log ni leas
   los .log del proyecto (full_run.log, godot_run.log...): son de corridas anteriores y te hacen perseguir errores que
   ya arreglaste. Para acortar la salida: `... --quit 2>&1 | Select-Object -First 60` (eso no pide permiso).
2. **Arregla el PRIMER error y vuelve a correr.** Godot reporta en cascada: un .tscn roto hace fallar el `preload`
   del script que lo usa, y eso produce varios errores mas. Los de abajo desaparecen solos.
3. **Confirma el archivo y la linea** que nombra el error: leelo (leer_archivo) antes de cambiar nada.
4. **Si el mismo error sale 2 veces, cambia de estrategia**, no repitas el mismo arreglo:
   - comprueba que la salida es nueva (punto 1);
   - reescribe el archivo completo desde la plantilla de godot-escenas en vez de parcharlo;
   - o crea esos nodos por codigo en _ready (godot-escenas, "Escena minima + nodos por codigo");
   - si sigue, anota lo probado con agregar_nota y avisa al usuario con el error exacto.
5. **Escenas de prueba** (`_test.tscn`, `_min.tscn`): Godot tambien las revisa. Si estan rotas, ensucian la salida.
   Arreglalas o pidele al usuario que las borre (tu no borras archivos).

### Que significa cada error
| Mensaje de Godot | Causa | Arreglo |
|---|---|---|
| `Condition "!int_resources.has(id)"` + `Parse Error: Invalid parameter [Resource file X.tscn:N]` | En la linea N de X.tscn se usa `SubResource("id")` que no existe o esta definido DESPUES de ese [node] | Todos los `[sub_resource]` antes del primer `[node]`; el id identico en la definicion y en el uso |
| `Could not preload resource file "res://X"` | X tiene su propio error o la ruta esta mal | Arregla X primero (lee su error mas arriba en la salida) |
| `Cannot infer the type of "v" ...` / `"Y" is a constant but does not contain a type` | Consecuencia de un preload que fallo | Nada: se va al arreglar el preload |
| `Failed to load script ... "Parse error"` | Consecuencia de un error de sintaxis del script | Busca el `SCRIPT ERROR` de ese script |
| `Unknown tag 'ext_resource'` | Formato .tscn roto: falta `[gd_scene format=3]` arriba o hay ext/sub_resource despues de un [node] | Reescribe con el orden: cabecera, ext_resource, sub_resource, node, connection |
| `Node not found: "A/B"` | `$A/B` o `get_node` no coincide con los name= y parent= de la escena | Copia la ruta exacta del .tscn, o usa `%Nombre` con unique_name_in_owner |
| `Identifier "x" not declared in the current scope` | Tipeo, variable sin declarar o autoload no registrado | Declarala; autoloads van en [autoload] de project.godot |
| `Invalid call/access ... on a null instance` | Error al correr: el nodo no existia en ese momento | `@onready`, revisar la ruta del nodo, o esperar a `_ready` |

La herramienta de comandos agrega sola un bloque **[Pistas para leer esta salida]** cuando ve errores de Godot
(primer error, que significa, y si la escena nombrada esta bien ahora). Leelo antes de decidir que arreglar.

## Prueba automatica (sin librerias)
```gdscript
# pruebas/test_jugador.gd   -> correr: GODOT --headless --path . --script res://pruebas/test_jugador.gd
extends SceneTree

var fallas := 0

func _initialize() -> void:   # se llama cuando el arbol ya corre
    var escena: PackedScene = load("res://escenas/jugador.tscn")
    var j = escena.instantiate()
    root.add_child(j)
    await process_frame
    j.recibir_dano(30)
    comprobar(j.vida == 70, "recibir_dano resta vida")
    j.recibir_dano(500)
    comprobar(j.vida == 0, "la vida no baja de 0")
    print("PRUEBAS: %s" % ("OK" if fallas == 0 else "%d FALLAS" % fallas))
    quit(1 if fallas else 0)

func comprobar(cond: bool, nombre: String) -> void:
    if cond:
        print("  ok  ", nombre)
    else:
        fallas += 1
        printerr("  FALLA  ", nombre)
```
- Logica pura (inventario, danio, puntaje, guardado) se prueba asi muy bien.
- Movimiento/fisica: simular frames con `await physics_frame` varias veces y revisar posiciones aproximadas (`is_equal_approx`, rangos), no valores exactos.
- Los autoloads NO se cargan con --script: si la prueba los necesita, instancialos a mano o prueba con la escena principal.
- Si el proyecto usa GUT (addons/gut), usa su comando: `GODOT --headless --path . -s addons/gut/gut_cmdln.gd -gexit`.

## Lo que NO se puede verificar solo
Que se vea bien, que se sienta bien, que funcione en VR. Termina diciendo al usuario que probar en el juego y como (que tecla, que deberia ver).
