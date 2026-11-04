# Interfaz (UI) en Godot 4.7

## Bases
- Todo lo de UI hereda de `Control`. HUD encima del juego: `CanvasLayer` (layer 1+) con Controls dentro.
- Ubicacion: anclas y presets: `set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)` (o PRESET_TOP_LEFT, PRESET_CENTER...).
- Contenedores acomodan solos: `VBoxContainer`, `HBoxContainer`, `GridContainer`, `MarginContainer`, `CenterContainer`, `PanelContainer`, `ScrollContainer`. Dentro de un contenedor NO muevas posiciones a mano: usa `size_flags_horizontal = Control.SIZE_EXPAND_FILL` y `custom_minimum_size`.
- Nodos: `Label`, `RichTextLabel` (bbcode_enabled), `Button`, `TextureButton`, `TextureRect`, `ProgressBar`, `HSlider`, `LineEdit`, `OptionButton`, `CheckBox`, `Panel`, `ColorRect`.

## Menu principal (por codigo)
```gdscript
extends Control
func _ready() -> void:
    set_anchors_and_offsets_preset(PRESET_FULL_RECT)
    var caja := VBoxContainer.new()
    caja.set_anchors_and_offsets_preset(PRESET_CENTER)
    caja.add_theme_constant_override("separation", 12)
    add_child(caja)
    var titulo := Label.new()
    titulo.text = "MI JUEGO"
    titulo.add_theme_font_size_override("font_size", 48)
    titulo.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    caja.add_child(titulo)
    for par in [["Jugar", _jugar], ["Salir", get_tree().quit]]:
        var b := Button.new()
        b.text = par[0]
        b.custom_minimum_size = Vector2(240, 48)
        b.pressed.connect(par[1])
        caja.add_child(b)
    caja.get_child(1).grab_focus()     # para jugar con teclado/mando

func _jugar() -> void:
    get_tree().change_scene_to_file("res://escenas/nivel_1.tscn")
```

## HUD que escucha al juego
```gdscript
extends CanvasLayer
@onready var vida: ProgressBar = %BarraVida
@onready var puntos: Label = %Puntos
func _ready() -> void:
    Juego.puntaje_cambio.connect(func(v: int) -> void: puntos.text = "Puntos: %d" % v)
func conectar_jugador(j: Jugador) -> void:
    vida.max_value = j.vida_max
    j.vida_cambio.connect(func(v: int) -> void: vida.value = v)
```

## Pausa
```gdscript
extends Control     # dentro de un CanvasLayer, oculto al inicio
func _ready() -> void:
    process_mode = Node.PROCESS_MODE_ALWAYS
    hide()
func _unhandled_input(event: InputEvent) -> void:
    if event.is_action_pressed("pausa"):
        get_tree().paused = not get_tree().paused
        visible = get_tree().paused
        get_viewport().set_input_as_handled()
```

## Estilo
- `Theme` (recurso .tres) aplicado al Control raiz: fuentes, colores, StyleBoxFlat para botones. Por nodo: `add_theme_color_override("font_color", Color.WHITE)`, `add_theme_stylebox_override("normal", stylebox)`.
- Fuente propia: `FontFile` cargado de .ttf (`load("res://assets/fuentes/x.ttf")`).
- UI que escala: project.godot `window/stretch/mode="canvas_items"`.
- Si un Control tapa clics del juego: `mouse_filter = Control.MOUSE_FILTER_IGNORE`.
