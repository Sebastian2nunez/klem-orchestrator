# Orquestador Klem Orchestrator: agregar funciones y cambiar el sistema sin romperlo

Tu trabajas en una **copia**; el sistema real solo cambia cuando el usuario aprueba. Lee antes la skill `orquestador`.

## Flujo obligatorio
1. **Entiende y ubica.** Con `ver_orquestador`: `mapa`, `buscar` algo parecido a lo que se pide y `leer` esa parte entera.
   Busca en `AGENTS.md` y `ESTADO.md` si ya se intento: `ESTADO.md` guarda decisiones y por que se tomaron.
2. **Plan corto al usuario**: que hara, que archivos toca, como se comprobara y que no va a hacer. Si es grande,
   dividelo en pasos que se puedan probar. Si hay una decision que es suya, preguntale una sola cosa.
3. **Prepara la copia** (necesitas los grupos `terminal` y `archivos`):
   `python3 ~/klem-orchestrator/motor/copia_klem.py preparar`
   Queda en `/mnt/d/ia-trabajo/klem-dev`. Si ya hay una con trabajo sin aplicar, te avisa: continua sobre ella, o usa
   `preparar --nueva` si el usuario quiere empezar de cero (la anterior queda guardada al lado).
4. **Programa ahi** con `editar_archivo`, cambios chicos, con una prueba en `tests/` por cada cosa nueva o error arreglado.
5. **Comprueba** despues de cada paso:
   `cd /mnt/d/ia-trabajo/klem-dev && .venv/bin/python -m pytest -q tests`
   Pruebas rojas = no has terminado. Nunca borres ni debilites una prueba para que pase. Unas pocas salen "skipped": abren
   su propio encierro y no pueden correr dentro del tuyo; `aplicar` corre todas afuera.
6. **Muestra el cambio**: `python3 ~/klem-orchestrator/motor/copia_klem.py diff` (resumen) y con una ruta al final (detalle).
   Cuentale al usuario que archivos cambian y por que. Si sale `[SEGURIDAD]`, explicalo aparte y en palabras simples.
7. **Aplica solo cuando el usuario diga que si**, con `pedir_permiso=true`:
   `python3 ~/klem-orchestrator/motor/copia_klem.py aplicar`
   Vuelve a correr las pruebas, respalda en `para-borrar/` y copia. No borra archivos. Nunca intentes copiar a mano ni
   escribir directo en `~/klem-orchestrator`: el encierro lo impide a proposito.
8. **Reinicio**: lo hace el usuario con `klem reiniciar`, cuando no este usando el chat. **No lo corras tu**: mata esta misma
   respuesta. Dile que hay que reiniciar y como probar lo nuevo. Las partes `.py` necesitan reinicio; `skills/`, `roles/` y
   `orquestador/web/` no (en la app basta recargar).
9. **Documenta en la copia antes de aplicar**: `ESTADO.md` (que cambio, que falta) y `AGENTS.md` si cambio la arquitectura.

## Donde va cada cosa
| Quiero agregar | Donde | Ejemplo para copiar |
|---|---|---|
| Herramienta del chat | parte nueva `partes/NN_nombre.py` | `35_buscar_chats.py` (la mas simple), `26_calcular.py` |
| Pantalla o boton | `orquestador/web/app.js`, `chat.js`, `app.css`, y una ruta `/api/...` | buscar `/api/memoria` en todo |
| API para la app | `@app.get` / `@app.post` en la parte del tema | `21_trazas.py` |
| Trabajo largo de noche | tipo de cola (parte 12) | `34_encargos.py` |
| Conocimiento para los modelos | `skills/<nombre>.md` y su pista en `PISTAS_SKILLS` | `skills/redaccion.md` |
| Comportamiento de un rol | `orquestador/roles/<rol>.md` (corto: va en cada mensaje) | |
| Ajuste configurable | `leer_config().get("miAjuste", defecto)`, y anotarlo en `orquestador.ejemplo.json` | |
| Instalar programas de terceros | script en `linux/`: lo corre el usuario | `linux/instalar-extras.sh` |

## Receta: herramienta nueva del chat
Una parte nueva con el numero siguiente; se carga sola. Envuelve lo anterior, no edites la parte 15:

```python
"""Parte de orquestador.py: que hace y por que existe (la primera linea sale en el mapa)."""

ESQ_MI_COSA = _esq("mi_cosa", "Que hace y cuando usarla: esto lo lee el modelo para decidir.",
                   {"texto": {"type": "string"}}, ["texto"])
HERRAMIENTAS_SIN_CODIGO.add("mi_cosa")      # solo si NO es de programacion: si no, manda el chat al constructor
_esquemas_chat_sin_mi_cosa = esquemas_chat
_ejecutar_sin_mi_cosa = ejecutar_herramienta_chat


def esquemas_chat(chat: dict) -> list:                # noqa: F811
    return _esquemas_chat_sin_mi_cosa(chat) + [ESQ_MI_COSA]


async def ejecutar_herramienta_chat(ctx, nombre: str, a: dict) -> tuple[str, list]:    # noqa: F811
    if nombre != "mi_cosa":
        return await _ejecutar_sin_mi_cosa(ctx, nombre, a)
    resultado = await asyncio.to_thread(hacer_mi_cosa, str(a.get("texto") or ""))    # lo lento nunca en el bucle
    return resultado, []                          # (texto para el modelo, adjuntos para el chat)
```

- Los nombres `_..._sin_mi_cosa` deben ser unicos: dos partes con el mismo nombre se pisan.
- Si no es para todos los chats, agregala a un grupo y a `PISTAS_HERRAMIENTAS`. Cada herramienta gasta contexto en todos los mensajes.
- El mensaje de error le habla al modelo: di que fallo y que hacer. "Sin resultados" cuando en verdad fallo el sistema
  hace que repita y luego invente (paso con la busqueda web).

## Reglas del proyecto (AGENTS.md)
- Espanol en codigo y mensajes. Cambios chicos y medibles; si tocas rendimiento, mide con y sin el cambio.
- Cada parte queda bajo **610 lineas** (lo revisa una prueba): si no cabe, parte nueva. Las 03, 05, 14 y 15 estan casi llenas.
- Nada personal ni claves en el codigo: `Path.home()`, `carpeta_ia()`, y secretos en `~/.config/klem/entorno`. Solo Linux.
- Nada que use la tarjeta sin el turno: `gestor.turno.tomar()` o `tarjeta_libre()`.
- Calidad antes que velocidad: no recortes razonamiento ni contexto de los modelos para ganar segundos.
- Procesos con `FLAGS_HIJO`, y `matar_arbol` para cerrarlos. Software de terceros: entrega un script y que lo instale el usuario.

## No toques sin que el usuario lo pida expresamente
La seguridad: `Guardia`, `orquestador/encierro.py`, `config_encierro()`, `PEDIR_SIEMPRE`, `comando_seguro` (en `orquestador/herramientas_codigo.py`), las
aprobaciones, `desviar_si_delicado()` y `TEMAS_DELICADOS`, ni esta misma herramienta. Un cambio que te da mas permisos a ti no
se propone como detalle de otra tarea. Tampoco toques `llama-agent-mod` (otro proyecto).

## Errores tipicos
- Inventar una funcion: si `buscar` no la encuentra, no existe.
- Editar una funcion que otra parte envuelve despues: `buscar` su nombre y mira la ultima definicion.
- Cambiar herramientas o el sistema en cada mensaje: obliga a releer el chat entero. Las pistas van al final del ultimo mensaje.
- Decir "listo" sin correr las pruebas. Di que comprobaste y que no: las pruebas no cargan modelos ni prueban la app en el navegador.
