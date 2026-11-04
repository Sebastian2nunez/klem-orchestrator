# Godot 4.7.2: indice y reglas base (leer siempre que el proyecto tenga project.godot)

El motor es Godot 4.7.2 con GDScript 2.0. NO uses sintaxis ni clases de Godot 3.

## Que skill leer segun la tarea
- godot-gdscript: el lenguaje (tipos, senales, await, export, recursos, errores tipicos). Leela siempre antes de escribir codigo.
- godot-arquitectura: estructura del proyecto, autoloads, cambio de escenas, guardado, maquina de estados.
- godot-escenas: como escribir .tscn, .tres y project.godot a mano sin romperlos (o crear nodos por codigo).
- godot-pruebas: como verificar sin abrir el editor (headless, correr N frames, tests).
- godot-2d / godot-3d / godot-ui: segun el tipo de juego.
- godot-niveles: diseno de niveles (medidas de salto, ritmo, mapas de texto y su cargador). Leela para cualquier nivel.
- godot-vr: OpenXR, controles, locomocion, agarrar, balancearse (Quest por PC).
- Duda sobre una clase o funcion: herramienta doc_godot("Clase") o doc_godot("Clase.metodo") (documentacion oficial de esta version, sin internet). Si no esta disponible, leer_pagina_web de docs.godotengine.org/en/stable.

## Godot 4, no Godot 3
- `@onready var`, `@export var` (no `onready` / `export`). `await algo` (no `yield`).
- Senales: `boton.pressed.connect(_on_pressed)`; emitir: `golpeado.emit(10)` (no `connect("pressed", self, ...)` ni `emit_signal` con strings).
- Clases: `CharacterBody2D/3D` (no KinematicBody), `Node3D` (no Spatial), `MeshInstance3D`, `CollisionShape3D`, `TileMapLayer` (no TileMap, deprecado), `Sprite2D`, `AnimatedSprite2D`.
- `velocity` es propiedad del CharacterBody y `move_and_slide()` va sin argumentos.
- `instantiate()` (no `instance()`), `deg_to_rad()`, `PackedStringArray`, `queue_free()`, `get_tree().change_scene_to_file()`.
- No inventes metodos: si dudas, doc_godot.

## Archivos
- Los .gd se editan normal. Los .tscn/.tres/project.godot son texto pero delicados: lee godot-escenas antes de tocarlos.
- No toques `.godot/` (cache) ni los archivos `.uid` / `.import` (los genera Godot).

## Verificar (ver godot-pruebas)
- Comando: `godot` (o `godot4`; con Flatpak: `flatpak run org.godotengine.Godot`)
- Importar (primera vez o assets nuevos): `godot --headless --path . --import`
- Carga sin errores: `godot --headless --path . --quit`
- Correr 300 frames (atrapa errores en _ready/_process): `godot --headless --path . --quit-after 300`
- **En Linux** (contexto_proyecto dice "Sistema: Linux"): el comando es simplemente `godot`, ej `godot --headless --path . --quit`. Rutas con / y comandos de bash.
- Cualquier `SCRIPT ERROR`, `Parse Error` o `ERROR:` en la salida hay que corregirlo. Un paso no esta listo hasta que no haya errores.
- Lee la salida en el momento (no la guardes en .log ni leas logs viejos), arregla el PRIMER error y vuelve a correr. Si un error se repite 2 veces, lee 'Leer los errores' en godot-pruebas antes de intentar otra vez.
