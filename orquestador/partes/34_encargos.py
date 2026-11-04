"""Parte de orquestador.py: encargos para la noche. Dejas un objetivo y sus tareas, y en la manana hay un informe con lo
hecho, lo comprobado y lo pendiente, y un aviso al celular.

Usa la cola de la noche (parte 12) y el autopiloto (parte 04): corre encerrado, con un commit por tarea. El informe vuelve
a correr cada comprobacion al final, asi "completo" significa que paso de verdad, no que el modelo dijo que termino.
Queda en INFORME-ENCARGO.md del proyecto y en registros/encargos/<id>.md (lo muestra la app).

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

COLA_TIPOS = (*COLA_TIPOS, "encargo")


def validar_encargo(ruta: str, objetivo: str, tareas: str) -> str:
    """'' si se puede encargar; si no, por que. Un plan a medias no se pisa: es trabajo del usuario."""
    hc = _hc()
    if not objetivo.strip():
        return "falta el objetivo"
    if not hc.parsear_tareas(tareas):
        return "no entendi las tareas: una por linea, ej '1. Titulo | verificar: pytest -q'"
    esp = hc.Espacio()
    try:
        base = hc._base_proyecto(esp, ruta or ".")
    except ValueError as e:
        return str(e)
    if any(base == r for r in esp.raices):
        return ("falta la carpeta de UN proyecto: toda la zona de trabajo no sirve (el autopiloto haria un solo commit con "
                "todos los proyectos). Indica la carpeta, ej. 'mi-app'")
    plan = hc.leer_plan(esp, str(base))
    if plan and any(t["estado"] in ("pendiente", "en curso") for t in plan.get("tareas", [])):
        return f"{base.name} ya tiene un plan con tareas pendientes: terminalo o quitalo antes"
    return ""


def informe_encargo(it: dict, plan: dict, comprobaciones: dict, nota_final: str) -> tuple[str, str]:
    """(texto del informe, resumen de una linea). Completo = todas hechas y todas con su comprobacion aprobada."""
    tareas = plan.get("tareas", [])
    hechas = [t for t in tareas if t["estado"] == "hecha"]
    sin_probar = [t for t in hechas if comprobaciones.get(t["id"], {}).get("ok") is not True]
    malas = [t for t in hechas if comprobaciones.get(t["id"], {}).get("ok") is False]
    if len(hechas) == len(tareas) and not sin_probar:
        veredicto = "COMPLETO: todas las tareas pasaron su comprobacion."
    elif len(hechas) == len(tareas) and not malas:
        veredicto = f"HECHO SIN COMPROBAR DEL TODO: {len(sin_probar)} tarea(s) sin una comprobacion que corriera."
    else:
        veredicto = f"INCOMPLETO: {len(hechas)} de {len(tareas)} hechas, {len(malas)} no pasaron su comprobacion."
    lin = [f"# Encargo: {plan.get('objetivo', it.get('titulo', ''))}", "", f"**{veredicto}**", "",
           f"Inicio {it.get('inicio', '?')}. Autopiloto: {nota_final}", "", "## Tareas"]
    for t in tareas:
        c = comprobaciones.get(t["id"])
        lin.append(f"- {t['id']}. [{t['estado']}] {t['titulo']}")
        if t.get("nota"):
            lin.append(f"  - Lo que reporto el modelo (no comprobado): {t['nota'][:500]}")
        if not t.get("verificar"):
            lin.append("  - Comprobacion: no tenia")
        elif c:
            lin.append(f"  - Comprobacion `{t['verificar']}`: {'paso' if c['ok'] else 'NO paso' if c['ok'] is False else c['texto']}")
            if c["ok"] is False:
                lin += ["", "```", c["texto"][-1200:], "```", ""]
    pend = [t for t in tareas if t["estado"] != "hecha"]
    if pend:
        lin += ["", "## Pendiente"] + [f"- {t['id']}. {t['titulo']}" for t in pend]
    return "\n".join(lin) + "\n", veredicto


def _comprobar(esp, plan: dict, base: Path) -> dict:
    hc, salida = _hc(), {}
    for t in plan.get("tareas", []):
        cmd = (t.get("verificar") or "").strip()
        if t["estado"] != "hecha" or not cmd:
            continue
        if not hc.comando_verificacion_ok(esp, plan, cmd):
            salida[t["id"]] = {"ok": None, "texto": "no se corrio: el comando necesita permiso"}
            continue
        try:                                 # una comprobacion rota no puede dejar sin informe el trabajo de la noche
            r = esp.ejecutar(cmd, str(base))
        except Exception as e:
            r = f"no se pudo ejecutar: {e}"
        salida[t["id"]] = {"ok": not verificacion_fallo(r), "texto": r}   # el mismo criterio que el autopiloto
    return salida


async def trabajo_encargo(it: dict, d: dict) -> None:
    hc = _hc()
    esp = await asyncio.to_thread(hc.Espacio)
    base = await asyncio.to_thread(hc._base_proyecto, esp, str(d.get("ruta") or "."))
    plan = hc.leer_plan(esp, str(base))
    if plan and plan.get("encargo") == it["id"]:              # al repetirlo sigue donde iba y vuelve a intentar lo que fallo
        for t in plan.get("tareas", []):
            if t["estado"] == "fallida":
                t["estado"] = "pendiente"
        hc.guardar_plan(esp, str(base), plan)
    else:
        problema = await asyncio.to_thread(validar_encargo, str(base), str(d.get("objetivo") or ""), str(d.get("tareas") or ""))
        if problema:
            raise RuntimeError(problema)
        r = hc.crear_plan(esp, str(base), str(d["objetivo"]), str(d["tareas"]), True)
        if r.startswith("Error"):
            raise RuntimeError(r)
        plan = hc.leer_plan(esp, str(base))
        plan["encargo"] = it["id"]
        hc.guardar_plan(esp, str(base), plan)
    await cola._autopiloto(it, {"ruta": str(base), "rol": str(d.get("rol") or "constructor"), "horas": d.get("horas")})
    nota = it.get("mensaje", "")
    plan = hc.leer_plan(esp, str(base))
    comprobaciones = await asyncio.to_thread(_comprobar, esp, plan, base)
    texto, veredicto = informe_encargo(it, plan, comprobaciones, nota)
    carpeta = LOGDIR / "encargos"
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / f"{it['id']}.md").write_text(texto, encoding="utf-8")
    (base / "INFORME-ENCARGO.md").write_text(texto, encoding="utf-8")
    it["mensaje"] = veredicto
    it["archivos"] = [{"nombre": "Informe", "url": f"/api/encargos/{it['id']}/informe"}]
    it["estado"] = "listo" if veredicto.startswith("COMPLETO") else "error"
    await avisos.avisar("Encargo terminado", f"{it['titulo'][:60]}\n{veredicto}", clave=f"encargo-{it['id']}")


@app.post("/api/encargos")
async def api_encargo_nuevo(request: Request):
    d = await request.json()
    ruta, objetivo, tareas = str(d.get("ruta") or "."), str(d.get("objetivo") or ""), str(d.get("tareas") or "")
    problema = await asyncio.to_thread(validar_encargo, ruta, objetivo, tareas)
    if problema:
        return JSONResponse({"error": problema}, status_code=400)
    datos = {"ruta": ruta, "objetivo": objetivo, "tareas": tareas, "rol": str(d.get("rol") or "constructor")}
    if d.get("horas"):
        datos["horas"] = float(d["horas"])
    it = cola.agregar("encargo", datos, objetivo[:120])
    gestor.evento(f"Encargo para la noche: {objetivo[:60]}")
    return {"ok": True, "id": it["id"]}


@app.get("/api/encargos")
async def api_encargos():
    return {"encargos": [{k: v for k, v in x.items() if k != "datos"} for x in cola.items if x["tipo"] == "encargo"][::-1]}


@app.get("/api/encargos/{iid}/informe")
async def api_encargo_informe(iid: str):
    f = LOGDIR / "encargos" / f"{Path(iid).name}.md"
    if not f.is_file():
        return JSONResponse({"error": "todavia no hay informe"}, status_code=404)
    return Response(f.read_text("utf-8"), media_type="text/plain; charset=utf-8")


ESQ_ENCARGAR = _esq(
    "encargar_trabajo", "Deja un trabajo de programacion para la noche: corre solo, sin el usuario, y en la manana hay un "
    "informe con lo comprobado. Usalo solo si el usuario pide dejarlo para despues o para la noche. Cada tarea necesita un "
    "comando que compruebe que quedo bien; sin eso el informe dira que no se comprobo.",
    {"objetivo": _S, "tareas": {"type": "string", "description": "una por linea: '1. Titulo | verificar: comando'"},
     "carpeta": {"type": "string", "description": "carpeta del proyecto, ej. 'mi-app'. Omitela solo si el chat ya tiene una carpeta de proyecto"}},
    ["objetivo", "tareas"])
# la herramienta esta en "archivos": sin esto, "dejalo para la noche" en un chat nuevo no la tenia a mano
PISTAS_HERRAMIENTAS["archivos"] += r"|\b(d[eé]ja\w*|encarg\w*|haz\w*)\b[^.\n]{0,80}\b(esta noche|la noche|de noche)\b"
_esquemas_chat_sin_encargo = esquemas_chat
_grupo_de_sin_encargo = _grupo_de
_ejecutar_herramienta_sin_encargo = ejecutar_herramienta_chat


def esquemas_chat(chat: dict) -> list:                # noqa: F811
    esq = _esquemas_chat_sin_encargo(chat)
    return esq + [ESQ_ENCARGAR] if "archivos" in (chat.get("herramientas") or []) else esq


def _grupo_de(nombre: str) -> str:                    # noqa: F811
    return "archivos" if nombre == "encargar_trabajo" else _grupo_de_sin_encargo(nombre)


async def ejecutar_herramienta_chat(ctx, nombre: str, a: dict) -> tuple[str, list]:    # noqa: F811
    if nombre != "encargar_trabajo":
        return await _ejecutar_herramienta_sin_encargo(ctx, nombre, a)
    objetivo, tareas = str(a.get("objetivo") or ""), str(a.get("tareas") or "")
    ruta = str(a.get("carpeta") or ctx.chat.get("carpeta") or ".")
    problema = await asyncio.to_thread(validar_encargo, ruta, objetivo, tareas)
    if problema:
        return f"Error: {problema}", []
    # queda aprobado para correr sin nadie mirando: eso solo lo decide una persona
    if not await ctx.pedir_permiso("Dejar este trabajo para la noche", f"Carpeta: {ruta}\n{objetivo}\n\n{tareas}"):
        return "El usuario no aprobo el encargo.", []
    it = cola.agregar("encargo", {"ruta": ruta, "objetivo": objetivo, "tareas": tareas, "rol": "constructor"}, objetivo[:120])
    return f"Encargo {it['id']} en la cola: corre en el horario de la noche. Se ve en Trabajos.", []
