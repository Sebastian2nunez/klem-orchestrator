# GDScript 2.0 (Godot 4.7): el lenguaje bien usado

## Archivo tipico
```gdscript
class_name Jugador          # opcional: nombre global para tiparlo desde otros scripts
extends CharacterBody2D

signal vida_cambio(nueva: int)
signal murio

enum Estado { QUIETO, CORRIENDO, SALTANDO }

const VELOCIDAD := 220.0
@export var vida_max: int = 100
@export_range(0.0, 2000.0, 10.0) var fuerza_salto: float = 420.0
@export_group("Combate")
@export var dano: int = 10

var vida: int = vida_max
var estado: Estado = Estado.QUIETO
@onready var sprite: AnimatedSprite2D = $AnimatedSprite2D
@onready var hud := %HUD as Control      # % = nodo marcado "Access as Unique Name" en su escena

func _ready() -> void:
    vida = vida_max

func recibir_dano(cantidad: int) -> void:
    vida = clampi(vida - cantidad, 0, vida_max)
    vida_cambio.emit(vida)
    if vida == 0:
        murio.emit()
```

## Tipos
- Tipa todo: `var x: float`, `func f(a: int) -> String:`. `:=` infiere el tipo (`var v := Vector2.ZERO`).
- Arrays tipados: `var enemigos: Array[Enemigo] = []`. Diccionarios tipados: `var inv: Dictionary[String, int] = {}`.
- `int` y `float` no se mezclan solos en `:=`: `var t := 0.0` (float), `var n := 0` (int).
- Cast: `var j := cuerpo as Jugador` (null si no es). Comprobar: `if cuerpo is Jugador:`.
- StringName para nombres repetidos: `&"saltar"`. NodePath: `^"Hijo/Nieto"`.

## Ciclo de vida
- `_ready()`: el nodo y sus hijos ya estan en el arbol. `_enter_tree()` / `_exit_tree()`.
- `_process(delta)`: cada frame (visual, UI). `_physics_process(delta)`: paso fisico fijo (movimiento, fisica).
- `_input(event)` recibe todo; `_unhandled_input(event)` lo que la UI no consumio (usar este para el juego).

## Senales
```gdscript
boton.pressed.connect(_on_boton_pressed)
area.body_entered.connect(func(cuerpo: Node2D) -> void: print(cuerpo.name))
vida_cambio.connect(hud.actualizar_vida)
temporizador.timeout.connect(_disparar, CONNECT_ONE_SHOT)
```
- Desconectar: `senal.disconnect(callable)`. Comprobar: `senal.is_connected(callable)`.
- Pasar argumentos extra: `boton.pressed.connect(_elegir.bind(3))`.

## Esperas y tiempo
```gdscript
await get_tree().create_timer(1.5).timeout
await animacion.animation_finished
await get_tree().process_frame
var tw := create_tween()
tw.tween_property(self, "modulate:a", 0.0, 0.4)
tw.tween_callback(queue_free)
```

## Nodos
- `get_node("Ruta")` = `$Ruta`; unico en la escena: `%Nombre`. Si puede faltar: `get_node_or_null()`.
- Crear: `var b := BALA.instantiate()` con `const BALA := preload("res://escenas/bala.tscn")`; `add_child(b)` o `get_tree().current_scene.add_child(b)`.
- Grupos: `add_to_group("enemigos")`; `get_tree().get_nodes_in_group("enemigos")`; `get_tree().call_group("enemigos", "congelar")`.
- Borrar: `queue_free()` (nunca `free()` en medio de la fisica). Comprobar si sigue vivo: `is_instance_valid(n)`.
- Llamar al final del frame: `call_deferred("metodo")` o `set_deferred("propiedad", valor)` (necesario para cambiar colisiones dentro de una senal de fisica).

## Utilidades frecuentes
- Matematica: `lerp`, `lerpf`, `clamp/clampf/clampi`, `move_toward`, `wrapf`, `snappedf`, `randf_range`, `randi_range`, `deg_to_rad`.
- Vectores: `v.normalized()`, `v.length()`, `a.distance_to(b)`, `a.direction_to(b)`, `v.rotated(ang)`, `Vector2.from_angle(a)`.
- Strings: `"Vida: %d" % vida`, `"%s tiene %.1f" % [nombre, x]`, `str(x)`, `texto.split(",")`.
- Texto y depuracion: `print()`, `push_warning()`, `push_error()`, `assert(cond, "msg")`.

## Recursos como datos
```gdscript
class_name DatosArma extends Resource
@export var nombre: String
@export var dano: int = 5
@export var icono: Texture2D
```
Se crean como .tres o por codigo (`DatosArma.new()`). Son compartidos: si una instancia los modifica, usa `duplicate()`.

## Herramientas del lenguaje
- `match estado:` con `Estado.QUIETO:` etc. Lambdas `func(x): return x * 2`. `static func`. `@tool` hace que el script corra en el editor (no lo uses salvo que se pida).
- `super()` llama al padre. `set/get` en propiedades:
```gdscript
var vida: int = 100:
    set(valor):
        vida = clampi(valor, 0, vida_max)
        vida_cambio.emit(vida)
```

## Errores tipicos de modelos (evitalos)
- Usar `$Nodo` en una variable de clase sin `@onready` -> null.
- Olvidar `-> void` no rompe, pero tipar retorno ayuda a detectar errores.
- `Input.is_action_pressed("x")` con una accion que no existe en el Input Map -> error en consola. Definirlas (ver godot-arquitectura).
- Cambiar `monitoring`/`disabled` de colisiones dentro de `body_entered` -> usar `set_deferred`.
- Comparar floats con `==` -> usar `is_equal_approx(a, b)`.
- Indentacion: GDScript usa tabs o 4 espacios; NO mezclar en un mismo archivo (copia el estilo que ya tiene).
