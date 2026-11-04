# Escribir escenas (.tscn), recursos (.tres) y project.godot sin el editor

Regla de oro: lo mas seguro es una escena MINIMA en .tscn y crear el resto por codigo en _ready().
Si escribes .tscn a mano, sigue EXACTAMENTE este formato y verifica con godot --headless --quit.

## project.godot minimo
```
; Engine configuration file.
config_version=5

[application]
config/name="Mi Juego"
run/main_scene="res://escenas/main.tscn"
config/features=PackedStringArray("4.7", "Forward Plus")

[autoload]
Juego="*res://scripts/autoload/juego.gd"

[display]
window/size/viewport_width=1280
window/size/viewport_height=720
window/stretch/mode="canvas_items"

[rendering]
renderer/rendering_method="forward_plus"
```
- 2D pixel art: agrega `textures/canvas_textures/default_texture_filter=0` en [rendering] y stretch mode "viewport".
- Renderers: "forward_plus" (PC, el mejor), "mobile", "gl_compatibility" (PCs viejos/web).
- El Input Map en project.godot es muy verboso: definirlo por codigo en un autoload (godot-arquitectura).

## .tscn: formato
```
[gd_scene format=3]

[ext_resource type="Script" path="res://scripts/jugador.gd" id="1_jug"]
[ext_resource type="Texture2D" path="res://assets/sprites/jugador.png" id="2_tex"]

[sub_resource type="RectangleShape2D" id="RectangleShape2D_1"]
size = Vector2(28, 44)

[node name="Jugador" type="CharacterBody2D"]
script = ExtResource("1_jug")

[node name="Sprite2D" type="Sprite2D" parent="."]
texture = ExtResource("2_tex")

[node name="CollisionShape2D" type="CollisionShape2D" parent="."]
shape = SubResource("RectangleShape2D_1")

[node name="Camera2D" type="Camera2D" parent="."]
position_smoothing_enabled = true
```
Reglas:
1. Orden: cabecera, ext_resource, sub_resource, nodes, connections.
2. El nodo raiz NO lleva `parent`. Hijos directos: `parent="."`. Nietos: `parent="Sprite2D"`, `parent="A/B"`.
3. Ids de ext_resource y sub_resource: strings unicos que tu eliges; se referencian con `ExtResource("id")` / `SubResource("id")`.
4. Los `uid=` son opcionales: NO los inventes. Godot los agrega al abrir/guardar.
5. Instanciar otra escena:
```
[ext_resource type="PackedScene" path="res://escenas/enemigo.tscn" id="3_ene"]
[node name="Enemigo1" parent="." instance=ExtResource("3_ene")]
position = Vector2(400, 300)
```
6. Conexiones de senales (o conectarlas por codigo en _ready, mas seguro):
```
[connection signal="body_entered" from="Area2D" to="." method="_on_area_2d_body_entered"]
```
7. Valores: `Vector2(1, 2)`, `Vector3(0, 1, 0)`, `Color(1, 0, 0, 1)`, `Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 2, 5)` (base 3x3 + origen), `true`, `"texto"`, `NodePath("Ruta")`.
8. Nodo marcado unico (para %Nombre): agrega `unique_name_in_owner = true` en ese nodo.
9. Grupos: `[node name="Enemigo" type="CharacterBody2D" groups=["enemigos"]]`.

## Escena minima + nodos por codigo (lo mas seguro para niveles complejos)
```
[gd_scene format=3]
[ext_resource type="Script" path="res://scripts/nivel.gd" id="1"]
[node name="Nivel" type="Node2D"]
script = ExtResource("1")
```
```gdscript
func _ready() -> void:
    var suelo := StaticBody2D.new()
    var forma := CollisionShape2D.new()
    var rect := RectangleShape2D.new()
    rect.size = Vector2(2000, 40)
    forma.shape = rect
    suelo.add_child(forma)
    suelo.position = Vector2(0, 600)
    add_child(suelo)
```

## .tres (recurso)
```
[gd_resource type="Resource" script_class="DatosArma" format=3]
[ext_resource type="Script" path="res://scripts/datos_arma.gd" id="1"]
[resource]
script = ExtResource("1")
nombre = "Espada"
dano = 12
```

## Assets
- Imagenes/sonidos nuevos: correr `--import` antes de usarlos (genera .import).
- Sin arte todavia: usa formas (ColorRect, Polygon2D, CSG en 3D, PlaceholderTexture2D, MeshInstance3D con BoxMesh) y deja anotado en NOTAS-IA.md que hay que reemplazarlas.
