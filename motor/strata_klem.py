"""Strata dentro de Klem: agrega el modelo que ya usas ahi, lo afina midiendo y lo deja (o lo saca) de principal.

  klem strata detectar                busca Strata en este PC. No cambia nada
  klem strata adoptar [CONFIG.json]   agrega a Klem el modelo que tengas abierto en Strata ahora (o el de esa configuracion)
  klem strata afinar [--modelo ID]    prueba cuanta VRAM dejar libre, el borrador MTP y el contexto; guarda solo lo que gana
  klem strata comparar [CATEGORIA]    a ciegas contra tu Tiel-Coder y tu Bonsai: programar, planear y no inventar. No cambia roles
  klem strata principal [ID]          lo pone en todos los roles menos el revisor, que sigue siendo otro modelo
  klem strata volver                  deja los roles como estaban antes de "principal"

Adoptar: abre el modelo como siempre (strata launch, o su app) y, con el andando, corre el comando. Klem copia la configuracion que
Strata armo para tu tarjeta y desde ahi abre y cierra el modelo solo. Despues puedes cerrar Strata."""
from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import comun as c
import strata

PUERTO = 8091
GANA = 1.03                        # menos de 3 % es ruido
VRAM_MINIMA_LIBRE = 150            # MiB que tienen que sobrar en el peor momento
CUENTO = "Escribe un cuento sobre un farero que encuentra una radio. Al menos cinco parrafos."
CODIGO = "Escribe en Python una clase Inventario con agregar, quitar, buscar y total, con docstrings y manejo de errores."
FRASE = "La historia de la computacion pasa por calculadoras mecanicas, tubos de vacio, transistores y circuitos integrados. "
MOTOR = "strata"                   # motor/basalt_klem.py usa este mismo guion con "basalt"


def copias() -> Path:
    d = c.KLEM / "orquestador" / "datos" / MOTOR
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- encontrar y agregar
def detectar() -> tuple[list[dict], list[Path]]:
    abiertos, cfgs = strata.corriendo(), strata.configuraciones()
    if abiertos:
        c.say("Strata esta abierto con:", "verde")
        for a in abiertos:
            c.say(f"  {strata.nombre_de(strata.leer(a['config']), Path(a['config']))}\n    config   {a['config']}\n    servidor {a['servidor']}")
    if cfgs:
        c.say("Configuraciones de Strata en este PC (la mas nueva primero):", "cian")
        for f in cfgs[:10]:
            c.say(f"  {strata.nombre_de(strata.leer(f), f):<44} {f}")
    if not abiertos and not cfgs:
        c.say("No encontre Strata. Abre un modelo ahi (strata launch) y, con el andando, corre:  klem strata adoptar", "amarillo")
    return abiertos, cfgs


def roles_de(cfg: dict) -> dict:
    """Los de orquestador.json; una configuracion a mano puede no traerlos y ahi valen los del ejemplo."""
    return dict(cfg.get("roles") or c.leer_json(c.ORQ_CFG.with_suffix(".ejemplo.json"), {}).get("roles") or {})


def esta(mid: str) -> bool:
    """Si el modelo se puede abrir en este PC."""
    m = c.modelo(mid)
    if not m:
        return False
    return not strata.problema(m) if strata.externo(m) else Path(m.get("archivo") or "-").is_file()


def adoptar(cual: str = "") -> int:
    abiertos = strata.corriendo()
    if cual:
        f = Path(cual)
        elegido = next((a for a in abiertos if Path(a["config"]) == f), None)
        if elegido is None:
            servidores = strata.servidores_instalados()
            if not f.is_file() or not servidores:
                c.fin(f"No existe {f}" if not f.is_file() else "No encontre el servidor de Strata: abre el modelo ahi y repite sin nombrar el archivo.")
            elegido = {"python": servidores[0][0], "servidor": servidores[0][1], "config": str(f)}
    elif len(abiertos) == 1:
        elegido = abiertos[0]
    else:
        detectar()
        c.fin("Hay varios abiertos: dime cual con  klem strata adoptar CONFIG.json" if abiertos else
              "Strata no esta abierto: abre el modelo ahi y, con el andando, repite.")
    cfg = strata.leer(elegido["config"])
    if not cfg.get("args"):
        c.fin(f"{elegido['config']} no parece una configuracion de Strata (no trae \"args\").")
    nombre = strata.nombre_de(cfg, Path(elegido["config"]))
    mid = "strata-" + re.sub(r"[^a-z0-9.]+", "-", nombre.lower()).strip("-")
    copia = guardar_copia(mid, cfg)
    ctx = int(strata.valor([str(x) for x in cfg["args"]], "--max-context") or 32768)
    datos = c.leer_modelos()
    entrada = next((m for m in datos["modelos"] if m.get("id") == mid), None)
    nuevo = entrada is None
    if nuevo:
        entrada = {"id": mid, "nombre": f"{nombre} (Strata)", "motor": "strata", "piensa": True, "herramientas": True,
                   "nota": "Agregado con klem strata adoptar. Usa la configuracion que Strata armo para este PC."}
        datos["modelos"].append(entrada)
    entrada.update(config=str(copia), python=elegido["python"], servidor=elegido["servidor"], ctxMax=max(ctx, int(entrada.get("ctxMax") or 0)))
    c.guardar_modelos(datos)
    huerfanos = ajustar(mid, {"ctx": ctx, "kv": "q8_0", "vision": False, "mtp": True, "topePensar": -1, "esfuerzo": "auto"})
    c.say(f"{'Agregado' if nuevo else 'Actualizado'}: {nombre}  ({mid}, contexto {ctx})", "verde")
    falta = strata.problema(entrada)
    if falta:
        c.say(f"Ojo: {falta}", "amarillo")
    if huerfanos:
        c.say(f"Lo puse en los roles que no tenian modelo en este PC: {', '.join(huerfanos)}")
    c.say(f"Cierra Strata y prueba:  klem cargar {mid}\nDespues:  klem strata afinar   ·   klem strata principal   ·   klem strata volver")
    return 0


def guardar_copia(mid: str, cfg: dict) -> Path:
    copia = copias() / f"{mid}.json"
    if copia.exists():                                     # se actualizo: la anterior queda al lado
        c.plataforma.reemplazar(copia, copia.with_suffix(f".antes-{time.strftime('%Y%m%d-%H%M%S')}.json"))
    copia.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return copia


def ajustar(mid: str, ajustes: dict) -> list[str]:
    """Sus ajustes, si no tenia, y los roles que apuntaban a modelos que no estan en este PC. Devuelve esos roles."""
    orq = c.leer_json(c.ORQ_CFG, {})
    orq.setdefault("ajustes", {}).setdefault(mid, ajustes)
    orq["roles"] = roles_de(orq)
    huerfanos = [r for r, x in orq["roles"].items() if x != mid and not esta(x)]
    if huerfanos:
        orq.setdefault("rolesAntes", dict(orq["roles"]))
        orq["roles"].update(dict.fromkeys(huerfanos, mid))
    guardar_orq(orq)
    return huerfanos


# ---------------------------------------------------------------- roles
def guardar_orq(cfg: dict) -> None:
    tmp = c.ORQ_CFG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    c.plataforma.reemplazar(tmp, c.ORQ_CFG)


def el_adoptado(mid: str = "") -> dict:
    lista = [m for m in c.leer_modelos()["modelos"] if m.get("motor") == MOTOR and m.get("servidor") and (not mid or m["id"] == mid)]
    if not lista:
        c.fin(f"No hay un modelo de {MOTOR.capitalize()} adoptado" + (f" con id {mid}" if mid else "") + f": klem {MOTOR} adoptar")
    # Strata: el ultimo que se adopto. Basalt adopta todos los de su archivo de una vez: el primero
    return c.modelo(lista[0 if MOTOR == "basalt" else -1]["id"])


def principal(mid: str) -> int:
    m = el_adoptado(mid)
    cfg = c.leer_json(c.ORQ_CFG, {})
    roles = roles_de(cfg)
    nuevos = {r: (x if r == "revisor" and x != m["id"] else m["id"]) for r, x in roles.items()}
    if nuevos == roles:
        c.say(f"{m['nombre']} ya es el principal.")
        return 0
    cfg.setdefault("rolesAntes", roles)
    cfg["roles"] = nuevos
    guardar_orq(cfg)
    c.say(f"{m['nombre']} quedo de principal. El revisor sigue siendo {nuevos.get('revisor', '-')}: una segunda opinion de otro modelo "
          "vale mas que preguntarle al mismo.", "verde")
    c.say(f"Para dejarlo como estaba:  klem {MOTOR} volver")
    return 0


def volver() -> int:
    cfg = c.leer_json(c.ORQ_CFG, {})
    if not cfg.get("rolesAntes"):
        c.say("No hay un cambio que deshacer.")
        return 0
    cfg["roles"] = cfg.pop("rolesAntes")
    guardar_orq(cfg)
    c.say("Roles como antes: " + ", ".join(f"{r}={x}" for r, x in cfg["roles"].items()), "verde")
    return 0


# ---------------------------------------------------------------- comparar a ciegas
def comparar(mid: str, categoria: str) -> int:
    """El mas nuevo de cada familia que este en este PC, mas los que tenian los roles antes: contra eso hay que ganar."""
    m = el_adoptado(mid)
    cfg = c.leer_json(c.ORQ_CFG, {})
    ids = [x["id"] for x in c.leer_modelos()["modelos"] if x["id"] != m["id"] and esta(x["id"])]
    antes = [x for x in dict.fromkeys((cfg.get("rolesAntes") or cfg.get("roles") or {}).values()) if x in ids]
    rivales = []
    for familia in ("tiel", "bonsai"):
        if not any(familia in x.lower() for x in antes):
            rivales += [x for x in ids if familia in x.lower()][:1]
    rivales = [x for x in antes if "tiel" in x.lower() or "bonsai" in x.lower()][:3] + rivales
    if not rivales:
        c.fin("No encuentro Tiel-Coder ni Bonsai en este PC. Agregalos (Sistema > Modelos, o windows\\instalar.cmd --modelos CARPETA) y repite.")
    cats = [categoria] if categoria else ["programador-dificil", "arquitecto", "no-inventa"]
    c.say(f"{m['nombre']} contra {', '.join(rivales)} en: {', '.join(cats)}. Toma un buen rato; no uses la tarjeta.", "cian")
    for cat in cats:
        orden = [sys.executable, "-X", "utf8", str(c.KLEM / "motor" / "comparar.py"), "--categoria", cat, "--modelos", ",".join([m["id"], *rivales])]
        if subprocess.call([*orden, "--auto"]):
            c.say(f"No se pudo terminar {cat}", "amarillo")
    c.say("\nLee pruebas/CATEGORIA/respuestas-ciegas.md, decide, y recien despues abre clave.txt.", "verde")
    c.say(f"Si gana:  klem {MOTOR} principal    ·    si no, no hagas nada: los roles no cambiaron")
    return 0


# ---------------------------------------------------------------- afinar
class Afinador:
    """Una cosa a la vez, partiendo de lo que Strata eligio. Se queda con un cambio solo si escribe >3 % mas rapido y nunca deja
    menos de 150 MiB libres: con la VRAM llena, Windows usa RAM sin avisar y todo se arrastra."""

    def __init__(self, m: dict, ctx: int) -> None:
        aj = c.ajustes(m["id"])
        self.m, self.kv = m, str(aj.get("kv") or "q8_0")
        self.ctx = ctx or int(aj.get("ctx") or m.get("ctxMax") or 32768)
        self.args = [str(x) for x in strata.leer(m["config"]).get("args", [])]
        self.log = c.LAB / f"{MOTOR}-afinar-servidor.log"
        self.filas: list[dict] = []

    def probar(self, nombre: str, cambios: dict, mtp: bool = True, ctx: int = 0) -> dict:
        ctx = ctx or self.ctx
        c.say(f"-> {nombre} ...", "blanco")
        run = c.LAB / f"{MOTOR}-afinar.json"
        run.parent.mkdir(parents=True, exist_ok=True)
        sc = strata.preparar(self.m, ctx, self.kv, 0, run, mtp, {**strata.sin_vision(self.m, c.ajustes(self.m["id"])), **cambios})
        run.write_text(json.dumps(sc, ensure_ascii=False, indent=2), encoding="utf-8")
        args, cwd = strata.comando(self.m, run, PUERTO)
        f = {"prueba": nombre, "ctx": ctx, "ok": False, "escribe": 0.0, "lee": 0.0, "vram_libre": 0, "ram_prestada": 0, "motivo": ""}
        t0 = time.time()
        with c.Servidor(args, PUERTO, self.log, cwd, limite=900) as s:
            if not s.esperar():
                f["motivo"] = "no cargo"
            else:
                try:
                    self._medir(s, f, ctx)
                except Exception as e:
                    f["motivo"] = f"fallo al generar: {e}"
        f["carga"] = round(time.time() - t0)
        self.filas.append(f)
        c.say(f"   escribe {f['escribe']} t/s   lee {f['lee']:.0f} t/s   VRAM libre {f['vram_libre']} MiB   {f['motivo'] or 'OK'}",
              "verde" if f["ok"] else "amarillo")
        disco = strata.basalt.en_disco(self.log.read_text(encoding="utf-8", errors="replace")) if MOTOR == "basalt" else ""
        if disco:
            c.say(f"   Ojo: {disco}. Cierra programas: con expertos en el disco la medida no sirve.", "amarillo")
        return f

    def quedarse(self, f: dict) -> bool:
        """Si esta prueba le gana a la mejor hasta ahora."""
        if f["ok"] and (f["escribe"] > self.mejor["escribe"] * GANA or not self.mejor["ok"]):
            self.mejor = f
            return True
        return False

    def empezar(self, mtp: bool, abiertos: list[dict], cargas: int) -> dict:
        """Avisa, libera la tarjeta y mide como esta hoy."""
        c.say(f"=== Afinar {self.m['nombre']} · contexto {self.ctx} · cache {self.kv} ===", "cian")
        c.say(f"Son unas {cargas} cargas: cuanto toma depende del disco. Cierra juegos y ComfyUI: lo que ocupe la tarjeta cambia el resultado.\n")
        for a in abiertos:
            c.fin(f"{MOTOR.capitalize()} esta abierto por su cuenta (proceso {a['pid']}): cierralo primero, los dos no caben en la tarjeta.")
        c.liberar_orquestador("afinar")
        base = self.mejor = self.probar("como esta ahora", {}, mtp)
        if not base["ok"] and not base["escribe"]:
            c.fin(f"No pude medir la configuracion actual ({base['motivo']}). Mira {self.log}")
        return base

    def _medir(self, s: c.Servidor, f: dict, ctx: int) -> None:
        mid = s.nombre_modelo() or str(self.m.get("idServidor") or "")

        def pedir(texto: str, n: int) -> tuple[float, float]:
            t = time.time()
            r = s.post("/v1/chat/completions", {"model": mid, "messages": [{"role": "user", "content": texto}], "max_tokens": n,
                                               "temperature": 0.6, "reasoning_effort": "none",
                                               "chat_template_kwargs": {"enable_thinking": False}})
            return strata.velocidad(r, time.time() - t)
        pedir("Di hola.", 16)                              # calentamiento
        # mitad prosa y mitad codigo: el borrador (MTP) acierta mucho mas en codigo, y una sola cosa engaña
        v = [c.mediana([pedir(f"{i} {CUENTO}", 220)[1] for i in range(3)]), c.mediana([pedir(f"{i} {CODIGO}", 220)[1] for i in range(3)])]
        f["escribe"] = round(sum(v) / 2, 1)
        largo = min(ctx // 2, 16000)                       # lo que llena la VRAM es leer un prompt largo
        f["lee"] = round(pedir(FRASE * (largo // 30) + "\nResume en una frase.", 16)[0])
        usada, total = c.vram()
        f["vram_libre"] = total - usada
        f["ram_prestada"] = c.plataforma.ram_prestada("strata", "basalt") or 0
        f["ok"] = f["escribe"] > 0 and (not total or f["vram_libre"] >= VRAM_MINIMA_LIBRE)
        if not f["ok"]:
            f["motivo"] = "deja muy poca VRAM libre" if f["escribe"] else "no pude medir la velocidad"

    def correr(self) -> int:
        gana: dict = dict(self.m.get("strataArgs") or {})
        mtp = bool(c.ajustes(self.m["id"]).get("mtp", True))
        base, quedarse = self.empezar(mtp, strata.corriendo(), 10), self.quedarse
        # 1) VRAM que se deja libre: cada MiB que se suelta son mas expertos en la tarjeta
        actual = int(strata.valor(self.args, "--vram-reserve-mib") or 1536)
        for r in sorted({x for x in (1024, 768, 512, 384) if x < actual}, reverse=True):
            f = self.probar(f"dejar {r} MiB libres", {**gana, "--vram-reserve-mib": r}, mtp)
            if quedarse(f):
                gana["--vram-reserve-mib"] = r
            if not f["ok"]:
                break                                      # mas abajo es peor
        # 2) borrador MTP: cuantos tokens adelanta, y si conviene del todo
        if strata.valor(self.args, "--mtp"):
            if mtp:
                hoy = strata.valor(self.args, "--spec")
                for n in (2, 3, 4):
                    if str(n) != str(hoy) and quedarse(self.probar(f"MTP adelantando {n}", {**gana, "--spec": n})):
                        gana["--spec"] = n
            f = self.probar(f"{'sin' if mtp else 'con'} MTP", gana, not mtp)
            if quedarse(f):
                mtp = not mtp
        else:
            c.say("   Esta configuracion no trae MTP: en Strata es --mtp on (en otra tarjeta de 8 GB sumo cerca de un 25 %).", "amarillo")
        # 3) contexto: el doble, si casi no cuesta velocidad
        ctx = self.ctx
        while ctx < 262144:
            f = self.probar(f"contexto {ctx * 2}", gana, mtp, ctx * 2)
            if not f["ok"] or f["escribe"] < self.mejor["escribe"] * 0.95:
                break
            ctx *= 2
        self.guardar(base, self.mejor, gana, mtp, ctx)
        return 0

    def guardar(self, base: dict, mejor: dict, gana: dict, mtp: bool, ctx: int) -> None:
        f = c.LAB / f"{self.m['id']}-{time.strftime('%Y%m%d-%H%M')}.csv"
        with open(f, "w", encoding="utf-8", newline="") as h:
            w = csv.DictWriter(h, fieldnames=list(self.filas[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(self.filas)
        datos = c.leer_modelos()
        for original in datos["modelos"]:
            if original.get("id") == self.m["id"]:
                m = c.plataforma.con_afinado(json.loads(json.dumps(original)))
                m["strataArgs"] = gana or None
                m["ctxMax"] = max(ctx, self.ctx)
                m["optimizado"] = f"{time.strftime('%Y-%m-%d')}: escribe {mejor['escribe']} t/s, lee {mejor['lee']:.0f} t/s, ctx {self.ctx} ({mejor['prueba']})"
                c.plataforma.separar_afinado(original, m)
        c.guardar_modelos(datos)
        cfg = c.leer_json(c.ORQ_CFG, {})
        cfg.setdefault("ajustes", {}).setdefault(self.m["id"], {})["mtp"] = mtp
        guardar_orq(cfg)
        c.say(f"\n{base['escribe']} -> {mejor['escribe']} t/s con: {mejor['prueba']}", "verde")
        if ctx > self.ctx:
            c.say(f"Aguanta contexto {ctx} casi a la misma velocidad: subelo en Sistema si lo necesitas.")
        c.say(f"Todas las pruebas: {f}\nRecarga el modelo para usarlo:  klem cargar {self.m['id']}")


def main() -> int:
    p = argparse.ArgumentParser(prog="klem strata", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("accion", choices=["detectar", "adoptar", "afinar", "comparar", "principal", "volver"], nargs="?", default="detectar")
    p.add_argument("cual", nargs="?", default="")
    p.add_argument("--modelo", default="")
    p.add_argument("--ctx", type=int, default=0)
    p.add_argument("--auto", action="store_true", help="responde solo a las preguntas")
    a = p.parse_args()
    c.Auto.activo = a.auto
    if a.accion == "detectar":
        detectar()
        return 0
    if a.accion == "adoptar":
        return adoptar(a.cual)
    if a.accion == "comparar":
        return comparar(a.modelo, a.cual)
    if a.accion == "principal":
        return principal(a.cual or a.modelo)
    if a.accion == "volver":
        return volver()
    return Afinador(el_adoptado(a.modelo or a.cual), a.ctx).correr()


if __name__ == "__main__":
    sys.exit(main())
