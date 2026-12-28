"""Avisos al celular (ntfy) y aprobaciones remotas.

- avisar(titulo, texto): manda una notificacion a la app ntfy (gratis) suscrita al tema de orquestador.json
  ("avisos": {"activo", "servidor", "tema"}). El tema se crea solo la primera vez (al azar, largo: nadie lo adivina).
- Aprobaciones: cuando una herramienta necesita permiso (ej. Programador antes de un comando), crea una aprobacion
  aqui; llega al celular con botones Aprobar/Rechazar (funcionan por Tailscale, "urlPublica" en orquestador.json)
  y aparece en la app (pestana Trabajos). Gana la primera respuesta: la del chat, la de la app o la del celular.
  POST /api/aprobaciones {titulo, mensaje} -> {id}; GET /api/aprobaciones; GET /api/aprobaciones/{id};
  POST /api/aprobaciones/{id}/si | /no
- vigilar_evento(texto): el orquestador le pasa cada evento; los importantes (autopiloto, caidas, loops, 3D listo)
  se mandan como aviso, sin repetir el mismo en 10 minutos.
"""
from __future__ import annotations

import asyncio
import re
import secrets
import time
import uuid

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse

D: dict = {}
APROBACIONES: dict[str, dict] = {}
_ultimos: dict[str, float] = {}

IMPORTANTES = [   # (patron del evento, titulo, prioridad 1-5, etiqueta)
    (r"Autopiloto: tarea \d+ fallo", "Autopiloto: una tarea fallo", 4, "warning"),
    (r"Autopiloto: error", "Autopiloto se detuvo por un error", 4, "rotating_light"),
    (r"Autopiloto: .*\(\d+/\d+\)$", "Autopiloto termino", 3, "white_check_mark"),
    (r"se cerro solo|se colgo|No pude liberar el puerto", "El modelo se cayo", 4, "rotating_light"),
    (r"el mismo error aparecio", "Un modelo esta en loop", 3, "repeat"),
    (r"^Supervisor:", "Supervisor", 3, "eyes"),
    (r"Modelo 3D listo|Video H3 listo", "Listo", 2, "tada"),
]


def cfg_avisos() -> dict:
    cfg = D["leer_config"]()
    a = dict(cfg.get("avisos") or {})
    if not a.get("tema"):
        a = {"activo": True, "servidor": "https://ntfy.sh", "tema": "klem-" + secrets.token_urlsafe(12).lower()
             .replace("_", "x").replace("-", "y")}
        D["guardar_config"]({"avisos": a})
    return a


async def avisar(titulo: str, texto: str, prioridad: int = 3, etiqueta: str = "", acciones: list | None = None,
                 clave: str = "") -> bool:
    a = cfg_avisos()
    if not a.get("activo"):
        return False
    clave = clave or titulo
    if not acciones and time.time() - _ultimos.get(clave, 0.0) < 600:
        return False
    _ultimos[clave] = time.time()
    base = str(D["leer_config"]().get("urlPublica") or "").rstrip("/")
    cuerpo = {"topic": a["tema"], "title": titulo[:120], "message": texto[:900], "priority": int(prioridad)}
    if etiqueta:
        cuerpo["tags"] = [etiqueta]
    if base:
        cuerpo["click"] = base + "/app#trabajos"
    if acciones:
        cuerpo["actions"] = acciones
    try:
        async with httpx.AsyncClient(timeout=10) as cli:
            r = await cli.post(str(a.get("servidor") or "https://ntfy.sh").rstrip("/"), json=cuerpo)
        return r.status_code < 300
    except Exception:
        return False


def vigilar_evento(texto: str) -> None:
    for patron, titulo, prio, etiqueta in IMPORTANTES:
        if re.search(patron, texto):
            try:
                asyncio.get_running_loop().create_task(avisar(titulo, texto, prio, etiqueta, clave=patron))
            except RuntimeError:
                pass
            return


def aviso_pc(titulo: str, texto: str, urgente: bool = True) -> None:
    """28-10: en el PC no sonaba nada al pedir permiso y la notificacion chica se pasaba. Sonido (paplay) + notificacion
    de escritorio (D-Bus); urgente = queda hasta que el usuario la cierre. Sin esperar: no frena al orquestador.
    "avisos": {"pc": false} lo apaga; {"sonidoPC": false} deja la notificacion sin sonido."""
    import subprocess
    import os
    if os.environ.get("PYTEST_CURRENT_TEST"):          # las pruebas crean aprobaciones: que no suenen
        return
    cfg = cfg_avisos()
    if cfg.get("pc") is False:
        return
    import plataforma
    if plataforma.WINDOWS:
        try:
            import escritorio_win
            if plataforma.hay_sesion_grafica():
                escritorio_win.aviso(titulo, texto, bool(cfg.get("sonidoPC", True)), urgente)
        except OSError:
            pass
        return
    sonido = "/usr/share/sounds/freedesktop/stereo/" + ("dialog-warning.oga" if urgente else "complete.oga")
    try:
        if cfg.get("sonidoPC", True):
            subprocess.Popen(["paplay", sonido], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.Popen(["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
                          "--object-path", "/org/freedesktop/Notifications", "--method",
                          "org.freedesktop.Notifications.Notify", "Klem Orchestrator", "0",
                          "dialog-warning" if urgente else "dialog-information", titulo[:120], texto[:300], "[]",
                          "{'urgency': <byte %d>}" % (2 if urgente else 1), "0" if urgente else "10000"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def nueva_aprobacion(titulo: str, mensaje: str) -> dict:
    for k in [k for k, v in APROBACIONES.items() if time.time() - v["t"] > 3600]:
        APROBACIONES.pop(k, None)
    ap = {"id": uuid.uuid4().hex[:10], "titulo": titulo[:120], "mensaje": mensaje[:1500], "estado": "pendiente",
          "t": time.time(), "hora": time.strftime("%H:%M:%S")}
    APROBACIONES[ap["id"]] = ap
    base = str(D["leer_config"]().get("urlPublica") or "").rstrip("/")
    acciones = None
    if base:
        acciones = [{"action": "http", "label": "Aprobar", "url": f"{base}/api/aprobaciones/{ap['id']}/si",
                     "method": "POST", "clear": True},
                    {"action": "http", "label": "Rechazar", "url": f"{base}/api/aprobaciones/{ap['id']}/no",
                     "method": "POST", "clear": True}]
    D["evento"](f"Aprobacion pendiente: {titulo}")
    aviso_pc("Klem necesita tu permiso", f"{titulo}. Aprueba en la app (chat o Trabajos) o en el celular.")
    # ntfy.sh es un servidor publico: el comando y la carpeta no salen del PC salvo "avisos": {"detalle": true}.
    # Tocando el aviso se abre la app (pestana Trabajos, por Tailscale) con el detalle completo.
    detalle = mensaje if cfg_avisos().get("detalle") else (
        "Toca el aviso para ver el detalle en la app antes de aprobar." if base else
        "Revisa el detalle en la app (pestana Trabajos) o en el chat.")
    try:
        asyncio.get_running_loop().create_task(
            avisar("Necesito tu permiso: " + titulo, detalle, 4, "raised_hand", acciones, clave=ap["id"]))
    except RuntimeError:
        pass
    return ap


def instalar(app, **dep) -> None:
    D.update(dep)

    @app.get("/api/avisos")
    async def api_avisos():
        a = cfg_avisos()
        return {"activo": bool(a.get("activo")), "servidor": a.get("servidor"), "tema": a.get("tema"),
                "suscribir": f"{str(a.get('servidor')).rstrip('/')}/{a.get('tema')}",
                "urlPublica": D["leer_config"]().get("urlPublica", "")}

    @app.post("/api/avisos")
    async def api_avisos_cambiar(request: Request):
        d = await request.json()
        a = cfg_avisos()
        if "activo" in d:
            a["activo"] = bool(d["activo"])
        D["guardar_config"]({"avisos": a})
        return {"ok": True, "activo": a["activo"]}

    @app.post("/api/avisos/probar")
    async def api_avisos_probar():
        ok = await avisar("Klem Orchestrator", "Prueba de aviso: si ves esto, los avisos funcionan.", 3, "bell",
                          clave=str(time.time()))
        return {"ok": ok}

    @app.get("/api/aprobaciones")
    async def api_aprobaciones():
        return {"pendientes": [v for v in APROBACIONES.values() if v["estado"] == "pendiente"],
                "recientes": sorted(APROBACIONES.values(), key=lambda v: -v["t"])[:10]}

    @app.post("/api/aprobaciones")
    async def api_aprobacion_nueva(request: Request):
        d = await request.json()
        return nueva_aprobacion(str(d.get("titulo") or "Permiso"), str(d.get("mensaje") or ""))

    @app.get("/api/aprobaciones/{aid}")
    async def api_aprobacion(aid: str):
        ap = APROBACIONES.get(aid)
        return ap if ap else JSONResponse({"error": "no existe"}, status_code=404)

    @app.post("/api/aprobaciones/{aid}/{resp}")
    async def api_aprobacion_responder(aid: str, resp: str):
        ap = APROBACIONES.get(aid)
        if not ap:
            return JSONResponse({"error": "no existe (o ya vencio)"}, status_code=404)
        if ap["estado"] == "pendiente":
            ap["estado"] = "si" if resp in ("si", "sí", "aprobar", "1", "true") else "no"
            D["evento"](f"Aprobacion '{ap['titulo']}': {'aprobada' if ap['estado'] == 'si' else 'rechazada'}")
        return {"ok": True, "estado": ap["estado"]}
