# Klem Orchestrator

Plataforma de IA local para un PC con **una sola GPU de 8 GB** (RTX 5060) en **Linux**. Un orquestador expone una
API compatible con OpenAI y carga, en cada pedido, el modelo de [llama.cpp](https://github.com/ggml-org/llama.cpp)
que corresponde según la tarea (roles: arquitecto, constructor, revisor, investigador, chat). Suma chat propio con
herramientas, generación de imágenes con ComfyUI, voz, transcripción, una app web instalable en el celular y el
comando `klem` para la terminal.

> Proyecto personal (2026). El código se escribió con asistentes de IA bajo mi dirección. Las decisiones son mías:
> qué modelos y cuantizaciones usar para que quepan en 8 GB de VRAM, las instrucciones de cada rol, la comparación de
> modelos con pruebas a ciegas y la optimización de parámetros de llama.cpp.

## Qué hace
- **Un solo endpoint** (`http://localhost:8080/v1`) para la app propia, Cline, SillyTavern, Open WebUI o cualquier
  cliente que hable "OpenAI".
- **Roles y cambio automático de modelo**, con cola de pedidos y ajustes por modelo (contexto, caché KV, MTP, ngram,
  visión). Cada rol tiene sus instrucciones en `orquestador/roles/*.md`.
- **Chat propio** (`/app`): historial, búsqueda, herramientas que corren en el PC (web, archivos, terminal con
  permiso, imágenes, voz), razonamiento plegable, adjuntos, editar/regenerar/detener. Si el celular se desconecta, la
  respuesta sigue y al volver se reengancha.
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
        ├─ llama-server (llama.cpp, CUDA)   un modelo cargado a la vez, se cambia según el pedido
        ├─ ComfyUI                         imágenes / video
        └─ servicios                       voz (TTS), transcripción (Whisper), búsqueda web (SearXNG)
```
Guía técnica detallada de cada carpeta: [AGENTS.md](AGENTS.md).

## Instalar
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
eval "$(klem shell bash)"          # en ~/.bashrc: Ctrl+G convierte lo que escribiste en un comando
```

## Seguridad
- Rechaza pedidos que cambian algo si vienen de otra página web (CSRF) y nombres de host desconocidos (DNS rebinding).
  Solo confía en tu dirección de Tailscale (`urlPublica` u `hostsPermitidos` en `orquestador.json`).
- Con `"accesoRed": true` (celular por wifi) pon `"claveRed": "algo-largo"` y abre una vez `http://IP:8080/app?clave=algo-largo`.
- Las herramientas nunca borran archivos; los comandos que no son de solo lectura piden permiso (app, TUI o celular).

## Pruebas
`.venv/bin/python -m pytest -q tests` y `node tests/markdown.test.js` (también corren en GitHub Actions). No cargan modelos.
