# Juegos 2D en Godot 4.7

## Jugador de plataformas (CharacterBody2D)
```gdscript
extends CharacterBody2D
const VEL := 220.0
const SALTO := -420.0
const ACEL := 1600.0
const FRICCION := 1800.0
var gravedad: float = ProjectSettings.get_setting("physics/2d/default_gravity")
var coyote := 0.0           # salto un instante despues de dejar el borde
var buffer_salto := 0.0     # salto si se aprieta justo antes de tocar el suelo
@onready var anim: AnimatedSprite2D = $AnimatedSprite2D

func _physics_process(delta: float) -> void:
    if not is_on_floor():
        velocity.y += gravedad * delta
        coyote -= delta
    else:
        coyote = 0.1
    buffer_salto -= delta
    if Input.is_action_just_pressed("saltar"):
        buffer_salto = 0.12
    if buffer_salto > 0.0 and coyote > 0.0:
        velocity.y = SALTO
        buffer_salto = 0.0
        coyote = 0.0
    if Input.is_action_just_released("saltar") and velocity.y < 0.0:
        velocity.y *= 0.5      # salto variable
    var dir := Input.get_axis("izquierda", "derecha")
    if dir != 0.0:
        velocity.x = move_toward(velocity.x, dir * VEL, ACEL * delta)
        anim.flip_h = dir < 0.0
    else:
        velocity.x = move_toward(velocity.x, 0.0, FRICCION * delta)
    move_and_slide()
    if not is_on_floor():
        anim.play("saltar")
    elif absf(velocity.x) > 10.0:
        anim.play("correr")
    else:
        anim.play("quieto")
```
Vista desde arriba: `velocity = Input.get_vector("izquierda", "derecha", "arriba", "abajo") * VEL` y `move_and_slide()`; sin gravedad (`motion_mode = MOTION_MODE_FLOATING`).

## Colisiones
- Cuerpos: `StaticBody2D` (suelo, paredes), `CharacterBody2D` (jugador, enemigos), `RigidBody2D` (cajas fisicas), `Area2D` (detectar: monedas, dano, zonas). Cada uno necesita un `CollisionShape2D` o `CollisionPolygon2D` hijo.
- Capas: `collision_layer` = en que capa ESTOY, `collision_mask` = que capas DETECTO. Por codigo: `set_collision_layer_value(2, true)`. Convencion sugerida: 1 mundo, 2 jugador, 3 enemigos, 4 items, 5 balas del jugador, 6 balas enemigas. Anotala en NOTAS-IA.md.
- Area2D: senales `body_entered(body)`, `area_entered(area)`. Hitbox/hurtbox = Area2D en capas propias.
- Despues de `move_and_slide()`: `get_slide_collision_count()` / `get_slide_collision(i).get_collider()`.

## Mundo
- `TileMapLayer` (Godot 4.3+; TileMap esta deprecado): un nodo por capa (suelo, decoracion). Necesita un `TileSet` (recurso con la textura, tamano de celda y colisiones). Colocar por codigo: `capa.set_cell(Vector2i(x, y), source_id, Vector2i(atlas_x, atlas_y))`. Coordenadas: `capa.local_to_map(pos)` / `map_to_local(celda)`.
- Sin tileset todavia: suelo con StaticBody2D + CollisionShape2D + ColorRect/Polygon2D del mismo tamano.
- Parallax: `Parallax2D` (4.3+) con `scroll_scale`.
- Camara: `Camera2D` hija del jugador; `position_smoothing_enabled`, `limit_left/right/top/bottom` para no salir del nivel. Sacudida: mover `offset` aleatorio unos frames.

## Sprites y animacion
- `Sprite2D` (una imagen; `hframes/vframes/frame` para hojas de sprites).
- `AnimatedSprite2D` con `SpriteFrames`. Crear por codigo:
```gdscript
var sf := SpriteFrames.new()
sf.add_animation("correr")
sf.set_animation_speed("correr", 10)
for i in 6:
    var at := AtlasTexture.new()
    at.atlas = preload("res://assets/sprites/jugador.png")
    at.region = Rect2(i * 32, 32, 32, 32)
    sf.add_frame("correr", at)
$AnimatedSprite2D.sprite_frames = sf
```
- `AnimationPlayer` para animar cualquier propiedad (posicion, color, hitbox activa). Efectos simples: Tween.
- Particulas: `GPUParticles2D` (o `CPUParticles2D` para pocas). `one_shot = true` + `emitting = true` para una explosion.

## Disparos y enemigos
```gdscript
const BALA := preload("res://escenas/bala.tscn")
func disparar(direccion: Vector2) -> void:
    var b := BALA.instantiate()
    b.global_position = $Boca.global_position
    b.direccion = direccion
    get_tree().current_scene.add_child(b)   # no como hijo del jugador (se moveria con el)
```
- Enemigo que persigue: `velocity = global_position.direction_to(jugador.global_position) * VEL`. Con obstaculos: `NavigationRegion2D` + `NavigationAgent2D` (`target_position`, `get_next_path_position()`).
- Buscar al jugador: grupo "jugador" (`get_tree().get_first_node_in_group("jugador")`).

## Sprites y arte
- Para personajes, enemigos, objetos o fondos usa la herramienta crear_sprites (los guarda en assets/sprites/<nombre>/ con fondo transparente, hoja y SpriteFrames .tres). No dibujes sprites a mano con codigo salvo formas simples de prueba.
- Personaje con animaciones: poses "idle, walking, jumping, shooting, hurt". Usa el mismo tamano para todos los personajes del juego (ej 64 o 128).
- Pixel art: pixel_art=true y en los nodos texture_filter = TEXTURE_FILTER_NEAREST (o en Project Settings > Rendering > Textures > Default Texture Filter = Nearest).
- AnimatedSprite2D: sprite_frames = load("res://assets/sprites/<nombre>/<nombre>_frames.tres"); luego $AnimatedSprite2D.play("walking").
