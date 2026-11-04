# Videos: que se vean filmados o dibujados a mano, no "hechos con IA"

Sirve para `generar_video`: cine o realista, anime, dibujos animados y animar una imagen.

## 1. Decidir antes de escribir
- **Estilo:** usa el que pidio el usuario. Si no dijo nada, elige el que calce con la idea y dilo en una linea.
- **Motor:** `h3` siempre, salvo que pida Wan o una prueba muy rapida. H3 es el de mejor calidad y el unico con sonido.
- **Duracion:** una toma dura de 4 a 8 s. Solo alarga si la accion lo necesita.
- **Historia larga:** divide en tomas con `escenas` (una por linea, ~15 s cada una) y repite en cada una el aspecto del
  personaje, el lugar y el estilo con las mismas palabras. Si no, cambian de una toma a otra.
- **Varias tomas con revision:** usa `serie_de_tomas` (`estilo` y `personaje` se repiten solos en cada toma). El usuario
  revisa los borradores en Estudio > Serie de tomas, y al terminar se remasterizan y se unen.
- **Prueba:** si la idea es arriesgada o larga, parte con `borrador=true` (~4 min) y luego remasteriza el que funcione.
- **Calidad:** `normal` por defecto; `alta` si el usuario la pide. `rapida` solo para probar.

## 2. La regla que mas importa
Una toma = un sujeto, una accion y un movimiento de camara. Describe lo que se ve, como una orden de rodaje, en presente
y en ingles aunque el usuario hable en espanol. Entre 40 y 120 palabras.

Orden: **estilo -> plano y camara -> sujeto -> accion en orden -> lugar -> luz -> sonido**.

Nunca escribas: `cinematic`, `epic`, `masterpiece`, `8k`, `ultra realistic`, `stunning`, `beautiful`, `dramatic lighting`,
`hyperdetailed`. No dicen nada concreto. Cambia cada adjetivo por lo que se veria en pantalla.

## 3. Cine o realista
- **Camara concreta:** `35mm lens, handheld, at eye level`; `85mm close-up`; `slow push-in`; `locked-off wide shot`.
  Un solo movimiento y lento. Evita los giros de 360 y los drones sin motivo.
- **Luz con una fuente real:** `lit only by the window on the left`, `sodium streetlight`, `overcast noon`, `one bare bulb`.
- **Vida real:** ropa gastada, un lugar habitado, cosas fuera de orden, gente que no posa.
- **Actuacion chica:** un gesto, una mirada que se desvia, una pausa antes de hablar. Nada de sonrisas a camara ni
  expresiones exageradas. Para que nadie mire a camara: `does not look at the camera`.
- **Textura, sin exagerar:** `shot on 35mm film, natural grain, muted colors`. Elige una.
- **Imperfeccion:** un encuadre algo descentrado o un foco que llega tarde se ve mas humano que una toma perfecta.

Ejemplo: `Shot on 35mm film, handheld at eye level, medium close-up. A tired nurse in a wrinkled uniform sits on the back
step of a hospital at dawn. She unwraps a sandwich, takes one bite, then stops and stares at the empty parking lot. Cold
blue daylight, one flickering fluorescent tube behind her. Distant traffic, a bird, the paper crinkling.`

## 4. Anime y dibujos animados
Di el estilo en la primera frase y no mezcles con palabras de foto (`35mm`, `film grain`, `photorealistic`, `bokeh`).
- **Anime:** `2D hand-drawn anime, clean line art, cel shading, painted background`. Para accion: `sakuga-style
  animation, impact frames, speed lines`. Para calma: `slice-of-life anime, gentle limited animation`.
- **Dibujos:** nombra la tecnica: `1990s 2D cartoon, thick outlines, flat colors, squash and stretch`, `watercolor
  storybook animation`, `stop-motion clay animation`, `paper cut-out animation`.
- **Sigue siendo una toma:** usa encuadres de dibujo (`low-angle wide shot`, `slow pan across the painted background`).
- **Personaje conocido:** nombre y serie, mas 3 a 5 rasgos fijos (pelo, ropa, accesorio). Repitelos en cada escena.
- **Pocos elementos:** el pelo o la ropa al viento, parpadeos y un gesto claro funcionan mejor que muchas cosas moviendose.

Ejemplo: `2D hand-drawn anime, clean line art, cel shading. Low-angle wide shot, slow push-in. A boy in a torn orange gi
stands on a rocky cliff, fists clenched. He breathes out, then a golden aura bursts around him and dust lifts from the
ground. Painted mountains under a pale sky. Wind, low rumble, then a sharp burst of energy.`

## 5. Partir de una imagen (`desde_imagen=true`)
Usa la ultima imagen del chat como **primer cuadro**: el video parte de ella y conserva su estilo y su forma.
- **Sirve la que subio el usuario o una que generes antes.** Para controlar personaje y estilo, genera primero la imagen
  (skill `prompts-imagenes`), muestrala y anima la que le guste.
- **Describe el movimiento, no la imagen.** No repitas lo que ya se ve ni cambies su estilo: si es anime, sigue siendo
  anime aunque no lo digas. Di que se mueve primero, luego la camara y el sonido. Con 20 a 60 palabras basta.
- **Movimiento modesto:** mientras mas se aleje de la imagen, mas se deforma. Lo que no se ve en ella se inventa.
- **Proporcion:** el video toma la orientacion de la imagen.
- **Con `voz_personajes`:** la imagen pasa de primer cuadro a referencia y el resultado es experimental. Avisalo.

Ejemplo: `She slowly turns her head toward the window and blinks, hair shifting slightly in the breeze. Camera holds
still. Soft rain against the glass.`

## 6. Sonido y dialogos (H3)
- **Ambiente concreto:** 2 o 3 sonidos del lugar. Musica solo si la pidio o si la escena la necesita.
- **Dialogos cortos y entre comillas:** dicho por quien y como: `He mutters, "We're late."`. Frases largas no caben.
- **Voz clonada:** `voz_personajes` para personajes y `narracion` para voz en off.

## 7. Corregir
- Cambia solo lo que fallo y di que cambiaste. Si la idea esta bien pero salio raro, prueba otra vez antes de reescribir.
- **Se ve a IA:** quita adjetivos, baja la accion a una sola y agrega una fuente de luz y un detalle gastado.
- **Se deforma:** menos movimiento, sujeto mas grande en cuadro y menos personajes.

## 8. Al terminar
En una o dos lineas: motor, estilo y que se puede ajustar. No pegues enlaces: el usuario ya ve el video en el chat.
