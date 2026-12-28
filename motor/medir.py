"""Una medida corta y repetible de un modelo, por el mismo camino que usa el chat (a traves del orquestador): cuanto tarda en
cargar, cuan rapido lee y escribe, y cuanta VRAM y RAM ocupa. Para comparar antes y despues de un cambio, o Linux y Windows.

  klem medir --etiqueta antes                      mide el modelo cargado (o --modelo ID)
  (cambias algo: contexto, un ajuste, el driver...)
  klem medir --etiqueta despues                    mide de nuevo y muestra la diferencia
  klem medir --ver                                 todo lo medido

Tarda 1 a 3 minutos y ocupa la tarjeta: sin juegos ni ComfyUI. Queda en laboratorio/medidas.csv. Escribir se mide 3 veces y
vale la mediana. Una diferencia menor a ~3% es ruido."""
from __future__ import annotations

import argparse
import csv
import sys
import time

import httpx

import comun as c

ARCHIVO = c.LAB / "medidas.csv"
CAMPOS = ["fecha", "sistema", "etiqueta", "modelo", "ctx", "kv", "enRamAntes", "carga_s", "lee_ts", "escribe_ts", "vram_mib",
          "vram_libre_mib", "ram_prestada_mib", "ram_usada_gb"]
FRASE = "La historia de la computacion pasa por calculadoras mecanicas, tubos de vacio, transistores y circuitos integrados. "
URL = f"http://127.0.0.1:{c.PUERTO_ORQ}"


def pedir(cli: httpx.Client, texto: str, modelo: str, n: int) -> dict:
    """Un pedido sin streaming. Devuelve "timings" de llama-server ({} si el motor no los da, como Strata)."""
    r = cli.post("/v1/chat/completions", json={
        "model": modelo, "max_tokens": n, "temperature": 0.7, "cache_prompt": False, "ignore_eos": True,
        "chat_template_kwargs": {"enable_thinking": False}, "messages": [{"role": "user", "content": texto}]})
    r.raise_for_status()
    return r.json().get("timings") or {}


def esperar_listo(cli: httpx.Client, limite: float = 600) -> dict:
    fin = time.time() + limite
    while time.time() < fin:
        e = cli.get("/api/estado").json()
        if e["estado"] == "listo":
            return e
        if e["estado"] == "error":
            raise SystemExit(f"No cargo: {e.get('detalle')}")
        time.sleep(0.2)
    raise SystemExit("Se acabo el tiempo esperando la carga")


def medir(modelo: str, etiqueta: str) -> dict:
    with httpx.Client(base_url=URL, timeout=600) as cli:
        try:
            e, cfg = cli.get("/api/estado").json(), cli.get("/api/config").json()
        except httpx.HTTPError:
            raise SystemExit("Klem no esta corriendo: klem iniciar")
        mid = modelo or (e.get("modelo") or {}).get("id") or cfg["roles"]["chat"]
        mid = cfg["roles"].get(mid, mid)
        if not any(m["id"] == mid for m in cfg["modelos"]):
            raise SystemExit(f"No hay modelo '{mid}'. Mira: klem modelos")
        ram = next((m for m in cli.get("/api/ram").json()["modelos"] if m["id"] == mid), {})
        parte = ram["enRamGB"] / ram["tamanoGB"] if ram.get("tamanoGB") else 0
        c.say(f"Midiendo {mid} (1 a 3 minutos; no uses la tarjeta mientras tanto)", "cian")
        cli.post("/api/descargar").raise_for_status()
        time.sleep(2)
        t0 = time.time()
        cli.post("/api/cargar", json={"modelo": mid}).raise_for_status()
        time.sleep(0.5)
        esperar_listo(cli)
        carga = time.time() - t0
        pedir(cli, "Di hola.", mid, 16)                                        # calentamiento
        largo = pedir(cli, f"{time.time()} " + FRASE * 120 + "\nResume en una frase.", mid, 8)
        escribe = [pedir(cli, f"{i} {time.time()} Escribe un cuento sobre un farero.", mid, 200) for i in range(3)]
        usada, total = c.vram()
        pids = [pid for n, pid in c.puerto_ocupado(int(c.os.environ.get("ORQ_PUERTO_MODELO", "8081")))]
        prestada = c.plataforma.vram_compartida(pids[0]) if pids else None
        mem_total, mem_libre = c.plataforma.memoria()
        aj = cfg["ajustes"].get(mid, {})
    return {"fecha": time.strftime("%Y-%m-%d %H:%M"), "sistema": c.plataforma.SECCION, "etiqueta": etiqueta, "modelo": mid,
            "ctx": aj.get("ctx", ""), "kv": aj.get("kv", ""), "enRamAntes": f"{parte:.0%}", "carga_s": round(carga, 1),
            "lee_ts": round(float(largo.get("prompt_per_second") or 0), 1),
            "escribe_ts": round(c.mediana([float(x.get("predicted_per_second") or 0) for x in escribe]), 1),
            "vram_mib": usada, "vram_libre_mib": total - usada, "ram_prestada_mib": "" if prestada is None else prestada,
            "ram_usada_gb": round((mem_total - mem_libre) / 2**30, 1)}


def leer() -> list[dict]:
    if not ARCHIVO.exists():
        return []
    with open(ARCHIVO, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def guardar(fila: dict) -> None:
    nuevo = not ARCHIVO.exists()
    ARCHIVO.parent.mkdir(parents=True, exist_ok=True)
    with open(ARCHIVO, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS, lineterminator="\n")
        if nuevo:
            w.writeheader()
        w.writerow(fila)


def cambio(antes, ahora) -> str:
    try:
        a, b = float(antes), float(ahora)
    except (TypeError, ValueError):
        return ""
    return f"  ({(b - a) / a:+.0%})" if a else ""


def mostrar(fila: dict, previa: dict | None) -> None:
    c.say(f"\n=== {fila['modelo']} · {fila['etiqueta']} ({fila['sistema']}, ctx {fila['ctx']}, cache {fila['kv']}) ===", "verde")
    filas = [("Carga", "carga_s", "s", f"  [{fila['enRamAntes']} del archivo ya estaba en RAM]"), ("Lee", "lee_ts", "t/s", ""),
             ("Escribe", "escribe_ts", "t/s", ""), ("VRAM usada (todo el PC)", "vram_mib", "MiB", f"  [{fila['vram_libre_mib']} libres]"),
             ("RAM prestada a la tarjeta", "ram_prestada_mib", "MiB", ""), ("RAM usada (todo el PC)", "ram_usada_gb", "GB", "")]
    for nombre, k, unidad, extra in filas:
        if fila[k] == "":
            continue
        contra = f"{previa[k]} -> " if previa and previa.get(k) not in (None, "") else ""
        c.say(f"  {nombre:<26} {contra}{fila[k]} {unidad}{cambio(previa.get(k), fila[k]) if previa else ''}{extra}")
    if previa:
        c.say(f"  comparado con '{previa['etiqueta']}' ({previa['sistema']}, {previa['fecha']})")
    if not float(fila["escribe_ts"]):
        c.say("  Este motor no informa su velocidad: mirala en su propia consola.", "amarillo")


def main() -> int:
    p = argparse.ArgumentParser(prog="klem medir", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--modelo", default="")
    p.add_argument("--etiqueta", default="medida")
    p.add_argument("--contra", default="", help="etiqueta con la que comparar (por defecto, la medida anterior de ese modelo)")
    p.add_argument("--ver", action="store_true")
    a = p.parse_args()
    if a.ver:
        for f in leer():
            c.say(f"{f['fecha']}  {f['sistema']:<8} {f['etiqueta']:<14} {f['modelo']:<34} carga {f['carga_s']:>6} s  lee {f['lee_ts']:>7}  "
                  f"escribe {f['escribe_ts']:>6} t/s  VRAM {f['vram_mib']} MiB")
        return 0
    fila = medir(a.modelo, a.etiqueta)
    previas = [f for f in leer() if f["modelo"] == fila["modelo"] and (not a.contra or f["etiqueta"] == a.contra)]
    guardar(fila)
    mostrar(fila, previas[-1] if previas else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
