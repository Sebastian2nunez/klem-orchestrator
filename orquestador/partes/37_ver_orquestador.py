"""Parte de orquestador.py: herramienta ver_orquestador, para que los modelos vean su propio estado y su codigo (solo lectura).

02-11: la documentacion les decia "lee AGENTS.md", pero sus herramientas solo ven las carpetas de programador.json, y el
encierro les corta el puerto del orquestador: respondian de memoria sobre si mismos. Esto corre fuera del encierro, asi
que solo entrega una lista cerrada: nada de chats, conversaciones guardadas, configuraciones reales ni claves.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

VO_EXTENSIONES = {".py", ".md", ".html", ".js", ".css", ".sh", ".service", ".timer", ".txt", ".webmanifest"}
VO_CARPETAS_FUERA = {".git", ".venv", "__pycache__", ".pytest_cache", "datos", "registros", "cola", "cache-web", "para-borrar",
                     "searxng", "docs", "laboratorio", "pruebas", "conversion", "node_modules"}
VO_CLAVE_TAPADA = re.compile(r"(?i)clave|token|key|secret|pass|^tema$|urlPublica|^servidor$")
VO_MAX = 12000

ESQ_VER_ORQUESTADOR = _esq(
    "ver_orquestador", "Mira este sistema por dentro, en solo lectura: usala para cualquier pregunta sobre ti, el orquestador, "
    "por que paso algo o como agregarle una funcion, en vez de responder de memoria. accion: estado (modelo, memoria, pedido en "
    "curso), trazas (ultimos pedidos y tiempos), errores, log_modelo, config, mapa (todas las partes), buscar (usa texto), "
    "leer (usa ruta relativa, ej. AGENTS.md; desde y lineas para seguir). Guias: skills orquestador y orquestador-cambios.",
    {"accion": {"type": "string", "enum": ["estado", "trazas", "errores", "log_modelo", "config", "mapa", "buscar", "leer"]},
     "texto": _S, "ruta": _S, "desde": {"type": "integer"}, "lineas": {"type": "integer"}}, ["accion"])
HERRAMIENTAS_SIN_CODIGO.add("ver_orquestador")


def vo_permitido(f: Path) -> bool:
    """Solo codigo y documentacion del repositorio. Los .json reales llevan configuracion privada."""
    try:
        rel = f.resolve().relative_to(KLEM.resolve())
    except ValueError:
        return False
    if set(rel.parts) & VO_CARPETAS_FUERA or not f.is_file():
        return False
    if ".antes-" in f.name or f.name.startswith(".env") or f.name == "entorno":
        return False
    return f.suffix in VO_EXTENSIONES or f.name.endswith((".ejemplo.json", ".ejemplo"))


def vo_leer(ruta: str, desde: int = 1, lineas: int = 250) -> str:
    f = (KLEM / str(ruta or "").strip()).resolve()
    if not vo_permitido(f):
        return (f"No puedo leer '{ruta}': esta herramienta solo entrega codigo y documentacion del repositorio. Los chats, "
                "registros y configuraciones reales quedan fuera a proposito. Usa accion=config para ver los ajustes.")
    filas = f.read_text(encoding="utf-8", errors="replace").splitlines()
    desde = max(1, desde)
    trozo, total = [], 0
    for i, fila in enumerate(filas[desde - 1:desde - 1 + max(1, min(lineas, 400))], desde):
        total += len(fila) + 8
        if total > VO_MAX and trozo:
            break
        trozo.append(f"{i}\t{fila[:1500]}")
    ultima = desde + len(trozo) - 1
    pie = f"\n[{ultima} de {len(filas)} lineas; sigue con desde={ultima + 1}]" if ultima < len(filas) else f"\n[fin: {len(filas)} lineas]"
    return "\n".join(trozo) + pie


def vo_buscar(texto: str, limite: int = 40) -> str:
    t = str(texto or "").strip().lower()
    if len(t) < 2:
        return "Falta 'texto': lo que quieres buscar, tal cual aparece en el codigo."
    filas: list[str] = []
    for f in sorted(KLEM.rglob("*")):
        if len(filas) >= limite:
            break
        if not vo_permitido(f):
            continue
        for i, fila in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if t in fila.lower():
                filas.append(f"{f.relative_to(KLEM)}:{i}: {fila.strip()[:170]}")
                if len(filas) >= limite:
                    break
    if not filas:
        return f"'{texto}' no aparece en el codigo ni en la documentacion. Si era una funcion, no existe con ese nombre."
    return "\n".join(filas) + (f"\n[mostrando las primeras {limite}: busca algo mas exacto]" if len(filas) >= limite else "")


def vo_mapa() -> str:
    filas = []
    for f in sorted((KLEM / "orquestador" / "partes").glob("*.py")):
        texto = f.read_text(encoding="utf-8", errors="replace")
        primera = texto.lstrip('"\' \n').split("\n", 1)[0].removeprefix("Parte de orquestador.py:").strip()
        filas.append(f"{f.name} ({texto.count(chr(10))} lineas): {primera[:150]}")
    return "\n".join(filas) + "\nMas detalle: accion=leer ruta=AGENTS.md"


def vo_tapar(x):
    if isinstance(x, dict):
        return {k: "***" if VO_CLAVE_TAPADA.search(str(k)) and not isinstance(v, (dict, list)) else vo_tapar(v) for k, v in x.items()}
    return [vo_tapar(v) for v in x] if isinstance(x, list) else x


def vo_config() -> str:
    cfg = dict(leer_config())
    actual = (gestor.modelo or {}).get("id") if gestor else None
    ajustes = cfg.pop("ajustes", {}) or {}
    cfg["ajustes(del modelo cargado)"] = {actual: ajustes.get(actual)} if actual else {}
    return json.dumps(vo_tapar(cfg), ensure_ascii=False, indent=1)[:VO_MAX]


def vo_final_log(nombre: str, lineas: int = 60) -> str:
    try:
        filas = (LOGDIR / nombre).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return f"No hay {nombre} (sin registros todavia)."
    return f"Final de registros/{nombre}, modificado {time.strftime('%Y-%m-%d %H:%M', time.localtime((LOGDIR / nombre).stat().st_mtime))}:\n" \
        + "\n".join(x[:300] for x in filas[-lineas:])


async def vo_estado() -> str:
    d = await api_estado()
    d = d if isinstance(d, dict) else json.loads(bytes(d.body))
    claves = ("modelo", "estado", "detalle", "esperando", "actual", "vram", "ram", "contexto", "servicios", "modo", "autopiloto", "avisosConfig")
    salida = {k: d.get(k) for k in claves}
    salida["eventos"] = (d.get("eventos") or [])[:12]
    salida["aprobacionesPendientes"] = len(d.get("aprobaciones") or [])
    return json.dumps(salida, ensure_ascii=False, indent=1)[:VO_MAX]


def vo_trazas() -> str:
    filas = leer_trazas(15)
    return json.dumps({"medianas": resumen_trazas(leer_trazas(100)), "ultimos": filas}, ensure_ascii=False)[:VO_MAX]


async def ver_orquestador(a: dict) -> str:
    accion = str(a.get("accion") or "").strip()
    if accion == "estado":
        return await vo_estado()
    if accion == "trazas":
        return await asyncio.to_thread(vo_trazas)
    if accion == "errores":
        return await asyncio.to_thread(vo_final_log, "errores.log")
    if accion == "log_modelo":
        return await asyncio.to_thread(vo_final_log, "modelo.log", 40)
    if accion == "config":
        return vo_config()
    if accion == "mapa":
        return await asyncio.to_thread(vo_mapa)
    if accion == "buscar":
        return await asyncio.to_thread(vo_buscar, a.get("texto"))
    if accion == "leer":
        try:
            desde, lineas = int(a.get("desde") or 1), int(a.get("lineas") or 250)
        except (TypeError, ValueError):
            desde, lineas = 1, 250
        return await asyncio.to_thread(vo_leer, a.get("ruta"), desde, lineas)
    return "accion no valida. Usa: estado, trazas, errores, log_modelo, config, mapa, buscar, leer."


_esquemas_chat_sin_ver_orq = esquemas_chat
_ejecutar_sin_ver_orq = ejecutar_herramienta_chat


def esquemas_chat(chat: dict) -> list:                # noqa: F811
    return _esquemas_chat_sin_ver_orq(chat) + [ESQ_VER_ORQUESTADOR]


async def ejecutar_herramienta_chat(ctx, nombre: str, a: dict) -> tuple[str, list]:    # noqa: F811
    if nombre != "ver_orquestador":
        return await _ejecutar_sin_ver_orq(ctx, nombre, a)
    ctx.aviso(f"Revisando el orquestador: {str(a.get('accion'))[:30]}")
    return await ver_orquestador(a), []
