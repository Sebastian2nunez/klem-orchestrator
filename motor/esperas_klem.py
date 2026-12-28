"""Cuanto esperas a Klem por semana, y en que. Lo mismo que la pagina /esperas, sin abrir nada ni usar la tarjeta.

  klem esperas [--semanas 12]              la tabla
  klem esperas exportar [ARCHIVO]          una fila por pedido o trabajo, para analizar: .csv o .sqlite (tabla "esperas")

Solo tiempos y nombres de modelos: nada de lo que escribiste ni de tus archivos."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import comun as c                  # primero: agrega orquestador/ a la ruta de busqueda
import esperas


def duracion(s) -> str:
    return "-" if s is None else f"{s:.1f} s" if s < 60 else f"{s / 60:.0f} min" if s < 5400 else f"{s / 3600:.1f} h"


def ver(filas: list[dict], semanas: int) -> None:
    r = esperas.resumen(filas, semanas)
    if not r["pedidos"] and not r["trabajos"]:
        c.say("Todavia no hay nada medido en esas semanas. Se llena solo mientras usas Klem.")
        return
    c.say(f"{'semana':<12}{'pedidos':>8}{'en fila':>10}{'cargando':>10}{'leyendo':>10}{'escribiendo':>13}{'trabajos':>10}", "cian")
    for s in r["semanas"]:
        c.say(f"{s['semana']:<12}{s['pedidos']:>8}" + "".join(f"{duracion(s[e]):>{n}}" for e, n in zip(esperas.ETAPAS, (10, 10, 10, 13))) + f"{s['trabajos']:>10}")
    c.say(f"\nHasta la primera palabra: {duracion(r['primera_palabra_s'])} (mediana)")
    if r["cambios"]:
        c.say("\nCambios de modelo, el que mas suma primero:", "cian")
        for x in r["cambios"][:6]:
            c.say(f"  {x['de']} -> {x['a']}: {x['veces']} veces, {duracion(x['mediana_s'])} cada una, {duracion(x['total_s'])} en total")
    a = r["ahorro"]
    if a["recargas"]:
        c.say(f"\nLa fila compartida ahorro {a['recargas']} recargas" + (f", unos {duracion(a['segundos'])} (estimado)" if a["segundos"] else ""), "verde")


def main() -> int:
    p = argparse.ArgumentParser(prog="klem esperas", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("que", nargs="?", default="ver", choices=("ver", "exportar"))
    p.add_argument("archivo", nargs="?", default="")
    p.add_argument("--semanas", type=int, default=12)
    a = p.parse_args()
    filas = esperas.leer(c.KLEM / "orquestador" / "registros", {m["id"]: m["nombre"] for m in c.leer_modelos()["modelos"]})
    if a.que == "ver":
        ver(filas, max(1, a.semanas))
        return 0
    f = Path(a.archivo).expanduser() if a.archivo else c.LAB / "esperas.csv"
    if f.suffix.lower() not in (".csv", ".sqlite", ".db"):
        c.fin("El archivo tiene que terminar en .csv o .sqlite")
    f.parent.mkdir(parents=True, exist_ok=True)
    if f.suffix.lower() == ".csv":
        f.write_text(esperas.a_csv(filas), encoding="utf-8", newline="")
    else:
        esperas.a_sqlite(filas, f)
    c.say(f"{len(filas)} filas en {f.resolve()}", "verde")
    return 0


if __name__ == "__main__":
    sys.exit(main())
