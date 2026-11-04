# Imagenes: elegir modelo, escribir el prompt y corregir

Antes de la primera imagen de un chat: `ver_guias_imagen` (lista los workflows, su guia de prompt y las LoRAs).

## 1. Elegir el workflow (lo mas importante)
| El usuario quiere | Workflow | Como se escribe |
|---|---|---|
| Anime, manga, personajes de series o juegos (Lucy, Nami, Rem...), "estilo anime", "con wai" | `wai_illustrious_lora_workflow` | ETIQUETAS en ingles separadas por comas |
| Foto realista, retrato, producto, paisaje real | `qwen-image-2.1-uc-gguf` (el predeterminado) | FRASES en ingles |
| Texto legible dentro de la imagen (cartel, logo, portada) | `qwen-image-2.1-uc-gguf` | frases + el texto entre comillas |
| "Rapido" / "turbo" (borradores, ideas) | `qwen-turbo` (8 pasos, ~6 s) | frases |
| Cambiar una imagen que subio o la ultima generada | `editar_imagen` | una instruccion en ingles |
Si el usuario nombra un workflow o dice "con wai"/"con qwen", usa ese. Si pide un personaje conocido, casi siempre WAI.

## 2. Escribir el prompt
- **Siempre en ingles**, aunque el usuario hable en espanol. Traduce la idea, no palabra por palabra.
- **WAI (etiquetas Danbooru)**: `1girl, solo, lucy heartfilia, fairy tail, blonde hair, brown eyes, side ponytail,
  blue skirt, white top, smile, looking at viewer, standing, guild hall, indoors, cowboy shot`.
  Orden: cantidad -> personaje + serie -> pelo/ojos -> ropa -> expresion/pose -> lugar -> luz/encuadre. 15-40 etiquetas.
  Personajes con su nombre de Danbooru en minusculas; los parentesis se escapan: `rem \(re:zero\)`.
  NO pongas "masterpiece, best quality": la herramienta los agrega sola.
- **Qwen (frases)**: sujeto y su aspecto -> que hace -> entorno -> luz/hora -> camara -> estilo, 40-120 palabras.
  Texto en la imagen: exacto y entre comillas, diciendo donde va. Sin pesos `(x:1.2)` ni "masterpiece".
- Lo que el usuario dijo explicitamente (rasgos, ropa, pose, proporciones) va SIEMPRE en el prompt, con palabras claras;
  no lo suavices ni lo cambies por otra cosa. Si algo es ambiguo, elige lo mas probable y dilo en una linea.
- Tamano segun el uso: vertical para personajes (WAI 832x1216, Qwen 928x1664), horizontal para paisajes/fondos de
  pantalla (WAI 1216x832, Qwen 1664x928), cuadrado para avatares/iconos (1024 / 1328).

## 3. Corregir sin empezar de cero
- "Cambiale X" sobre la imagen recien hecha: `editar_imagen` ("change the dress to red, keep everything else the same").
- Si salio mal la composicion, el personaje o el estilo: genera de nuevo cambiando SOLO las etiquetas/frases que fallaron
  y di que cambiaste. No reescribas todo el prompt cada vez.
- Personaje que no sale parecido en WAI: agrega 3-5 rasgos fijos del personaje (pelo, ojos, ropa iconica, accesorio).
- Manos/caras raras: es normal en un intento; prueba otra vez antes de cambiar el prompt.

## 4. LoRAs
- `ver_guias_imagen` dice cuales hay y para que modelo base sirven. Solo funcionan con workflows de su MISMA base
  (sdxl con WAI; qwen-2.1 con Qwen). Las de Qwen Image 1 / 2509 / 2512 NO sirven con Qwen Image 2.1.
- Se pasan en el parametro `loras` ("nombre:0.8"); sus palabras clave se agregan solas.

## 5. Al terminar
Una o dos lineas: que workflow usaste y por que, y que se puede ajustar ("si la quieres de cuerpo entero, dime").
No pegues enlaces ni repitas la imagen: el usuario ya la ve en el chat.
