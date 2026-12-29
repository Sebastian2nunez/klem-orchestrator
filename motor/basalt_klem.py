"""Basalt dentro de Klem: agrega los modelos que ya usas ahi, los afina midiendo y deja uno (o lo saca) de principal.

  klem basalt detectar                busca Basalt en este PC. No cambia nada
  klem basalt adoptar [CONFIG.json]   agrega a Klem los modelos de tu basalt_config.json (el que tengas abierto, o el que encuentre)
  klem basalt afinar [--modelo ID]    prueba cuanta VRAM dejar libre y que borrador usar; guarda solo lo que gana. No toca el contexto
  klem basalt comparar [CATEGORIA]    a ciegas contra tu Tiel-Coder y tu Bonsai: programar, planear y no inventar. No cambia roles
  klem basalt principal [ID]          lo pone en todos los roles menos el revisor, que sigue siendo otro modelo
  klem basalt volver                  deja los roles como estaban antes de "principal"
  klem basalt laboratorio ...         revisar el PC, probar RAM/bus/charlas largas, y comparar versiones o modelos (-h lo explica)

Adoptar no mueve ni cambia nada de Basalt: Klem guarda una copia de tu configuracion y con ella abre y cierra el modelo solo. Como los
dos usan el puerto 8080, cierra Basalt antes de  klem iniciar."""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import comun as c                  # primero: agrega orquestador/ a la ruta de busqueda
import basalt
import strata
import strata_klem as sk

sk.MOTOR = "basalt"


def abiertos() -> list[dict]:
    return basalt.corriendo(strata.lineas_de_comando())


def encontrados() -> list[dict]:
    """Primero el que esta abierto; despues las carpetas de Basalt de este PC, la version mas nueva primero."""
    vistos, salida = set(), []
    for x in [*abiertos(), *basalt.instalados()]:
        if x["config"] and x["config"] not in vistos:
            vistos.add(x["config"])
            salida.append(x)
    return salida


def detectar() -> list[dict]:
    lista = encontrados()
    for x in lista:
        c.say(f"Basalt en {basalt.raiz_de(x['servidor'])}{'  (abierto ahora)' if x['pid'] else ''}", "verde")
        cfg = basalt.leer(x["config"])
        for e in basalt.entradas(cfg):
            uno = {**cfg, "models": [e]}
            c.say(f"  {basalt.nombre_de(e):<28} contexto {basalt.valor(uno, 'max-context', 8192)}, cache {basalt.valor(uno, 'kv', 'la suya')}")
        c.say(f"  config {x['config']}")
    if not lista:
        c.say("No encontre Basalt con una configuracion que nombre modelos. Si esta en otra carpeta:  klem basalt adoptar "
              "RUTA\\basalt_config.json", "amarillo")
    return lista


def _elegir(cual: str) -> dict:
    lista = encontrados()
    if not cual:
        if not lista:
            detectar()
            c.fin("Nada que agregar.")
        return lista[0]
    f = Path(cual).resolve()
    if not basalt.entradas(basalt.leer(f)):
        c.fin(f"{f} no existe o no nombra modelos de Basalt (le falta \"models\").")
    exe = next((x["servidor"] for x in lista if basalt.raiz_de(x["servidor"]) in f.parents), None) or basalt._ejecutable(f.parent) \
        or (lista[0]["servidor"] if lista else None)
    if not exe:
        c.fin(f"No encontre basalt.exe junto a {f}. Abre Basalt como siempre y, con el andando, repite.")
    return {"servidor": str(exe), "config": str(f), "pid": 0}


def adoptar(cual: str = "") -> int:
    elegido = _elegir(cual)
    cfg = basalt.leer(elegido["config"])
    carpeta = Path(elegido["config"]).parent
    datos = c.leer_modelos()
    agregados = []
    for e in basalt.entradas(cfg):
        nombre = basalt.nombre_de(e)
        mid = "basalt-" + re.sub(r"[^a-z0-9.]+", "-", nombre.lower()).strip("-")
        copia = basalt.copia_de(cfg, e, carpeta)
        if not Path(copia["models"][0]["model"]).is_file():
            c.say(f"Salto {nombre}: no existe {copia['models'][0]['model']}", "amarillo")
            continue
        entrada = next((m for m in datos["modelos"] if m.get("id") == mid), None)
        if entrada is None:
            entrada = {"id": mid, "nombre": f"{nombre} (Basalt)", "motor": "basalt", "piensa": True, "herramientas": True,
                       "nota": "Agregado con klem basalt adoptar. Usa una copia de tu basalt_config.json."}
            datos["modelos"].append(entrada)
        ctx = int(basalt.valor(copia, "max-context", 8192))
        anterior = basalt.valor(basalt.leer(entrada.get("config") or ""), "max-context", ctx)
        if ctx != int(anterior):                           # lo cambiaste en tu archivo despues de la ultima vez
            orq = c.leer_json(c.ORQ_CFG, {})
            orq.setdefault("ajustes", {}).setdefault(mid, {})["ctx"] = ctx
            sk.guardar_orq(orq)
        entrada.update(config=str(sk.guardar_copia(mid, copia)), servidor=elegido["servidor"], ctxMax=ctx, ctxMaxQ4=ctx)
        agregados.append((mid, nombre, ctx, copia))
    if not agregados:
        c.fin(f"Ninguno de los modelos de {elegido['config']} esta en este PC.")
    c.guardar_modelos(datos)
    for mid, nombre, ctx, copia in agregados:
        huerfanos = sk.ajustar(mid, {"ctx": ctx, "kv": basalt.familia_kv(basalt.valor(copia, "kv", "fp16")), "vision": basalt.ve(c.modelo(mid)),
                                     "mtp": str(basalt.valor(copia, "spec", "")) not in ("0", "1"), "topePensar": -1, "esfuerzo": "auto"})
        c.say(f"Listo: {nombre}  ({mid}, contexto {ctx})", "verde")
        if huerfanos:
            c.say(f"  Lo puse en los roles que no tenian modelo en este PC: {', '.join(huerfanos)}")
    c.say(f"\nCierra Basalt y prueba:  klem iniciar   ·   klem cargar {agregados[0][0]}"
          "\nDespues:  klem basalt afinar   ·   klem basalt principal   ·   klem basalt volver")
    return 0


class Afinador(sk.Afinador):
    """Las mismas reglas que con Strata, con las perillas de Basalt. El contexto no se prueba: es el que elegiste tu."""

    def correr(self) -> int:
        cfg = basalt.leer(self.m["config"])
        gana: dict = dict(self.m.get("strataArgs") or {})
        mtp = bool(c.ajustes(self.m["id"]).get("mtp", True))
        base = self.empezar(mtp, abiertos(), 8)
        # 1) VRAM que se deja libre: cada MiB que se suelta son mas expertos en la tarjeta (en Windows Basalt no baja de 256)
        actual = int(gana.get("vram-reserve-mib") or basalt.valor(cfg, "vram-reserve-mib", 1024))
        for r in (x for x in (768, 512, 384) if x < actual):
            f = self.probar(f"dejar {r} MiB libres", {**gana, "vram-reserve-mib": r}, mtp)
            if self.quedarse(f):
                gana["vram-reserve-mib"] = r
            if not f["ok"]:
                break                                      # mas abajo es peor
        # 2) borrador: ocupa VRAM que los expertos querrian. En una tarjeta de 8 GB puede ganar cualquiera, incluso ninguno
        if self.quedarse(self.probar(f"{'sin' if mtp else 'con'} borrador", gana, not mtp)):
            mtp = not mtp
        for d in ("dflash2", "mtp"):
            if d != (gana.get("drafter") or basalt.valor(cfg, "drafter")) and self.quedarse(
                    self.probar(f"borrador {d}", {**gana, "drafter": d}, True)):
                gana["drafter"], mtp = d, True
        if mtp and str(gana.get("spec") or basalt.valor(cfg, "spec", "")) != "4" and self.quedarse(
                self.probar("borrador adelantando 4", {**gana, "spec": 4}, True)):
            gana["spec"] = 4
        self.guardar(base, self.mejor, gana, mtp, self.ctx)
        return 0


def laboratorio(args: list[str]) -> int:
    """motor/laboratorio_basalt.py es un archivo suelto, que tambien sirve sin Klem. Aqui solo se le deja la tarjeta libre."""
    import os
    os.environ.setdefault("LAB_SALIDA", str(c.LAB / "basalt"))
    import laboratorio_basalt
    if args[:1] and args[0] in ("probar", "version", "modelo"):
        c.liberar_orquestador("medir")
    sys.argv = ["klem basalt laboratorio", *args]
    return laboratorio_basalt.main()


def main() -> int:
    if sys.argv[1:2] == ["laboratorio"]:
        return laboratorio(sys.argv[2:])
    p = argparse.ArgumentParser(prog="klem basalt", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("accion", choices=["detectar", "adoptar", "afinar", "comparar", "principal", "volver"], nargs="?", default="detectar")
    p.add_argument("cual", nargs="?", default="")
    p.add_argument("--modelo", default="")
    p.add_argument("--auto", action="store_true", help="responde solo a las preguntas")
    a = p.parse_args()
    c.Auto.activo = a.auto
    if a.accion == "detectar":
        detectar()
        return 0
    if a.accion == "adoptar":
        return adoptar(a.cual)
    if a.accion == "comparar":
        return sk.comparar(a.modelo, a.cual)
    if a.accion == "principal":
        return sk.principal(a.cual or a.modelo)
    if a.accion == "volver":
        return sk.volver()
    return Afinador(sk.el_adoptado(a.modelo or a.cual), 0).correr()


if __name__ == "__main__":
    sys.exit(main())
