# Klem Orchestrator

Plataforma de IA local para un PC con **una sola GPU de 8 GB** (RTX 5060), en **Windows** y **Linux**. Un orquestador expone una
API compatible con OpenAI y carga, en cada pedido, el modelo de [llama.cpp](https://github.com/ggml-org/llama.cpp)
que corresponde según la tarea (roles: arquitecto, constructor, revisor, investigador, chat). Suma chat propio con
herramientas, generación de imágenes con ComfyUI, voz, transcripción, una app web instalable en el celular y el
comando `klem` para la terminal.

> Proyecto personal (2026). El código se escribió con asistentes de IA bajo mi dirección. Las decisiones son mías:
> qué modelos y cuantizaciones usar para que quepan en 8 GB de VRAM, las instrucciones de cada rol, la comparación de
> modelos con pruebas a ciegas y la optimización de parámetros de llama.cpp.

## Lo medido
En 8 GB no caben varios modelos a la vez, así que se turnan en la tarjeta y se quedan en la RAM los que quepan, para no
releerlos del disco. Qué modelo hace cada tarea se decide con pruebas a ciegas, no con la fama del modelo:

| Modelo | Programación difícil (4 tareas) | No inventar datos (15 preguntas) | Velocidad al escribir |
|---|---|---|---|
| Tiel-Coder 35B-A3B Q4 | 50 de 50 comprobaciones | 29 de 30 | 42 a 46 t/s |
| Tiel-Coder 35B-A3B Q5 | 36 de 36 en 3 tareas (la otra dio error) | sin medir | 41 t/s |
| Bonsai 2 27B (variante abliterated) | sin medir | 30 de 30 | 53 a 57 t/s |
| Swift Bonsai 2 27B | sin medir | 28 de 30 | 56 a 57 t/s |
| Phi-3.5 mini | 14 de 50 | sin medir | 117 a 121 t/s |

El más rápido, por lejos, fue el peor programando. Es una corrida por modelo, en Linux, con una RTX 5060 de 8 GB, entre
octubre y noviembre de 2026: sirve para elegir en este PC, no como ranking. Preguntas, respuestas y tiempos en
[pruebas/](pruebas/). Para repetirlo en el tuyo: `klem medir` y `motor/comparar.py`.

## Qué hace
- **Un solo endpoint** (`http://localhost:8080/v1`) para la app propia, Cline, SillyTavern, Open WebUI o cualquier
  cliente que hable "OpenAI".
- **Roles y cambio automático de modelo**, con cola de pedidos y ajustes por modelo (contexto, caché KV, MTP, ngram,
  visión). Cada rol tiene sus instrucciones en `orquestador/roles/*.md`.
- **Chat propio** (`/app`): historial, búsqueda, herramientas que corren en el PC (web, archivos, terminal con
  permiso, imágenes, voz), razonamiento plegable, adjuntos, editar/regenerar/detener. Si el celular se desconecta, la
  respuesta sigue y al volver se reengancha.
- **Esfuerzo según la tarea**: piensa poco en lo simple y mucho en lo difícil, por reglas y sin gastar tokens en decidir. Lo que
  eliges a mano (el botón de pensar, o un esfuerzo fijo en Sistema) manda.
- **Varios intentos en código**: con una prueba que hoy falla, el modelo escribe hasta tres soluciones, la corre con cada una y deja
  la primera que pasa. Si ninguna pasa, los archivos quedan como estaban. `"intentosCodigo": 0` lo apaga.
- **Basalt y Strata además de llama.cpp**: `klem basalt adoptar` o `klem strata adoptar` agrega el modelo que ya usas ahí, por ejemplo
  Qwen4-35B-A3B. Basalt es solo para tarjetas RTX 50.
- **Una sola fila para la tarjeta**: los trabajos de otro programa con cola propia (Blender, ComfyUI, scripts) piden turno en Klem, y el
  modelo sale y vuelve una vez por tanda (`klem trabajos`). La página `/esperas` muestra en qué se va la espera cada semana.
- **Consultas entre modelos**: un modelo puede preguntarle a otro (por ejemplo, el constructor al revisor) sin perder
  su conversación.
- **Temas delicados** (plata, salud, temas legales, datos personales) se desvían a un modelo configurable aparte.
- **Optimizador, laboratorio y comparador ciego** de modelos: mide velocidad, ajusta parámetros de llama.cpp y
  compara respuestas sin saber qué modelo las escribió.
- **Estudio**: imágenes y video con ComfyUI, música, voz, medios, cola nocturna y galería.
- **Terminal**: `klem estado`, `klem ask`, `klem chat`, `klem tui` y Ctrl+G para convertir lo que escribes en un comando.

## Arquitectura
```
cliente (app web, terminal, Cline, Open WebUI…)
        │  API compatible con OpenAI  (:8080/v1)
        ▼
orquestador (FastAPI) ── cola de pedidos ── elige rol/modelo ── guardia (CSRF, DNS rebinding, clave de red)
        │
        ├─ llama-server, Strata o Basalt     un modelo cargado a la vez, se cambia según el pedido
        ├─ ComfyUI                         imágenes / video
        └─ servicios                       voz (TTS), transcripción (Whisper), búsqueda web (SearXNG)
```
Guía técnica detallada de cada carpeta: [AGENTS.md](AGENTS.md).

## Instalar en Windows
Windows 11 (el 10 debería servir, sin probar), sin WSL ni Docker. Con doble clic o en una terminal, desde la carpeta del proyecto:
```bat
windows\instalar.cmd
```
Arma el entorno, busca tus modelos y tu `llama-server`, y deja el comando `klem`. Después, `windows\Abrir Klem.cmd`. La guía
completa, con lo que cambia respecto de Linux, está en [windows/LEEME.md](windows/LEEME.md).

## Instalar en Linux
1. Copia `modelos.ejemplo.json` → `modelos.json`, `programador.ejemplo.json` → `programador.json` y
   `orquestador/orquestador.ejemplo.json` → `orquestador/orquestador.json`, y ajusta las rutas de tus modelos.
2. Instala y arranca:
```bash
bash linux/instalar.sh            # venv, dependencias, comando "klem" y servicio de systemd (sin sudo)
bash linux/compilar-llama.sh      # llama.cpp con CUDA para la RTX 5060 (sm_120)
klem iniciar                      # o: systemctl --user start klem  ->  http://localhost:8080/app
bash linux/instalar-multimedia.sh voz|habla|comfyui|freevideo|openwebui|todo
bash linux/respaldar.sh --activar # respaldo diario de chats, memoria y configuraciones
```
- Los datos pesados (modelos, voces, medios) van en un disco aparte (`KLEM_DISCOS` en `~/.config/klem/entorno`;
  `bash linux/montar-discos.sh` muestra cómo dejarlo montado). Si no está, se usa `~/ia`.
- **Modelos:** `modelos-descarga.json` guarda el repo de Hugging Face y el tamaño de cada uno;
  `bash linux/descargar-modelos.sh [llm|imagen|3d|escalador|--estado|--probar]` baja solo lo que falte y reanuda si se corta.

## Optimizar y comparar modelos
Desde la app (Sistema → Optimizar / Comparar) o a mano:
```bash
python motor/optimizar.py --modelo <id> [--ctx 32768] [--kv q8_0]   # reparto tarjeta/RAM, lote, hilos
python motor/laboratorio.py --modelo <id> --aplicar                  # ngram, sin mmap, checkpoints
python motor/comparar.py --categoria programador --modelos id1,id2   # comparador ciego (pruebas/)
klem basalt adoptar | afinar | laboratorio | comparar | principal | volver         # el modelo que tienes en Basalt
klem strata adoptar | afinar | comparar | principal | volver         # el modelo que tienes en Strata
klem trabajos adaptar | deshacer | modo                              # una sola fila con tu gpu.py (Blender, ComfyUI...)
klem esperas [exportar esperas.csv]                                  # en qué se va la espera cada semana (también en /esperas)
klem medir --etiqueta antes                                          # carga, lectura, escritura, VRAM y RAM: antes y después
python motor/medir-oc.py --etiqueta oc                               # velocidad y relojes de la tarjeta
python motor/probar-orquestador.py                                   # chequeo rápido de las rutas
```

## Terminal
```bash
klem estado                        # modelo, VRAM, RAM, servicios, eventos
klem cargar constructor            # rol, id o parte del nombre
cat error.log | klem ask "¿qué pasa?"
klem chat -u                       # sigue tu último chat (el mismo historial de la app)
klem tui                           # pantalla completa con chat, sistema en vivo y aprobaciones
klem iniciar | detener | autoarranque on
klem red on                        # deja entrar al celular por wifi, con clave
eval "$(klem shell bash)"          # en ~/.bashrc: Ctrl+G convierte lo que escribiste en un comando (también powershell)
```

## Seguridad
- **Red**: parte cerrado, solo se entra desde el mismo PC. `klem red on` lo abre a la wifi, siempre con una clave (si no hay, la
  crea). ComfyUI no tiene clave y se queda en el PC. Desde fuera de la casa, Tailscale.
- **Otras páginas web**: rechaza pedidos que cambian algo si vienen de otro sitio (CSRF) y nombres de host desconocidos (DNS
  rebinding). Solo confía en tu dirección de Tailscale (`urlPublica` u `hostsPermitidos` en `orquestador.json`).
- **Comandos en Linux**: los chats parten en modo automático, o sea que el modelo corre comandos sin preguntar, pero encerrados
  (bubblewrap y Landlock): solo escriben en el proyecto, `/tmp`, Descargas y las carpetas de configuración del usuario, no llegan al orquestador ni a
  sus servicios, y no ven `~/.ssh` ni los perfiles del navegador. `sudo`, instalar en el sistema, `git push` y parecidos preguntan
  siempre. Con `"chatAutomatico": false` pregunta por todo lo que no sea de solo lectura.
- **Comandos en Windows**: no hay un encierro equivalente, así que **todos** los comandos muestran el texto exacto y esperan tu sí.
- **Lo que el encierro no cubre**: un comando encerrado tiene internet y puede leer el resto de tu carpeta personal. Sin `bwrap` o
  con un kernel sin Landlock protege menos.
- **Borrar**: las herramientas de archivos no tienen cómo borrar, y un filtro frena los comandos de borrado comunes. Es un filtro por
  palabras: evita accidentes, no detiene a alguien que quiera esquivarlo.

## Pruebas
`.venv/bin/python -m pytest -q tests` y `node tests/markdown.test.js`. No cargan modelos. GitHub Actions las corre en Linux y en
Windows; en Windows además instala, abre y cierra Klem.
