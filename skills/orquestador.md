# Orquestador Klem Orchestrator: como funciona este sistema por dentro (explicar, diagnosticar, entender que paso)

Tu corres dentro de este sistema. Esta guia es el mapa; la verdad esta en el codigo y en el estado real.
**Nunca respondas de memoria sobre ti mismo:** consulta con `ver_orquestador` y di lo que devolvio.

| accion de `ver_orquestador` | para que |
|---|---|
| `estado` | modelo cargado, VRAM/RAM, contexto usado, servicios, pedido en curso, eventos |
| `trazas` | ultimos pedidos: que rol, que modelo, cuanto tardo cada etapa |
| `errores` / `log_modelo` | final de `registros/errores.log` y del log de llama-server |
| `config` | `orquestador.json` con las claves tapadas (roles, ajustes) |
| `mapa` | todas las partes con su resumen, siempre al dia |
| `buscar` / `leer` | buscar texto y leer archivos del codigo (`ruta` relativa, ej. `orquestador/partes/05_proxy.py`) |

Documentacion: `leer` de `AGENTS.md` (arquitectura completa). `ESTADO.md` pesa 120 KB: usa `buscar`, no lo leas entero.
Los chats, los registros con conversaciones y las configuraciones reales NO se pueden leer por esta herramienta: es a proposito.

## Que es
Un PC con una RTX 5060 de 8 GB donde cabe **un modelo grande a la vez**. El orquestador (FastAPI, puerto 8080,
servicio `klem` de systemd de usuario) expone una API compatible con OpenAI, decide que modelo tener cargado en
llama-server (puerto 8081, con clave aleatoria) y turna la tarjeta con ComfyUI (imagen), FreeVideo (video H3) y voz.

`orquestador/orquestador.py` no tiene logica: ejecuta `orquestador/partes/NN_*.py` en orden en **un solo espacio de
nombres**, como si fueran un archivo. Por eso las partes no se importan entre si, y una parte puede **envolver** una funcion
de otra anterior redefiniendola con el mismo nombre. Si buscas quien hace algo, puede haber varias definiciones: manda la ultima.

## El viaje de un mensaje en el chat de la app
1. `POST /api/chats/{id}/enviar` guarda el mensaje y lanza `responder()` en segundo plano (parte 14). La app sigue los
   eventos por SSE (`/seguir`), asi que cerrar la pagina no corta la respuesta.
2. `responder()` es el bucle: pide al modelo -> corre herramientas con `ejecutar_herramienta_chat()` -> repite hasta
   una respuesta sin herramientas. En cada paso recalcula las herramientas con `grupos_efectivos()` y `esquemas_chat()`.
3. Cada paso al modelo pasa por el propio `/v1/chat/completions` -> `_proxy()` (parte 05):
   - `auto` -> `elegir_rol()` elige rol por el texto y las herramientas. `desviar_si_delicado()` (parte 27) saca
     de los modelos sin filtros todo lo de plata, salud, legal y datos sensibles.
   - `gestor.turno.tomar()` hace la cola (uno a la vez). `gestor.asegurar()` descarga lo que este y carga el modelo.
   - `agregar_contexto_sistema()` suma `contexto-sistema.md` y `roles/<rol>.md`. `ajustar_contexto()` recorta si no cabe.
   - se reenvia a llama-server y queda una fila en `registros/pedidos.jsonl`.

## Elegir rol en "auto" (el orden importa, parte 03)
tarea interna -> el modelo cargado · pide revision -> revisor · pide plan -> arquitecto · trae herramientas de
programacion -> constructor · texto de codigo -> constructor · letras de canciones y preguntas sobre este sistema ->
constructor · trae la web -> investigador · resto -> chat (sin filtros, solo conversa). Los roles reales: `config`.

Para explicar este mismo mensaje no supongas: en `estado`, `actual.pide` dice que pidio el chat y por que se eligio ese modelo. Los chats de la app van en `auto` salvo que el usuario elija un modelo.

**Cambiar de rol puede cambiar de modelo y eso cuesta**: recarga (~35 s) y releer el chat. Mirando `trazas`:
`causaCarga` dice por que se recargo; `releyo` cuantos tokens releyo; `recorte` si se omitio parte del chat.

## Herramientas del chat (parte 15 y siguientes)
Vienen en grupos (`GRUPOS_CHAT`). Con "auto", `PISTAS_HERRAMIENTAS` las activa segun el texto, y el modelo pide mas con
`activar_herramientas`. Son acumulativas por chat: si cambian, llama.cpp relee todo porque van al inicio del prompt.
Las guias (`skills/`) se leen con `ver_skill`; `pista_skills()` agrega al ultimo mensaje una pista cuando el tema calza.

## Permisos: que puedes hacer y que no
- Archivos: solo las carpetas de `programador.json` (hoy `/mnt/d/ia-trabajo`). Nunca se borra: se respalda antes de editar.
- Comandos sin aprobacion de una persona corren en el encierro (`orquestador/encierro.py`): sin escribir fuera de proyectos,
  `/tmp` y caches, y **sin conexion a los puertos del orquestador ni del modelo**. Por eso `curl localhost:8080` falla
  desde `ejecutar_comando`: usa `ver_orquestador`. No es un error que debas rodear.
- Lo aprobado (`pedir_permiso=true`) corre fuera del encierro. `PEDIR_SIEMPRE` (sudo, instalar, git push...) pregunta aunque el chat este en automatico.
- `Guardia` (parte 02) protege la API de otros sitios y equipos.

## Como diagnosticar "por que paso X"
| Sintoma | Mira primero | Causa tipica |
|---|---|---|
| Tardo mucho | `trazas`: la etapa mas alta | `carga`: cambio de modelo. `cola`: otro pedido. `primerToken` alto: releyo el chat |
| Se olvido de algo | `trazas`: `recorte` | el chat no cabia en el contexto |
| Modelo equivocado | `trazas`: `pide` trae el motivo | las reglas de `elegir_rol()` |
| Se corto la respuesta | `errores` y `log_modelo` | llama-server se cayo o se quedo sin memoria |
| Herramienta rara o sin resultados | `buscar` el mensaje exacto y lee la funcion | leer el mensaje como falla real del sistema |
| No usa una herramienta | `buscar` en `PISTAS_HERRAMIENTAS` | el grupo no se activo |

Metodo: mira el dato, lee el codigo que lo produce, y recien ahi explica. Separa lo que viste de lo que supones y cita
archivo y funcion. Si no encontraste la causa, dilo: no la adivines.

## Para cambiarlo
Si el usuario quiere agregar o cambiar algo: lee la skill `orquestador-cambios` antes de tocar nada.
