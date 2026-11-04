# Diseno de niveles (2D y 3D) con mapas de texto

Los modelos de texto no "ven" el espacio. Por eso los niveles se DISENAN como mapas de texto (ASCII) en archivos
`niveles/*.txt` y un script los convierte en el nivel. Ventajas: el disenador ve el nivel entero, se revisa facil si
un salto es posible, el usuario puede editarlo en el Bloc de notas, y cambiar el nivel no toca codigo.

## 1. Primero las medidas del jugador (sin esto el nivel puede ser imposible)
Calcula desde las constantes del codigo del jugador y anotalas en DISENO.md:
- Altura max de salto = v_salto^2 / (2 * gravedad)      (ej 400^2 / (2*1200) = 66 px = 4 tiles de 16)
- Tiempo en el aire = 2 * v_salto / gravedad            (ej 0.67 s)
- Distancia max de salto = velocidad * tiempo_aire       (ej 150 * 0.67 = 100 px = 6 tiles); con dash, sumale su distancia
- Regla: los saltos obligatorios usan como maximo el 80% de esas medidas. Los saltos al limite solo para premios opcionales.

## 2. Principios (pensar como jugador)
- Ensenar, probar, complicar: cada mecanica aparece primero en un lugar seguro, luego con riesgo, luego combinada con otra.
- Ritmo: tension y respiro. Despues de una zona dificil, una zona tranquila (o un checkpoint).
- Dificultad creciente a lo largo del nivel, con el pico justo antes del jefe/final.
- Peligros legibles: el jugador debe ver venir el peligro (nada de pinchos o enemigos fuera de camara al aterrizar).
- Un checkpoint antes de cada desafio largo; no repetir 2 minutos por un error.
- Recompensar explorar: premios (vida, mejoras) en caminos opcionales.
- Variedad: alternar horizontal, vertical, plataformas, combate. Nada de 30 tiles iguales seguidos.
- Puntos de referencia visual para que el jugador sepa donde esta.
Escribe en DISENO.md el ritmo del nivel por zonas ANTES de dibujarlo: "Zona 1 (tutorial): correr y saltar. Zona 2: ...".

## 3. Formato de mapa 2D (vista lateral)
Un caracter = un tile (ej 16x16 px). Todas las lineas del mismo largo. Fila de arriba = cielo.
```
# nivel1.txt   (las lineas que empiezan con # son comentarios)
# leyenda: . aire  # suelo  = plataforma atravesable  ^ pinchos  P inicio  K checkpoint
#          E enemigo patrulla  T torreta  V volador  C capsula vida  X jefe/puerta final  | pared escalable
..........................................................
..........................................................
.....................C..............V.....................
...................=====.............................|....
..........E.................T.................=====..|...X
P.....######.......................####..............|..##
###############..^^^..#######^^#########..K.......########
###############..###..#######################..###########
```
- Ancho de pantalla de referencia (ej 24 tiles a 384 px) para pensar "pantallas".
- Mapas largos: varios bloques uno al lado del otro o un archivo por zona.
- Top-down: el mismo formato, pero visto desde arriba (# muro, . piso, D puerta, L llave...).

## 4. Cargador 2D (formas simples, sin tileset)
Une los tiles solidos de cada fila en rectangulos (menos nodos) y crea las entidades desde escenas.
```gdscript
# scripts/cargador_nivel.gd
class_name CargadorNivel extends Node2D
const TILE := 16
@export_file("*.txt") var archivo: String
var entidades := {           # caracter -> escena
    "E": preload("res://escenas/enemigos/patrulla.tscn"),
    "C": preload("res://escenas/objetos/capsula.tscn"),
}
var inicio := Vector2.ZERO

func _ready() -> void:
    if archivo != "":
        cargar(archivo)

func cargar(ruta: String) -> void:
    var lineas: Array[String] = []
    for l in FileAccess.get_file_as_string(ruta).split("\n"):
        l = l.strip_edges(false, true)
        if l != "" and not l.begins_with("#"):
            lineas.append(l)
    for y in lineas.size():
        var fila := lineas[y]
        var x := 0
        while x < fila.length():
            var c := fila[x]
            if c in "#=^|":                                   # solidos: juntar los iguales seguidos
                var fin := x
                while fin + 1 < fila.length() and fila[fin + 1] == c:
                    fin += 1
                _solido(c, x, y, fin - x + 1)
                x = fin + 1
                continue
            var pos := Vector2(x * TILE + TILE / 2.0, y * TILE + TILE / 2.0)
            if c == "P":
                inicio = pos
            elif entidades.has(c):
                var e: Node2D = entidades[c].instantiate()
                e.position = pos
                add_child(e)
            x += 1

func _solido(c: String, x: int, y: int, largo: int) -> void:
    var cuerpo: CollisionObject2D
    if c == "^":
        cuerpo = Area2D.new()
        cuerpo.add_to_group("peligro")                       # el jugador muere al entrar (body_entered)
    else:
        cuerpo = StaticBody2D.new()
        if c == "|": cuerpo.add_to_group("escalable")
    cuerpo.position = Vector2((x + largo / 2.0) * TILE, (y + 0.5) * TILE)
    var forma := CollisionShape2D.new()
    var rect := RectangleShape2D.new()
    rect.size = Vector2(largo * TILE, TILE)
    forma.shape = rect
    forma.one_way_collision = c == "="                       # plataforma atravesable desde abajo
    cuerpo.add_child(forma)
    var dibujo := ColorRect.new()
    dibujo.size = rect.size
    dibujo.position = -rect.size / 2.0
    dibujo.color = {"#": Color("3a4466"), "=": Color("8b9bb4"), "^": Color("e43b44"), "|": Color("5a6988")}[c]
    cuerpo.add_child(dibujo)
    add_child(cuerpo)
```
Cuando haya arte, cambia `_solido` por `TileMapLayer.set_cell(Vector2i(x, y), 0, coords_del_atlas)` y deja el resto igual.
Pinchos pequenos: usa una forma mas baja que el tile para que no maten "por el borde".

## 5. Formato 3D (planta por pisos)
Mismo idea vista desde arriba, un bloque por piso (altura), celda = 2 m:
```
# piso 0
##########
#P...E...#
#..####..D
#........#
##########
# piso 1
..........
...====...
```
El cargador crea cajas (CSGBox3D o MeshInstance3D + StaticBody3D) por celda solida y une las filas igual que en 2D.

## 6. Validar el mapa (tarea de verificacion barata)
Un test `extends SceneTree` que lea cada niveles/*.txt y compruebe: hay exactamente una P, hay X (final),
todas las lineas tienen el mismo largo, solo caracteres de la leyenda, y que debajo de la P haya suelo.
Opcional: buscar huecos de suelo mas anchos que la distancia de salto (seria un pozo imposible).

## 7. Iterar con el usuario
Despues de que juegue: "zona 2 muy dificil", "muy vacia", "aburrida". Ajustar el mapa (no el codigo) y volver a probar.
Los numeros de balance (vida, dano, velocidades) van en un solo lugar (DISENO.md + un recurso o constantes) para tocarlos facil.
