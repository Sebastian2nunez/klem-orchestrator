# Klem en Windows

Corre directo en Windows, sin WSL ni Docker, con el mismo código que en Linux.

## Instalar
1. Python 3.10 o más nuevo (`winget install Python.Python.3.12` si no lo tienes) y el driver de NVIDIA.
2. Doble clic en `windows\instalar.cmd`. No pide administrador. Arma `.venv`, busca tus `.gguf` y tu `llama-server.exe`, y agrega el
   comando `klem` a tu PATH. Si tus modelos están en una carpeta rara: `windows\instalar.cmd --modelos "E:\mis modelos"`.
3. Si dice que falta `llama-server`:
   - `windows\instalar-extras.cmd llama` baja el oficial con CUDA. No lee los Bonsai `PTQ1_0`.
   - `windows\compilar-llama.cmd URL CARPETA` compila el fork que sí los lee (Git, Visual Studio Build Tools con C++ y CUDA Toolkit
     12.8 o más nuevo). Después corre `instalar.cmd` otra vez.

Se puede correr de nuevo cuando quieras: no pisa una configuración que ya exista.

## Usar
| Qué | Cómo |
|---|---|
| Abrir | `windows\Abrir Klem.cmd`, o `klem iniciar` y `klem abrir` |
| Cerrar | `windows\Cerrar Klem.cmd`, o `klem detener`. Guarda la memoria del modelo y suelta la tarjeta |
| Que abra solo al iniciar sesión | `klem autoarranque on` (y `off`) |
| Ver cómo está | `klem estado`, `klem log -f`, `klem errores` |
| Entrar desde el celular en la misma wifi | `klem red on` y `klem reiniciar`. Muestra la dirección con su clave |
| Respaldo diario de chats y configuración | `klem respaldar --activar` |
| Partes opcionales (voz, ComfyUI, cálculos...) | `windows\instalar-extras.cmd` muestra la lista |

Las variables (carpetas, puertos, binarios) van en `%APPDATA%\Klem\entorno`. El registro queda en `orquestador\registros\orquestador.log`.

El puerto de Klem es el 8080, el mismo que usan Basalt y un `llama-server` abierto a mano: cierra el otro antes, o cambia `ORQ_PUERTO` en
`entorno`.

## Tu Qwen4 de Basalt en Klem
Klem no vuelve a bajar nada ni cambia tu `basalt_config.json`: guarda una copia y con ella abre y cierra Basalt solo.
```bat
rem 1. Busca Basalt y agrega sus modelos. No hace falta tenerlo abierto
klem basalt adoptar
rem 2. Cierra Basalt (usa el mismo puerto, y los dos no caben en la tarjeta) y prueba:
klem iniciar
rem    "adoptar" muestra el nombre de cada uno; alcanza con una parte que no se repita
klem cargar basalt-qwen4
rem 3. Afinar: VRAM libre y borrador, de a uno. Unas 8 cargas
klem basalt afinar
rem 4. A ciegas contra tu Tiel-Coder y tu Bonsai
klem basalt comparar
rem 5. Solo si gana. "klem basalt volver" lo deshace
klem basalt principal
```
- El contexto queda como lo tienes: ni `adoptar` ni `afinar` lo tocan.
- Desde ahí ábrelo con Klem, no con el acceso directo de Basalt. Lo que apuntaba a `http://127.0.0.1:8080/v1` sigue contestando, ahora por
  Klem, y `POST /unload` también libera la tarjeta. Lo que Klem no tiene es la API de Anthropic (`/v1/messages`) ni la página de Basalt.
- `klem basalt laboratorio probar` va más allá de `afinar`: RAM fijada, tráfico por el bus PCIe, lectura de textos largos y charlas de 100 mil
  tokens. Deja lo que gana en `laboratorio/basalt/basalt_config.ganador.json`; para usarlo, `klem basalt adoptar` con esa ruta.
- Antes de actualizar Basalt: `klem basalt laboratorio version "CARPETA NUEVA"` mide las dos versiones con tu misma configuración.
- Si actualizas Basalt, cambia de carpeta: corre `klem basalt adoptar` otra vez. Lo afinado se conserva.
- Basalt guarda los expertos que no caben en la tarjeta en la RAM. Si falta, los lee del disco y se arrastra: `afinar` lo avisa. Por eso
  Klem no llena la RAM con otros modelos mientras Basalt está cargado.
- Al cambiar de modelo, Basalt relee la conversación. Tiene una opción para guardarla en disco (`conversation-cache-disk-mib`, en
  tu `basalt_config.json`): pruébala midiendo y vuelve a correr `adoptar`.
- La visión se prende y apaga en Sistema. Apagada deja más VRAM.
- Si Basalt está en otra carpeta: `klem basalt adoptar "RUTA\basalt_config.json"`, o `ORQ_BASALT_DIR` en `entorno`.

## Tu gpu.py y Klem: una sola fila para la tarjeta
Si lanzas Blender, ComfyUI u otros scripts con un `gpu.py` que tiene su propia cola (`run`, `esperar`, `worker`), Klem puede repartir la
tarjeta entre esos trabajos y sus modelos:
```bat
rem agrega un bloque al final de ese archivo y deja una copia del original al lado. Sin ruta, lo busca
klem trabajos adaptar "RUTA\gpu.py"
rem que corre ahora y cuánto se ganó
klem trabajos
rem lo deja como estaba
klem trabajos deshacer "RUTA\gpu.py"
```
- **Los comandos no cambian** y los trabajos los sigue corriendo `gpu.py`. Klem solo le presta la tarjeta: no recibe el comando, así que el
  chat no gana una forma de correr cosas sin preguntarte. Con Klem cerrado, `gpu.py` usa su propia cola como antes.
- **Los trabajos seguidos comparten el turno**: el modelo sale una vez y vuelve al final, y ComfyUI no se vacía entre uno y otro.
- **Un trabajo que ya empezó no se corta.** Si preguntas algo mientras corre, Klem contesta cuando termina. El siguiente pasa antes que tú
  solo si por las veces anteriores se sabe que alcanza dentro de `esperaMaxChat` (90 segundos desde que preguntaste).
- **El modelo se queda** cuando el trabajo cabe al lado. Klem lo decide con lo que ocupó ese tipo de trabajo las veces anteriores; las dos
  primeras veces, y siempre con ComfyUI, lo saca.
- **Vuelve cuando hay RAM.** Basalt cargado con poca RAM libre lee del disco y se queda lento. Klem espera hasta 2 minutos a tener unos
  22 GB libres (en un PC de 32) o lo que ese modelo soltó al salir, si es más.
- Para medir la diferencia: `klem trabajos modo simple` descarga y carga en cada trabajo, `klem trabajos modo afinado` es lo normal, y
  `klem trabajos` muestra los dos lado a lado.
- Se ajusta en `orquestador.json`: `"trabajosGpu": {"esperaMaxChat": 90, "colchon": 25, "ramModeloGB": 0}`. `colchon` son los segundos que
  espera por otro trabajo antes de volver a cargar el modelo; si después de ese script nunca viene otro, no espera.

## Página de esperas
`http://localhost:8080/esperas` (también en Sistema > Pedidos, y en Más desde el celular): cuánto esperas por semana y en qué, qué cambio
de modelo cuesta más y cuántas recargas ahorró la fila compartida. Se llena sola con el uso.
`klem esperas exportar esperas.csv` o `esperas.sqlite` deja una fila por pedido o trabajo, solo con tiempos y nombres de modelos.

## Lo que cambia respecto de Linux
- **Los comandos siempre preguntan.** En Linux el modelo corre comandos encerrado y sin preguntar. Windows no trae un encierro igual,
  así que ves el comando exacto y decides, también en modo automático y en los trabajos de noche (sin respuesta en 5 minutos, no
  corre). Editar archivos del proyecto y las cuentas simples siguen sin preguntar. Se puede soltar con
  `"encierro": {"sinEncierro": true}` en `orquestador.json`, pero ahí un comando del modelo toca todo lo que tú puedes tocar.
- **La terminal es PowerShell**, y el modelo lo sabe (`skills\windows-sistema.md`).
- **La VRAM no da error cuando se llena**: el driver usa RAM y todo va mucho más lento. El optimizador lo detecta por la velocidad y
  `klem medir` muestra cuánta RAM prestó.
- **Qué hay en RAM se estima**: Windows no lo dice, así que Klem lee unos pedacitos al azar y mira si llegan a velocidad de RAM.
- **Control por voz**: funciona, pero mientras Klem habla no te escucha (falta la cancelación de eco), así que no se la puede interrumpir.
- **No están**: el instalador de FreeVideo (si ya lo tienes, pon su carpeta en `"windows": {"freevideoDir": "..."}`), SearXNG (la
  búsqueda web usa DuckDuckGo o la API de Brave) y ClamAV (lo reemplaza Defender).

## Si usas Strata en vez de Basalt
Klem no vuelve a bajar nada: usa el Strata y el archivo que ya tienes.
```bat
rem 1. Abre Qwen4 en Strata como siempre y, con el modelo andando:
klem strata adoptar
rem 2. Cierra Strata (los dos no caben en la tarjeta) y prueba:
klem iniciar
klem cargar strata
rem 3. Afinar: VRAM libre, MTP y contexto, de a uno. Unas 10 cargas
klem strata afinar
rem 4. A ciegas contra tu Tiel-Coder y tu Bonsai
klem strata comparar
rem 5. Solo si gana. "klem strata volver" lo deshace
klem strata principal
```
- Si un modelo de los roles no está en este PC, `adoptar` pone a Qwen4 en ese lugar para que Klem arranque; `volver` también lo deshace.
- El revisor sigue siendo otro modelo: una segunda opinión sirve más si no es del mismo.
- Si actualizas Strata, repite el paso 1.
- `klem cargar` acepta parte del nombre. `klem strata detectar` muestra lo que encuentra, sin cambiar nada.

## Afinar
Lo que se midió en Linux es solo el punto de partida: Windows deja menos VRAM libre. Lo que afines aquí queda en la sección
`"windows"` de cada modelo y no toca lo de Linux.
```bat
klem medir --etiqueta antes
rem Sistema > Optimizar en la app, o cambia un ajuste
klem medir --etiqueta despues
```
La segunda muestra la diferencia en carga, lectura, escritura, VRAM y RAM. Menos de 3 % es ruido. Cosas que vale la pena medir, de a una:
- cerrar el navegador y Discord (cuánta VRAM devuelven), o conectar el monitor a otra tarjeta;
- en el panel de NVIDIA, "Política de respaldo de sysmem de CUDA" en "Preferir no usar" para `llama-server.exe`: en vez de ponerse
  lento sin avisar, falla, y Klem lo dice;
- `sinMmap` sí o no en los modelos que caben enteros;
- una exclusión de Defender para la carpeta de modelos: solo si `klem medir` muestra una carga más corta. Baja un poco la protección.
