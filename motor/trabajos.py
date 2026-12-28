"""Una sola fila para la tarjeta: tus trabajos de un gpu.py (Blender, ComfyUI, scripts) y los modelos de Klem.

  klem trabajos                       que corre, y cuanto se gano: esperas, recargas ahorradas y primer token despues de un trabajo
  klem trabajos adaptar [gpu.py]      une ese programa a la fila de Klem. Deja una copia del original al lado; sin ruta, lo busca
  klem trabajos deshacer [gpu.py]     lo deja como estaba
  klem trabajos modo simple           para comparar: descargar y volver a cargar el modelo en cada trabajo, como antes
  klem trabajos modo afinado          lo normal

Para medir la diferencia: usa la tarjeta un rato como siempre en cada modo y mira la tabla. Los comandos de gpu.py no cambian, y con Klem
cerrado sigue con su propia cola."""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

import comun as c
import klem_gpu
import plataforma

REGISTROS = c.KLEM / "orquestador" / "registros"


def lineas(nombre: str) -> list[dict]:
    salida = []
    for f in (REGISTROS / nombre.replace(".jsonl", ".anterior.jsonl"), REGISTROS / nombre):
        try:
            texto = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for x in texto.splitlines():
            try:
                salida.append(json.loads(x))
            except ValueError:
                pass
    return salida


def resumen(trabajos: list[dict], pedidos: list[dict]) -> list[dict]:
    """Una fila por modo. "primerToken": desde que llega el primer pedido despues de un trabajo hasta su primera palabra."""
    filas = []
    for modo in ("simple", "afinado"):
        t = [x for x in trabajos if x.get("trabajo") and x.get("modo") == modo]
        p = [sum(x.get(k) or 0 for k in ("cola", "carga", "preparar", "primerToken")) for x in pedidos if x.get("trasTrabajo") == modo]
        if t or p:
            filas.append({"modo": modo, "trabajos": len(t), "espera": c.mediana([x["cola"] for x in t]) if t else None,
                          "ahorradas": sum(bool(x.get("alLado") or x.get("sigueDeOtro")) for x in t),
                          "primerToken": round(c.mediana(p), 1) if p else None, "pedidos": len(p)})
    return filas


def ver() -> None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{c.PUERTO_ORQ}/api/tarjeta", timeout=10) as r:
            d = json.load(r)
        p = d["prestamo"]
        c.say(f"Modo {d['modo']}. " + (f"{p['nombre']}: {'corriendo' if p['corre'] else 'espera su turno'} hace {p['segundos']} s" if p
                                      else "Ningun trabajo ahora."), "cian")
        for tipo, m in d["medido"].items():
            c.say(f"  {tipo}: ~{m['seg']:.0f} s" + (f", {m['vram']} MiB de VRAM" if m["vram"] is not None else ""))
    except (OSError, ValueError, KeyError):
        c.say("Klem no esta corriendo: gpu.py va con su propia cola.", "amarillo")
    todo = lineas("pedidos.jsonl")
    filas = resumen(todo, todo)
    if not filas:
        c.say("Todavia no hay trabajos medidos. Si no lo has hecho:  klem trabajos adaptar")
        return
    raya = lambda x, u=" s": "-" if x is None else f"{x}{u}"
    c.say(f"\n{'modo':<9}{'trabajos':>9}{'espera':>10}{'recargas ahorradas':>20}{'primer token despues':>22}", "blanco")
    for f in filas:
        c.say(f"{f['modo']:<9}{f['trabajos']:>9}{raya(f['espera']):>10}{f['ahorradas']:>20}{raya(f['primerToken']):>22}  ({f['pedidos']} pedidos)")
    c.say("Espera y primer token son medianas. Con menos de 5 de cada modo, la diferencia puede ser casualidad.")


def buscar() -> list[Path]:
    """Los gpu.py con cola propia en Documentos, el Escritorio y OneDrive, el cambiado hace menos primero."""
    casa, vistos = Path.home(), {}
    raices = [casa / x for x in ("Documents", "Documentos", "Desktop", "Escritorio")]
    raices += [d / x for d in casa.glob("OneDrive*") for x in ("Documents", "Documentos", "Desktop", "Escritorio")]
    for raiz in raices:
        for carpeta, subs, archivos in os.walk(raiz):
            hondo = len(Path(carpeta).relative_to(raiz).parts)
            subs[:] = [] if hondo >= 4 else [s for s in subs if not s.startswith(".") and s not in ("node_modules", "__pycache__", "Library", "venv")]
            f = Path(carpeta) / "gpu.py"
            if "gpu.py" in archivos and "def cmd_worker" in f.read_text(encoding="utf-8", errors="replace"):
                vistos[f.resolve()] = f.stat().st_mtime
    return sorted(vistos, key=lambda f: -vistos[f])


def renovar_worker(ruta: Path) -> str:
    """El worker que ya estaba abierto tiene el codigo de antes. Sin nada que hacer se cierra (se abre solo con el proximo trabajo)."""
    d = ruta.parent / "trabajo" / "_gpu"
    try:
        pid = int((d / "worker.pid").read_text().strip())
    except (OSError, ValueError):
        return ""
    if not plataforma.WINDOWS:
        return f"Si su worker (proceso {pid}) sigue abierto, cierralo: tiene el codigo de antes."
    vivos = {p: nombre.lower() for p, _, nombre in plataforma.procesos()}
    if not vivos.get(pid, "").startswith("python"):
        return ""
    actual = c.leer_json(d / "actual.json", {}) or {}
    if c.leer_json(d / "cola.json", []) or actual.get("corriendo") and actual.get("pid") in vivos:
        return "Hay trabajos en su cola y siguen con el codigo de antes. Cuando terminen, corre esto mismo otra vez."
    os.kill(pid, 9)
    (d / "worker.pid").unlink(missing_ok=True)
    return "Cerre su worker, que estaba sin trabajo: se abre solo con el proximo, ya unido a Klem."


def cambiar(ruta: str, poner: bool) -> int:
    if ruta:
        f = Path(ruta).expanduser().resolve()
        if not f.is_file():
            c.fin(f"No existe {f}")
    else:
        hay = buscar()
        if len(hay) != 1:
            c.say("Encontre varios. Dime cual usas:" if hay else "No encontre un gpu.py con cola propia. Dame la ruta:", "amarillo")
            for x in hay or ["RUTA\\gpu.py"]:
                c.say(f'  klem trabajos {"adaptar" if poner else "deshacer"} "{x}"')
            return 1
        f = hay[0]
    bien, texto = klem_gpu.adaptar(f, poner)
    c.say(f"{f}: {texto}", "verde" if bien else "rojo")
    if bien:
        c.say(renovar_worker(f))
    return 0 if bien else 1


def modo(nuevo: str) -> int:
    cfg = c.leer_json(c.ORQ_CFG, {})
    if not cfg:
        c.fin(f"No pude leer {c.ORQ_CFG}")
    cfg.setdefault("trabajosGpu", {})["modo"] = nuevo
    tmp = c.ORQ_CFG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    plataforma.reemplazar(tmp, c.ORQ_CFG)
    c.say(f"Modo {nuevo}. Vale desde el proximo trabajo.", "verde")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(prog="klem trabajos", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="que")
    sub.add_parser("ver")
    for x in ("adaptar", "deshacer"):
        sub.add_parser(x).add_argument("ruta", nargs="?", default="")
    sub.add_parser("modo").add_argument("nuevo", choices=("simple", "afinado"))
    a = p.parse_args()
    if a.que in ("adaptar", "deshacer"):
        return cambiar(a.ruta, a.que == "adaptar")
    if a.que == "modo":
        return modo(a.nuevo)
    ver()
    return 0


if __name__ == "__main__":
    sys.exit(main())
