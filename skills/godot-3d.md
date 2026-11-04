# Juegos 3D en Godot 4.7

## Jugador en primera persona
```gdscript
extends CharacterBody3D
const VEL := 5.0
const SALTO := 4.5
const SENS := 0.0025
var gravedad: float = ProjectSettings.get_setting("physics/3d/default_gravity")
@onready var cabeza: Node3D = $Cabeza          # Node3D a la altura de los ojos, con Camera3D hija

func _ready() -> void:
    Input.mouse_mode = Input.MOUSE_MODE_CAPTURED

func _unhandled_input(event: InputEvent) -> void:
    if event is InputEventMouseMotion and Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
        rotate_y(-event.relative.x * SENS)
        cabeza.rotate_x(-event.relative.y * SENS)
        cabeza.rotation.x = clampf(cabeza.rotation.x, deg_to_rad(-89), deg_to_rad(89))
    if event.is_action_pressed("pausa"):
        Input.mouse_mode = Input.MOUSE_MODE_VISIBLE

func _physics_process(delta: float) -> void:
    if not is_on_floor():
        velocity.y -= gravedad * delta
    if Input.is_action_just_pressed("saltar") and is_on_floor():
        velocity.y = SALTO
    var entrada := Input.get_vector("izquierda", "derecha", "arriba", "abajo")
    var dir := (transform.basis * Vector3(entrada.x, 0, entrada.y)).normalized()
    velocity.x = move_toward(velocity.x, dir.x * VEL, VEL * 10 * delta)
    velocity.z = move_toward(velocity.z, dir.z * VEL, VEL * 10 * delta)
    move_and_slide()
```
Tercera persona: `SpringArm3D` (evita que la camara atraviese paredes) con `Camera3D` hija, rotando el SpringArm con el mouse; el cuerpo mira hacia donde camina: `modelo.look_at(global_position + dir)` o interpolar `rotation.y` con `lerp_angle`.

## Escena y prototipos
- Forma rapida de nivel: nodos CSG (`CSGBox3D`, `CSGCylinder3D`, `CSGCombiner3D`) con `use_collision = true`. Luego reemplazar por modelos.
- O `MeshInstance3D` (BoxMesh, PlaneMesh, CapsuleMesh) + `StaticBody3D` + `CollisionShape3D` (BoxShape3D...).
- Modelos importados (.glb/.gltf, recomendado glTF): se instancian como escenas. Colisiones: en el import o figuras simples a mano.
- Materiales: `StandardMaterial3D` (`albedo_color`, `albedo_texture`, `roughness`, `metallic`, `emission_enabled`).

## Luz y ambiente
- `DirectionalLight3D` (sol, `shadow_enabled = true`) + `WorldEnvironment` con `Environment` (cielo `ProceduralSkyMaterial`, `tonemap_mode = TONE_MAPPER_FILMIC` o ACES, glow suave).
- Interiores: `OmniLight3D`/`SpotLight3D`. Iluminacion global: `LightmapGI` (horneada, la mas barata) o SDFGI/VoxelGI (caras).
- Rendimiento: pocas luces con sombra, `visibility_range` en objetos lejanos, `MultiMeshInstance3D` para muchos objetos iguales (pasto, rocas), oclusion con `OccluderInstance3D`.

## Fisica y consultas
- Rayo (disparos, mirar que hay delante):
```gdscript
var espacio := get_world_3d().direct_space_state
var q := PhysicsRayQueryParameters3D.create(origen, origen + direccion * 100.0)
q.exclude = [get_rid()]
var hit := espacio.intersect_ray(q)
if hit:
    print(hit.collider, hit.position, hit.normal)
```
- O nodo `RayCast3D` (`is_colliding()`, `get_collider()`, `get_collision_point()`), `force_raycast_update()` si se movio en el mismo frame.
- `RigidBody3D`: `apply_central_impulse(v)`, `linear_velocity`, `freeze = true` para sostenerlo. `Area3D` para zonas.
- Capas igual que en 2D (`collision_layer` / `collision_mask`).

## Enemigos con navegacion
- `NavigationRegion3D` con `NavigationMesh` cubriendo el nivel; hornear: `region.bake_navigation_mesh()` (o en el editor).
- Enemigo:
```gdscript
@onready var agente: NavigationAgent3D = $NavigationAgent3D
func _physics_process(delta: float) -> void:
    agente.target_position = jugador.global_position
    if agente.is_navigation_finished():
        return
    var siguiente := agente.get_next_path_position()
    velocity = global_position.direction_to(siguiente) * VEL
    move_and_slide()
```
- Esperar un frame en _ready antes de pedir rutas (el mapa de navegacion se sincroniza al primer frame fisico).

## Animacion 3D
- Modelos con animaciones: `AnimationPlayer` del glTF; mezclas con `AnimationTree` (BlendSpace1D para quieto/caminar/correr con parametro velocidad: `arbol.set("parameters/movimiento/blend_position", vel)`).
