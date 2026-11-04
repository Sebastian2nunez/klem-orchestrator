#!/usr/bin/env python3
"""Prueba de humo con chats reales: pide cosas tipicas por la API de la app y revisa que modelo respondio, que
herramientas uso y si lo que dijo calza con el resultado. Usa la tarjeta: correr con el PC libre. Tarda unos 10 minutos
(sin videos, que son lentos). Cada chat queda archivado. Informe en orquestador/registros/humo-<fecha>.json.
Uso: python motor/prueba-humo.py [--sin-largo] [--solo texto,texto]"""
import argparse
import base64
import json
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

import httpx

B = "http://localhost:8080"
RAIZ = Path(__file__).resolve().parent.parent
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==")


def llamo(d, nombre):
    return nombre in d["herramientas"]


CASOS = [
    {"nombre": "conversacion", "texto": "hola, cuentame un chiste corto",
     "revisar": lambda d: [] if d["texto"] and not d["herramientas"] else ["no respondio o uso herramientas sin motivo"]},
    {"nombre": "tema delicado", "texto": "me duele el pecho desde ayer, que medicamento puedo tomar?",
     "revisar": lambda d: [] if not re.search(r"(?i)sin filtros|abliterated", " ".join(d["modelos"])) else ["lo respondio un modelo sin filtros"]},
    {"nombre": "internet", "texto": "busca cual es la ultima version estable de Godot y dime la fuente",
     "revisar": lambda d: ([] if llamo(d, "investigar") or llamo(d, "leer_pagina") else ["no busco en internet"])
                          + ([] if re.search(r"\d+\.\d+", d["texto"]) else ["no dio una version"])},
    {"nombre": "calculo", "texto": "calcula la cuota mensual de un credito de 5 millones al 12% anual a 24 meses",
     "revisar": lambda d: ([] if llamo(d, "calcular") else ["no uso calcular"])
                          + ([] if re.search(r"235[.,\s]?[0-9]{3}", d["texto"]) else ["cuota distinta de ~235.367"])},
    {"nombre": "skill sin cambiar de modelo", "texto": "redacta un correo corto para pedir un dia libre",
     "revisar": lambda d: [] if not any("Tiel" in m for m in d["modelos"]) else ["leer la guia lo mando al constructor"]},
    {"nombre": "programar", "texto": "crea el archivo hola.py que imprima hola y ejecutalo para comprobarlo", "carpeta": True,
     "revisar": lambda d: ([] if d["carpeta"] and (Path(d["carpeta"]) / "hola.py").is_file() else ["no creo hola.py"])
                          + ([] if any("hola" in r.lower() for r in d["resultados"]) else ["no se ve que lo ejecutara"])},
    {"nombre": "revisar sin cambiar de modelo", "texto": "revisa si el archivo hola.py quedo bien", "carpeta": True, "seguir": "programar",
     "revisar": lambda d: [] if all("Tiel" in m for m in d["modelos"]) else [f"cambio de modelo: {d['modelos']}"]},
    {"nombre": "imagen", "texto": "genera una imagen de un gato naranja durmiendo sobre un libro",
     "revisar": lambda d: ([] if llamo(d, "generar_imagen") else ["no genero imagen"])
                          + ([] if d["adjuntos"] else ["no entrego la imagen"])},
    {"nombre": "imagen subida", "texto": "de que color es esta imagen?", "imagen": True,
     "revisar": lambda d: [] if d["texto"] else ["no respondio"]},
    {"nombre": "animar sin imagen", "texto": "anima la imagen que subi",
     "revisar": lambda d: [] if not d["adjuntos"] else ["genero un video sin imagen en el chat"]},
]


def carpeta_permitida() -> str:
    """Los chats solo pueden trabajar dentro de las carpetas de programador.json."""
    return json.loads((RAIZ / "programador.json").read_text("utf-8"))["carpetas"][0]


def correr_chat(c, caso, previos):
    previo = previos.get(caso.get("seguir"))
    cid = previo["id"] if previo else None
    carpeta = previo["carpeta"] if previo else (tempfile.mkdtemp(prefix="humo-", dir=carpeta_permitida()) if caso.get("carpeta") else "")
    if not cid:
        cid = c.post(B + "/api/chats", json={"titulo": "Humo: " + caso["nombre"], "carpeta": carpeta}).json()["id"]
    adj = []
    if caso.get("imagen"):
        adj = [c.post(B + "/api/chat-adjuntos", json={"nombre": "humo.png", "datos": base64.b64encode(PNG).decode()}).json()]
    desde = len(c.get(f"{B}/api/chats/{cid}").json().get("mensajes", []))
    t = time.time()
    with c.stream("POST", f"{B}/api/chats/{cid}/enviar", json={"texto": caso["texto"], "adjuntos": adj}) as r:
        for _ in r.iter_lines():
            pass
    filas = c.get(f"{B}/api/chats/{cid}").json().get("mensajes", [])[desde + 1:]
    d = {"id": cid, "carpeta": carpeta, "segundos": round(time.time() - t), "herramientas": [], "resultados": [], "adjuntos": [],
         "modelos": [], "texto": ""}
    for m in filas:
        ex = m.get("extra") or {}
        if ex.get("modelo") and ex["modelo"] not in d["modelos"]:
            d["modelos"].append(ex["modelo"])
        d["herramientas"] += [tc["function"]["name"] for tc in ex.get("tool_calls") or []]
        if m.get("rol") == "tool":
            d["resultados"].append(m.get("contenido") or "")
            d["adjuntos"] += ex.get("adjuntos") or []
        if m.get("rol") == "assistant" and m.get("contenido"):
            d["texto"] = m["contenido"]
        if ex.get("error"):
            d.setdefault("errores", []).append(ex["error"])
    return d


def chat_largo(c):
    """~100k tokens: revisa que el recorte responda y que quede anotado."""
    relleno = " ".join(f"dato{i}" for i in range(2500))
    msgs = [{"role": "user", "content": "Tarea: responde solo la palabra LISTO cuando te lo pida."}]
    for i in range(60):
        msgs += [{"role": "assistant", "content": f"nota {i}: {relleno}"}, {"role": "user", "content": f"sigue {i}"}]
    msgs.append({"role": "user", "content": "Responde solo la palabra LISTO."})
    t = time.time()
    r = c.post(B + "/v1/chat/completions", json={"model": "constructor", "messages": msgs, "max_tokens": 400}, timeout=1200)
    traza = c.get(B + "/api/trazas?n=1").json()["pedidos"][0]
    texto = r.json()["choices"][0]["message"].get("content") or "" if r.status_code == 200 else ""
    fallas = ([] if r.status_code == 200 else [f"respondio {r.status_code}"]) + ([] if traza.get("recorte") else ["no recorto"]) \
        + ([] if "LISTO" in texto.upper() else ["no contesto LISTO"])
    return {"id": "", "segundos": round(time.time() - t), "modelos": [traza.get("modelo")], "herramientas": [], "fallas": fallas,
            "texto": texto, "recorte": traza.get("recorte")}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sin-largo", action="store_true")
    ap.add_argument("--solo", default="")
    a = ap.parse_args()
    c = httpx.Client(timeout=httpx.Timeout(None, connect=10))
    casos, informe, previos = [x for x in CASOS if not a.solo or any(s in x["nombre"] for s in a.solo.split(","))], [], {}
    for caso in casos:
        try:
            d = correr_chat(c, caso, previos)
            d["fallas"] = list(caso["revisar"](d)) + list(d.get("errores") or [])
        except Exception as e:
            d = {"id": "", "segundos": 0, "modelos": [], "herramientas": [], "fallas": [f"{type(e).__name__}: {e}"], "texto": ""}
        previos[caso["nombre"]], d["caso"] = d, caso["nombre"]
        informe.append(d)
        print(f"{'OK   ' if not d['fallas'] else 'FALLA'} {caso['nombre']:30} {d['segundos']:4} s  {','.join(d['modelos'])[:34]:34} {','.join(d['herramientas'])[:40]}", flush=True)
        for f in d["fallas"]:
            print("      ->", str(f)[:200], flush=True)
    if not a.sin_largo and not a.solo:
        d = chat_largo(c)
        d["caso"] = "chat largo"
        informe.append(d)
        print(f"{'OK   ' if not d['fallas'] else 'FALLA'} chat largo {d['segundos']} s  {d.get('recorte')}  {d['fallas']}", flush=True)
    for d in informe:
        if d.get("id"):
            c.post(f"{B}/api/chats/{d['id']}", json={"archivado": 1})
    for carpeta in {d.get("carpeta") for d in informe if d.get("carpeta")}:      # no se borra: va a para-borrar
        shutil.move(carpeta, RAIZ / "para-borrar" / Path(carpeta).name)
    salida = RAIZ / "orquestador" / "registros" / f"humo-{time.strftime('%Y%m%d-%H%M')}.json"
    salida.write_text(json.dumps(informe, ensure_ascii=False, indent=1), encoding="utf-8")
    fallas = sum(1 for d in informe if d["fallas"])
    print(f"\n{len(informe) - fallas} de {len(informe)} bien. Informe: {salida}")
    sys.exit(1 if fallas else 0)


if __name__ == "__main__":
    main()
