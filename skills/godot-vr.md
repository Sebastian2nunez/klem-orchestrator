# VR en Godot 4.7 con OpenXR (Quest por PC: Virtual Desktop / Link / SteamVR)

El usuario juega con un Quest conectado al PC (ALVR, WiVRn o SteamVR): el juego corre en el PC (Linux) y usa OpenXR.
No hace falta exportar a Android. Las pruebas en el visor las hace el usuario; tu verificas que cargue y corra
headless. Por eso TODO juego VR debe tener MODO ESCRITORIO de respaldo (si no hay visor, camara normal) para que
las pruebas headless no fallen y se pueda probar logica sin el visor.

## project.godot
```
[xr]
openxr/enabled=true
shaders/enabled=true

[rendering]
renderer/rendering_method="forward_plus"
anti_aliasing/quality/msaa_3d=2
```
- MSAA 2x/4x si; NO TAA ni FSR temporal (en VR se ve borroso). Evitar SSR, SSAO pesado, SDFGI, volumetricos.
- Fisica al ritmo del visor (ver arranque).

## Escena base (XR)
```
Mundo (Node3D)
├─ Jugador (CharacterBody3D)          <- se mueve por el mundo y colisiona
│  ├─ CollisionShape3D (CapsuleShape3D, radio 0.25, alto 1.7)
│  └─ XROrigin3D                      <- el "piso" del espacio del jugador
│     ├─ XRCamera3D                   <- la cabeza (la mueve el visor)
│     ├─ ManoIzq (XRController3D, tracker = &"left_hand", pose = &"aim")
│     │  └─ modelo de mano / Area3D para agarrar
│     └─ ManoDer (XRController3D, tracker = &"right_hand", pose = &"aim")
├─ DirectionalLight3D, WorldEnvironment
└─ Nivel ...
```
Poses: `&"aim"` (apunta hacia adelante desde la mano: rayos, disparar), `&"grip"` (centro del agarre: sostener objetos). Puedes usar dos XRController3D por mano si necesitas ambas.

## Arranque con respaldo a escritorio
```gdscript
extends Node3D
var xr: XRInterface
func _ready() -> void:
    xr = XRServer.find_interface("OpenXR")
    if xr and xr.is_initialized():
        get_viewport().use_xr = true
        DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_DISABLED)   # el visor marca el ritmo
        if xr is OpenXRInterface:
            var hz: float = xr.display_refresh_rate
            if hz > 0.0:
                Engine.physics_ticks_per_second = int(hz)                     # fisica sin tirones
        print("VR activo")
    else:
        print("Sin visor: modo escritorio")
        $Jugador/XROrigin3D/XRCamera3D.current = true   # o activar una camara/controles de escritorio
```

## Controles (mapa de acciones por defecto de Godot)
En XRController3D:
- Senales: `button_pressed(nombre)`, `button_released(nombre)`, `input_float_changed(nombre, valor)`, `input_vector2_changed(nombre, valor)`.
- Lectura directa: `get_float(&"trigger")`, `get_float(&"grip")`, `get_vector2(&"primary")` (joystick), `is_button_pressed(&"ax_button")`.
- Nombres habituales: `trigger`, `trigger_click`, `grip`, `grip_click`, `primary` (joystick, Vector2), `primary_click`, `ax_button` (A/X), `by_button` (B/Y), `menu_button`.
- Si un nombre no responde, revisar el mapa de acciones del proyecto (openxr_action_map.tres) o doc_godot("XRController3D").
- Vibracion: `mano.trigger_haptic_pulse(&"haptic", 0.0, 0.5, 0.1, 0.0)` (frecuencia 0 = la del dispositivo, amplitud, duracion s, retraso s).

## Movimiento (en el script del Jugador)
```gdscript
extends CharacterBody3D
@export var velocidad := 2.5
@export var giro_grados := 30.0        # giro por pasos (comodo)
var gravedad: float = ProjectSettings.get_setting("physics/3d/default_gravity")
var puede_girar := true
@onready var origen: XROrigin3D = $XROrigin3D
@onready var cam: XRCamera3D = $XROrigin3D/XRCamera3D
@onready var izq: XRController3D = $XROrigin3D/ManoIzq
@onready var der: XRController3D = $XROrigin3D/ManoDer

func _physics_process(delta: float) -> void:
    # mantener la capsula bajo la cabeza (el jugador camina en su pieza)
    var cabeza := cam.global_position - global_position
    $CollisionShape3D.position = Vector3(cam.position.x, 0.85, cam.position.z)
    # caminar con el joystick izquierdo, hacia donde MIRA la cabeza
    var j := izq.get_vector2(&"primary")
    var adelante := -cam.global_transform.basis.z
    adelante.y = 0.0
    adelante = adelante.normalized()
    var derecha := cam.global_transform.basis.x
    derecha.y = 0.0
    derecha = derecha.normalized()
    var dir := (adelante * j.y + derecha * j.x)
    velocity.x = dir.x * velocidad
    velocity.z = dir.z * velocidad
    if not is_on_floor():
        velocity.y -= gravedad * delta
    move_and_slide()
    # giro por pasos con el joystick derecho, alrededor de la cabeza
    var g := der.get_vector2(&"primary").x
    if absf(g) > 0.7 and puede_girar:
        puede_girar = false
        _girar(-signf(g) * deg_to_rad(giro_grados))
    elif absf(g) < 0.3:
        puede_girar = true

func _girar(angulo: float) -> void:
    var pivote := cam.global_position
    var t := origen.global_transform
    t.origin -= pivote
    t = t.rotated(Vector3.UP, angulo)
    t.origin += pivote
    origen.global_transform = t
```
Comodidad: nada de mover o rotar la camara sin que el jugador lo cause; giro por pasos por defecto (giro suave como opcion); al moverse rapido, oscurecer los bordes (vineta) con un shader en un MeshInstance3D pegado a la camara.

## Agarrar y lanzar (sin addons)
```gdscript
# en cada mano (XRController3D con pose grip) con un Area3D hijo "Zona" (SphereShape3D r=0.08)
extends XRController3D
var sostenido: RigidBody3D
var posiciones: Array[Vector3] = []

func _ready() -> void:
    button_pressed.connect(func(n: StringName) -> void: if n == &"grip_click": _agarrar())
    button_released.connect(func(n: StringName) -> void: if n == &"grip_click": _soltar())

func _physics_process(delta: float) -> void:
    posiciones.push_back(global_position)
    if posiciones.size() > 6:
        posiciones.pop_front()

func _agarrar() -> void:
    for c in $Zona.get_overlapping_bodies():
        if c is RigidBody3D and c.is_in_group("agarrable"):
            sostenido = c
            sostenido.freeze = true
            sostenido.reparent(self, true)          # true = mantiene la posicion en el mundo
            return

func _soltar() -> void:
    if not sostenido: return
    var mundo := get_tree().current_scene
    sostenido.reparent(mundo, true)
    sostenido.freeze = false
    var dt := get_physics_process_delta_time() * maxi(posiciones.size() - 1, 1)
    sostenido.linear_velocity = (posiciones.back() - posiciones.front()) / dt
    sostenido = null
```

## Balancearse con telarana (estilo Spider-Man)
```gdscript
# en el Jugador. Gatillo de cada mano lanza una telarana desde la pose aim.
@export var largo_max := 40.0
@export var rigidez := 12.0
var ancla := {}   # mano -> punto de enganche (Vector3)

func _lanzar(mano: XRController3D) -> void:
    var desde := mano.global_position
    var hacia := desde + (-mano.global_transform.basis.z) * largo_max
    var q := PhysicsRayQueryParameters3D.create(desde, hacia)
    q.exclude = [get_rid()]
    var hit := get_world_3d().direct_space_state.intersect_ray(q)
    if hit:
        ancla[mano] = {"punto": hit.position, "largo": desde.distance_to(hit.position)}
        mano.trigger_haptic_pulse(&"haptic", 0.0, 0.6, 0.08, 0.0)

func _cuerda(delta: float) -> void:     # llamar en _physics_process antes de move_and_slide
    for mano in ancla:
        var a: Dictionary = ancla[mano]
        var hacia_ancla: Vector3 = a.punto - mano.global_position
        var dist := hacia_ancla.length()
        var n := hacia_ancla / dist
        if dist > a.largo:                                   # cuerda tensa: no alejarse del ancla
            var v_radial := velocity.dot(n)
            if v_radial < 0.0:
                velocity -= n * v_radial                     # quitar la velocidad que la estira
            velocity += n * (dist - a.largo) * rigidez * delta
        a.largo = maxf(a.largo - 3.0 * delta, 2.0)           # recoger un poco la cuerda (impulso)
```
Al soltar el gatillo: `ancla.erase(mano)`; el jugador conserva la velocidad (vuela). En el aire NO aplicar la friccion del suelo. Dibujar la telarana: un MeshInstance3D cilindro estirado entre la mano y el ancla, o `ImmediateMesh` con una linea.

## Seguimiento de manos (sin controles)
`XRHandModifier3D` sobre el esqueleto de un modelo de mano, con `hand_tracker = &"/user/hand_tracker/left"` (o right). Requiere activar hand tracking en el runtime OpenXR. Avanzado: usarlo solo si el usuario lo pide.

## Addon Godot XR Tools (opcional)
Si el proyecto tiene `addons/godot-xr-tools`, usa sus piezas en vez de reinventar: PlayerBody, MovementDirect, MovementTurn, FunctionPickup, Pickable. No lo descargues tu: si hace falta, pidele al usuario que lo instale desde la AssetLib del editor.

## Rendimiento (objetivo: 90 fps estables, 72 minimo)
- Cada frame se dibuja DOS veces (un ojo cada uno): presupuesto ~11 ms.
- Pocas luces con sombra, sombras de baja resolucion, LightmapGI horneado mejor que luces en tiempo real.
- Mallas simples, `visibility_range`, MultiMesh para lo repetido, nada de post-procesado caro.
- UI en VR: `SubViewport` con la UI dibujada en un `MeshInstance3D` (QuadMesh) en el mundo, y un rayo desde la mano para apuntar.
