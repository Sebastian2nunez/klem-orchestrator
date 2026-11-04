# Diseno de juegos: que se sienta bien, que sea justo y que no parezca un prototipo generico

Leela al empezar un juego, al agregar una mecanica o cuando el usuario dice "se siente raro", "es aburrido" o "esta
muy dificil". Lo tecnico de Godot esta en godot-2d / godot-3d / godot-niveles; esto es el criterio.

## Antes de programar: el nucleo
- **Bucle principal** en una frase: que hace el jugador cada 5-30 segundos y por que lo repite (ej. "corro, salto y
  disparo para llegar al jefe; cada jefe da un poder nuevo que abre caminos"). Si no cabe en una frase, recortar.
- **El verbo**: una accion que se sienta increible (saltar, deslizarse, cargar el disparo). Pulirla ANTES de hacer
  niveles: un nivel bueno no salva un control malo.
- **Alcance**: un nivel completo y pulido antes que 10 a medias. Hacer primero un "corte vertical" (un nivel con
  todo: control, enemigos, jefe, sonido, UI, pantalla de muerte) y recien ahi multiplicar.

## Sensacion de control (game feel) - plataformas y accion
- **Coyote time** 0,08-0,12 s: puede saltar un instante despues de salir del borde.
- **Buffer de salto** 0,1-0,15 s: si aprieta saltar justo antes de tocar el suelo, salta al aterrizar.
- **Salto variable**: soltar el boton corta la subida (multiplicar la velocidad vertical por ~0,5).
- **Gravedad mayor al caer** que al subir (x1,5-2): el salto se siente firme, no flotante. Velocidad de caida maxima.
- **Aceleracion**: arrancar y frenar en pocos cuadros (0-3 en juegos precisos como Mega Man; mas en uno de inercia).
- **Dash / pared**: dash de distancia fija con cancelacion; deslizar por pared con caida lenta y salto que empuja
  hacia afuera. Medir en tiles: "el dash recorre 4 tiles, el salto con dash 6": eso alimenta el diseno de niveles.
- **Respuesta (juice)** a cada accion importante, con medida: hitstop 30-80 ms al golpear, sacudida de camara chica y
  corta (solo en impactos grandes), destello blanco del enemigo, particulas, sonido distinto por accion. Si TODO
  sacude, nada sacude.
- **Hitbox del jugador mas chica que el sprite** y la de sus ataques un poco mas grande: el jugador siente que el
  juego es justo. El dano por contacto nunca debe sentirse como un error del juego.

## Ritmo y dificultad
- Ensenar sin texto: presentar cada mecanica sola y segura, despues combinada, despues con presion (tiempo, enemigos,
  caida). Esa es la forma de ensenar de los buenos niveles de 8 y 16 bits.
- Curva en dientes de sierra: tension -> respiro (checkpoint, recompensa) -> tension mayor. No subir lineal.
- La muerte tiene que ser rapida de revertir (reaparecer en < 2 s, checkpoint cerca) y el jugador tiene que entender
  por que murio. Patrones de enemigos y jefes con aviso previo (anticipacion de 0,3-0,6 s) y que se puedan aprender.
- Jefes: 2-3 ataques claros con aviso, una fase 2 que mezcla o acelera, y un momento de castigo para el jugador.

## Direccion de arte (lo que hace que no parezca generico)
- Elegir UNA restriccion y respetarla: paleta limitada (16-32 colores, ej. de lospec.com), resolucion fija (ej.
  320x180 o 384x216 escalado entero), un grosor de contorno, una luz.
- Siluetas legibles: jugador, enemigos y peligros se distinguen solo por su forma y su valor (claro/oscuro). Fondo
  con menos contraste y saturacion que lo jugable.
- Mezclar estilos (pixel art + vectores + fotos + fuentes de app) es lo que mas grita "prototipo con assets sueltos".
- UI del juego: ver diseno-interfaces (seccion UI de juegos). Sonido y musica valen la mitad de la sensacion: un
  salto sin sonido se siente roto.

## Juegos inspirados en otros
- Tomar lo que hace bueno al original (el control preciso, el ritmo de jefes) y ponerle identidad propia: mundo,
  personajes, nombres, arte y musica originales. No copiar sprites, musica, nombres ni niveles de un juego comercial.

## Probar (playtest)
- Mirar jugar a otra persona sin explicarle nada: donde se pierde, donde muere, donde se aburre. Anotar, no defender.
- Medir: muertes por zona, tiempo por nivel. Si una zona mata a todos, bajar el castigo o ensenar mejor antes.
- Ajustar numeros desde un solo lugar (un recurso/archivo de constantes), no repartidos en 20 scripts.
- Ver godot-pruebas para probar sin abrir el editor.
