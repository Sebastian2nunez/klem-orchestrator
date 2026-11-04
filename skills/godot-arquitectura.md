# Arquitectura de un juego en Godot 4.7

## Estructura de carpetas
```
project.godot
escenas/      main.tscn, jugador.tscn, enemigo.tscn, nivel_1.tscn, ui/hud.tscn, ui/menu.tscn
scripts/      jugador.gd, enemigo.gd, autoload/juego.gd ...
recursos/     datos (.tres), temas de UI
assets/       sprites/, modelos/, audio/, fuentes/
pruebas/      test_*.gd (ver godot-pruebas)
```
Una escena = una cosa reutilizable (jugador, enemigo, bala, nivel, menu). El nivel instancia jugador y enemigos.

## Composicion
- Cada escena con un nodo raiz que la representa (CharacterBody2D para el jugador, Node2D para un nivel, Control para menus).
- Comportamientos reutilizables como nodos hijos con su script (`Salud`, `Hitbox`, `Hurtbox`) en vez de herencia profunda.
- Comunicacion: hacia abajo llamando metodos (`$Arma.disparar()`), hacia arriba con senales (`murio.emit()`), entre lejanos con un autoload o grupos.

## Autoload (singleton global)
En project.godot:
```
[autoload]
Juego="*res://scripts/autoload/juego.gd"
```
```gdscript
# scripts/autoload/juego.gd
extends Node
signal puntaje_cambio(valor: int)
var puntaje := 0:
    set(v):
        puntaje = v
        puntaje_cambio.emit(v)

func _ready() -> void:
    _crear_controles()

func _crear_controles() -> void:
    # Definir el Input Map por codigo: mas facil y seguro que escribirlo en project.godot
    var teclas := {
        "izquierda": [KEY_A, KEY_LEFT], "derecha": [KEY_D, KEY_RIGHT],
        "arriba": [KEY_W, KEY_UP], "abajo": [KEY_S, KEY_DOWN],
        "saltar": [KEY_SPACE], "accion": [KEY_E], "pausa": [KEY_ESCAPE],
    }
    for accion in teclas:
        if not InputMap.has_action(accion):
            InputMap.add_action(accion)
        for tecla in teclas[accion]:
            var ev := InputEventKey.new()
            ev.physical_keycode = tecla
            InputMap.action_add_event(accion, ev)
    # mouse: InputEventMouseButton con button_index = MOUSE_BUTTON_LEFT
    # mando: InputEventJoypadButton (button_index = JOY_BUTTON_A) / InputEventJoypadMotion (axis = JOY_AXIS_LEFT_X, axis_value = -1.0)
```
Desde cualquier script: `Juego.puntaje += 10`.

## Cambiar de escena
- `get_tree().change_scene_to_file("res://escenas/nivel_2.tscn")` (o `change_scene_to_packed(precargada)`).
- Datos que sobreviven al cambio: en un autoload.
- Transicion: un autoload con CanvasLayer + ColorRect, tween de opacidad, cambiar escena, tween de vuelta.

## Pausa
- `get_tree().paused = true`. El menu de pausa debe tener `process_mode = Node.PROCESS_MODE_ALWAYS` (o WHEN_PAUSED).

## Guardar y cargar
```gdscript
const RUTA := "user://partida.json"   # user:// = %APPDATA%\Godot\app_userdata\<proyecto>
func guardar(datos: Dictionary) -> void:
    var f := FileAccess.open(RUTA, FileAccess.WRITE)
    f.store_string(JSON.stringify(datos))
func cargar() -> Dictionary:
    if not FileAccess.file_exists(RUTA):
        return {}
    var d = JSON.parse_string(FileAccess.get_file_as_string(RUTA))
    return d if d is Dictionary else {}
```
Opciones de usuario: `ConfigFile` (`set_value("audio","volumen",0.8)`, `save("user://opciones.cfg")`).
Ojo: JSON convierte numeros a float y Vector2 a texto: guarda x/y por separado.

## Maquina de estados simple
```gdscript
enum Estado { QUIETO, MOVIENDO, ATACANDO, MUERTO }
var estado := Estado.QUIETO
func _physics_process(delta: float) -> void:
    match estado:
        Estado.QUIETO: _quieto(delta)
        Estado.MOVIENDO: _mover(delta)
        Estado.ATACANDO: pass
func cambiar(nuevo: Estado) -> void:
    if nuevo == estado: return
    estado = nuevo
    # entrar al estado: animacion, sonido...
```
Para IA con muchos estados: un nodo por estado bajo un nodo `MaquinaEstados`.

## Audio
- `AudioStreamPlayer` (musica/UI), `AudioStreamPlayer2D/3D` (posicional). Buses en `default_bus_layout.tres` (Master, Musica, Efectos). Volumen: `AudioServer.set_bus_volume_db(AudioServer.get_bus_index("Musica"), linear_to_db(0.5))`.
- Sonido corto que no debe cortarse al borrar el nodo: crearlo en el nivel, no en la bala.

## Numeros aleatorios y tiempo
- `randomize()` ya no hace falta (Godot 4 inicia aleatorio). Semilla fija: `seed(123)`.
- Temporizadores: nodo `Timer` (`one_shot`, `wait_time`, senal `timeout`) o `get_tree().create_timer()`.
