"""Las esperas por semana, a partir de registros/pedidos.jsonl (chat, imagen, video, 3D y trabajos de otros programas). Solo tiempos y
nombres de modelos: nunca lo que se escribio ni lo que hacia un trabajo. Lo usan la pagina /esperas (parte 42) y  klem esperas."""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
import sqlite3
import statistics
from pathlib import Path

COLUMNAS = {"inicio": "TEXT", "semana": "TEXT", "clase": "TEXT", "modelo": "TEXT", "antes": "TEXT", "estado": "TEXT", "cola_s": "REAL",
            "carga_s": "REAL", "leer_s": "REAL", "escribir_s": "REAL", "trabajo_s": "REAL", "total_s": "REAL", "tokens": "INTEGER",
            "hubo_carga": "INTEGER", "recarga_ahorrada": "INTEGER"}
ETAPAS = ("cola_s", "carga_s", "leer_s", "escribir_s")


def clase_de(motivo: str) -> str:
    """De que es un uso de la tarjeta que no es chat, segun el motivo con que se pidio el turno."""
    m = motivo.lower()
    for patron, clase in ((r"3d", "3D"), (r"video", "video"), (r"voz|habla", "voz"), (r"comfy|imagen|foto", "imagen")):
        if re.search(patron, m):
            return clase
    return "otro"


def _antes(x: dict, nombres: dict) -> str:
    """Que habia en la tarjeta cuando hubo que cargar. Sin copiar el texto del evento, que puede nombrar un trabajo."""
    c = str(x.get("causaCarga") or "")
    if c.startswith("estaba "):
        return nombres.get(c[7:], c[7:])
    if x.get("trasTrabajo"):
        return "un trabajo de la tarjeta"
    if "recien arrancado" in c:
        return "Klem recién abierto"
    if ": descargo" in c.lower():
        clase = clase_de(c)
        return "un trabajo de la tarjeta" if clase == "otro" else clase
    return "nada cargado"


def leer(registros: Path, nombres: dict | None = None) -> list[dict]:
    """Una fila por pedido o trabajo, con las COLUMNAS, de la mas vieja a la mas nueva."""
    filas = []
    for f in (registros / "pedidos.anterior.jsonl", registros / "pedidos.jsonl"):
        try:
            lineas = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for linea in lineas:
            try:
                x = json.loads(linea)
                cuando = dt.datetime.fromisoformat(x.get("inicio") or f"{x['fecha']}T{x['hora']}")
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            n = lambda k: float(x[k]) if isinstance(x.get(k), (int, float)) else None
            chat = not x.get("clase")
            leyo = [v for v in (n("preparar"), n("primerToken")) if v is not None] if chat else []
            carga = (n("carga") or 0) if chat else None
            filas.append({
                "inicio": cuando.isoformat(sep=" ", timespec="seconds"), "semana": (cuando - dt.timedelta(days=cuando.weekday())).date().isoformat(),
                "clase": "chat" if chat else x["clase"], "modelo": x.get("modelo") if chat else None,
                "antes": _antes(x, nombres or {}) if (carga or 0) > 1 else None, "estado": x.get("estado") or ("listo" if not x.get("codigo") else "error"),
                "cola_s": n("cola"), "carga_s": carga, "leer_s": round(sum(leyo), 2) if leyo else None, "escribir_s": n("generar") if chat else None,
                "trabajo_s": n("duro"), "total_s": n("total"), "tokens": x.get("tokens") if isinstance(x.get("tokens"), int) else None,
                "hubo_carga": int((carga or 0) > 1), "recarga_ahorrada": int(bool(x.get("alLado") or x.get("sigueDeOtro")))})
    return filas


def _med(v: list) -> float | None:
    v = [x for x in v if x is not None]
    return round(statistics.median(v), 1) if v else None


def resumen(filas: list[dict], semanas: int = 12, hoy: dt.date | None = None) -> dict:
    """Lo que muestra la pagina: las ultimas `semanas` (tambien las vacias desde la primera con datos), en segundos."""
    hoy = hoy or dt.date.today()
    lunes = hoy - dt.timedelta(days=hoy.weekday())
    desde = (lunes - dt.timedelta(weeks=semanas - 1)).isoformat()
    filas = [x for x in filas if x["semana"] >= desde]
    chat, otros = [x for x in filas if x["clase"] == "chat"], [x for x in filas if x["clase"] != "chat"]
    por_semana = {}
    if filas:
        dia = dt.date.fromisoformat(min(x["semana"] for x in filas))
        while dia <= lunes:
            por_semana[dia.isoformat()] = {"semana": dia.isoformat(), "pedidos": 0, "trabajos": 0, **{e: 0.0 for e in ETAPAS}}
            dia += dt.timedelta(weeks=1)
    for x in filas:
        s = por_semana.get(x["semana"])
        if not s:
            continue                                   # con fecha en el futuro (el reloj del PC cambio)
        s["pedidos" if x["clase"] == "chat" else "trabajos"] += 1
        for e in ETAPAS:
            if x["clase"] == "chat" and x[e]:
                s[e] = round(s[e] + x[e], 1)
    cambios: dict = {}
    for x in chat:
        if x["hubo_carga"]:
            cambios.setdefault((x["antes"], x["modelo"]), []).append(x["carga_s"])
    clases: dict = {}
    for x in otros:
        clases.setdefault(x["clase"], []).append(x)
    carga = _med([x["carga_s"] for x in chat if x["hubo_carga"]])
    ahorradas = sum(x["recarga_ahorrada"] for x in otros)
    return {
        "semanas": list(por_semana.values()), "pedidos": len(chat), "trabajos": len(otros),
        "totales": {e: round(sum(x[e] or 0 for x in chat), 1) for e in ETAPAS},
        "primera_palabra_s": _med([sum(x[e] or 0 for e in ETAPAS[:3]) for x in chat if x["leer_s"] is not None]),
        "cambios": sorted(({"de": a, "a": b, "veces": len(v), "mediana_s": _med(v), "total_s": round(sum(v), 1)}
                           for (a, b), v in cambios.items()), key=lambda c: -c["total_s"])[:12],
        "clases": sorted(({"clase": k, "veces": len(v), "espera_s": _med([x["cola_s"] for x in v]), "dura_s": _med([x["trabajo_s"] for x in v]),
                           "total_s": round(sum(x["trabajo_s"] or 0 for x in v), 1)} for k, v in clases.items()), key=lambda c: -c["total_s"]),
        "ahorro": {"recargas": ahorradas, "carga_s": carga, "segundos": round(ahorradas * carga) if ahorradas and carga else None}}


def a_csv(filas: list[dict]) -> str:
    s = io.StringIO()
    w = csv.DictWriter(s, list(COLUMNAS), lineterminator="\n")
    w.writeheader()
    w.writerows(filas)
    return s.getvalue()


def a_sqlite(filas: list[dict], ruta: Path) -> None:
    """Una base nueva con la tabla "esperas". Reemplaza solo esa tabla."""
    con = sqlite3.connect(ruta)
    try:
        with con:
            con.execute("DROP TABLE IF EXISTS esperas")
            con.execute(f"CREATE TABLE esperas ({', '.join(f'{k} {t}' for k, t in COLUMNAS.items())})")
            con.executemany(f"INSERT INTO esperas VALUES ({', '.join('?' * len(COLUMNAS))})", [[x[k] for k in COLUMNAS] for x in filas])
    finally:
        con.close()
