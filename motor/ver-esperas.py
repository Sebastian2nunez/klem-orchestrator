#!/usr/bin/env python3
"""Resumen de las esperas reales, sin usar la tarjeta: lee registros/pedidos.jsonl y videos.jsonl.
Uso: python motor/ver-esperas.py [dias]   (sin dias: todo lo que tenga fecha)"""
import collections
import json
import re
import statistics as st
import sys
import time
from pathlib import Path

REG = Path(__file__).resolve().parent.parent / "orquestador" / "registros"


def leer(nombre):
    salida = []
    for arch in (REG / nombre.replace(".jsonl", ".anterior.jsonl"), REG / nombre):
        if arch.exists():
            for linea in arch.read_text("utf-8", "replace").splitlines():
                try:
                    salida.append(json.loads(linea))
                except ValueError:
                    pass
    return salida


def main():
    dias = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    desde = time.strftime("%Y-%m-%d", time.localtime(time.time() - dias * 86400)) if dias else ""
    p = [x for x in leer("pedidos.jsonl") if x.get("fecha") and x["fecha"] >= desde and not x.get("clase")]
    sin_fecha = sum(1 for x in leer("pedidos.jsonl") if not x.get("fecha"))
    print(f"Pedidos con fecha: {len(p)} (sin fecha, de antes del registro nuevo: {sin_fecha})")
    por_modelo = collections.defaultdict(list)
    for x in p:
        por_modelo[x.get("modelo")].append(x)
    for m, f in sorted(por_modelo.items(), key=lambda a: -len(a[1])):
        t = [x["total"] for x in f if x.get("total") is not None]
        pt = [x["primerToken"] for x in f if x.get("primerToken") is not None]
        print(f"  {str(m)[:36]:36} {len(f):4} pedidos · total mediana {st.median(t) if t else 0:6.1f} s · primer token mediana {st.median(pt) if pt else 0:5.1f} s")
    cargas = [x for x in p if (x.get("carga") or 0) > 1]
    print(f"\nCargas: {len(cargas)}, {sum(x['carga'] for x in cargas) / 60:.1f} min en total")
    c = collections.Counter((x.get("modelo", "?")[:24], re.sub(r"\d+", "#", x.get("causaCarga", "?"))[:70]) for x in cargas)
    for (m, causa), n in c.most_common(12):
        print(f"  {n:3} × {m:24} {causa}")
    rel = [x for x in p if (x.get("releyo") or 0) > 15000]
    print(f"\nRelecturas de mas de 15k tokens: {len(rel)}")
    for x in rel[-10:]:
        print(f"  {x.get('fecha')} {x.get('hora')} {str(x.get('modelo'))[:20]:20} {x['releyo']:6} tokens · primer token {x.get('primerToken')} s · recorte {x.get('recorte') or '-'}")
    v = [x for x in leer("videos.jsonl") if x.get("fecha", "") >= desde]
    print(f"\nVideos: {len(v)}")
    for x in v[-15:]:
        pasos = " + ".join(f"{len(s)}x{sum(s) / len(s):.0f}s" for s in x.get("pasos") or [] if s)
        print(f"  {x.get('fecha')} {x.get('hora')} {pasos:20} bloques {x.get('bloquesFijos')} · disco {x.get('discoGBporPaso')} GB/paso · RAM {x.get('ramLibreGB')} GB · carga {x.get('carga') or 0:.0f} s · total {x.get('trabajo') or 0:.0f} s")


if __name__ == "__main__":
    main()
