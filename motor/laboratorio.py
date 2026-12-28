"""Laboratorio de llama.cpp: prueba experimentos de velocidad con un modelo real, guarda los resultados en
laboratorio/resultados-<modelo>-<binario>-<fecha>.csv y aplica a modelos.json lo que gane.

  1. Decodificacion especulativa por n-gramas (--spec-type ngram-mod): editar codigo mas rapido
  2. Carga sin mmap (--load-mode none)
  3. Checkpoints de contexto (modelos hibridos): cuanto relee el segundo mensaje de una conversacion
  4. Cache de contexto mixta (claves 8 bits, valores 4 bits): menos VRAM (solo se mide, no se aplica)
  5. Cache de expertos en la tarjeta (--moe-cache-mib, llama.cpp oficial) para los MoE con expertos en RAM, sola y con
     el MTP integrado; se compara con lo que se usa hoy (el binario de PrismML)
  6. DFlash (--spec-type draft-dflash) con los drafters *DFlash*.gguf que esten junto al modelo, con y sin n-gramas

Uso:  python motor/laboratorio.py --modelo <id> [--ctx N] [--binario RUTA] [--aplicar]   -> un modelo
      python motor/laboratorio.py --todos-los-modelos [--repetir]                          -> todos los que faltan
      python motor/laboratorio.py --solo-aplicar [--modelo <id>]                           -> aplica lo ya medido
      python motor/laboratorio.py --modelo <id> --solo-aceleradores --binario mainline     -> solo 5 y 6 (mas corto)
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import time
from pathlib import Path

import comun as c

PUERTO = 8092
CAMPOS = ["prueba", "tarea", "ok", "vram", "genera", "tokens", "borrador", "extra"]   # extra: lo agregado a la base

CODIGO = '''import json
from dataclasses import dataclass, field
from pathlib import Path

IVA = 0.19


@dataclass
class Producto:
    nombre: str
    precio: float
    stock: int = 0
    categoria: str = "general"


@dataclass
class Linea:
    producto: Producto
    cantidad: int

    def subtotal(self) -> float:
        return self.producto.precio * self.cantidad


@dataclass
class Pedido:
    cliente: str
    lineas: list = field(default_factory=list)
    descuento: float = 0.0

    def agregar(self, producto: Producto, cantidad: int) -> None:
        if cantidad <= 0:
            raise ValueError("la cantidad debe ser positiva")
        if producto.stock < cantidad:
            raise ValueError(f"no hay stock suficiente de {producto.nombre}")
        producto.stock -= cantidad
        self.lineas.append(Linea(producto, cantidad))

    def quitar(self, nombre: str) -> None:
        for linea in list(self.lineas):
            if linea.producto.nombre == nombre:
                linea.producto.stock += linea.cantidad
                self.lineas.remove(linea)


def calcular_total(pedido: Pedido) -> float:
    neto = sum(l.subtotal() for l in pedido.lineas)
    neto = neto * (1 - pedido.descuento)
    return round(neto * (1 + IVA), 2)


def resumen(pedido: Pedido) -> str:
    partes = [f"Cliente: {pedido.cliente}"]
    for l in pedido.lineas:
        partes.append(f"- {l.producto.nombre} x{l.cantidad}: {l.subtotal():.2f}")
    partes.append(f"Total con IVA: {calcular_total(pedido):.2f}")
    return "\\n".join(partes)


def cargar_catalogo(ruta: Path) -> dict:
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    catalogo = {}
    for item in datos:
        p = Producto(item["nombre"], float(item["precio"]), int(item.get("stock", 0)), item.get("categoria", "general"))
        catalogo[p.nombre] = p
    return catalogo


def guardar_pedido(pedido: Pedido, ruta: Path) -> None:
    datos = {
        "cliente": pedido.cliente,
        "descuento": pedido.descuento,
        "lineas": [{"producto": l.producto.nombre, "cantidad": l.cantidad} for l in pedido.lineas],
        "total": calcular_total(pedido),
    }
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")


def aplicar_cupon(pedido: Pedido, codigo: str) -> bool:
    cupones = {"BIENVENIDA": 0.10, "VERANO": 0.15, "FIEL": 0.05}
    if codigo.upper() in cupones:
        pedido.descuento = max(pedido.descuento, cupones[codigo.upper()])
        return True
    return False


def productos_bajo_stock(catalogo: dict, minimo: int = 5) -> list:
    return sorted((p for p in catalogo.values() if p.stock < minimo), key=lambda p: p.stock)


def total_por_categoria(pedido: Pedido) -> dict:
    totales = {}
    for l in pedido.lineas:
        totales[l.producto.categoria] = totales.get(l.producto.categoria, 0) + l.subtotal()
    return totales


def main() -> None:
    catalogo = cargar_catalogo(Path("catalogo.json"))
    pedido = Pedido("Ana")
    pedido.agregar(catalogo["Teclado"], 1)
    pedido.agregar(catalogo["Mouse"], 2)
    aplicar_cupon(pedido, "bienvenida")
    print(resumen(pedido))
    print("Total final:", calcular_total(pedido))
    guardar_pedido(pedido, Path("pedido.json"))
    for p in productos_bajo_stock(catalogo):
        print("Reponer:", p.nombre, p.stock)


if __name__ == "__main__":
    main()
'''

TAREAS = [
    ("editar", 1800, "Rename the function calcular_total to calcular_monto_total everywhere in this file (definition and "
                     f"every call). Return the COMPLETE file, only the code, no explanations.\n\n{CODIGO}\n"),
    ("nuevo", 500, "Write a Python class LRUCache with get and put in O(1) using OrderedDict, with docstrings, and three "
                   "pytest tests. Only code."),
]


def chat(s: c.Servidor, mensajes: list, maximo: int) -> dict:
    return s.post("/v1/chat/completions", {"messages": mensajes, "max_tokens": maximo, "temperature": 0,
                                           "cache_prompt": True, "chat_template_kwargs": {"enable_thinking": False}})


class Laboratorio:
    def __init__(self, mid: str, ctx: int = 0, forzado: str = "") -> None:
        self.m = c.modelo(mid)
        if not self.m:
            ids = ", ".join(x["id"] for x in c.leer_modelos().get("modelos", []))
            raise SystemExit(f"No encuentro '{mid}' en modelos.json. Ids: {ids}")
        if self.m.get("motor") == "strata":
            raise SystemExit("El laboratorio es para llama.cpp. Para Strata:  klem strata afinar")
        self.exe = c.binario(self.m, forzado)
        if not Path(self.exe).exists():
            raise SystemExit(f"No existe el binario: {self.exe}")
        aj = c.ajustes(mid)
        self.ctx = ctx or int(aj.get("ctx") or self.m.get("ctxMax") or 32768)
        self.kv = str(aj.get("kv") or "q8_0")
        self.nombre_bin = c.nombre_binario(self.exe)
        self.ayuda = c.ayuda(self.exe)
        self.filas: list[dict] = []

    def base(self, kv_k: str = "", kv_v: str = "") -> list[str]:
        m = self.m
        a = [self.exe, "-m", m["archivo"], "-ngl", str(m.get("ngl", 99)), "-c", str(self.ctx), "-fa", "on",
             "--cache-type-k", kv_k or self.kv, "--cache-type-v", kv_v or self.kv, "-np", "1",
             "--host", "127.0.0.1", "--port", str(PUERTO), "--jinja"]
        if m.get("hilos"):
            a += ["-t", str(m["hilos"])]
        if m.get("ubatch"):
            a += ["-ub", str(m["ubatch"]), "-b", str(max(2048, int(m["ubatch"])))]
        return a + c.args_expertos(m, self.exe) + [str(x) for x in m.get("extra") or []]

    def servidor(self, etiqueta: str, args: list[str]) -> c.Servidor:
        return c.Servidor(args, PUERTO, c.LAB / f"llama-{etiqueta}.log")

    def medir(self, etiqueta: str, args: list[str]) -> bool:
        c.say(f"-> {etiqueta}", "blanco")
        extra = " ".join(args[len(self.base()):])
        with self.servidor(etiqueta, args) as s:
            if not s.esperar():
                c.say(f"   no cargo (ver laboratorio/llama-{etiqueta}.log)", "amarillo")
                self.filas.append({"prueba": etiqueta, "tarea": "-", "ok": False, "extra": extra})
                return False
            vr = c.vram()[0]
            for nombre, maximo, texto in TAREAS:
                msgs = [{"role": "user", "content": texto}]
                try:
                    chat(s, msgs, 16)                       # calentamiento (y deja el prompt en cache)
                    tgs, acept, gen = [], "", 0
                    for _ in range(2):
                        t = chat(s, msgs, maximo)["timings"]
                        tgs.append(float(t.get("predicted_per_second", 0)))
                        if t.get("draft_n"):
                            acept = f"{t.get('draft_n_accepted', 0)}/{t['draft_n']}"
                        gen = int(t.get("predicted_n", 0))
                    # con n-gramas la 2a vuelta copia la respuesta de la 1a (misma pregunta, temperatura 0): 26-10, Bonsai
                    # "nuevo" 54 -> 170 t/s con 448/448 aceptados. Solo cuenta la primera vuelta
                    tg = round(tgs[0] if "ngram" in extra else sum(tgs) / len(tgs), 1)
                    self.filas.append({"prueba": etiqueta, "tarea": nombre, "ok": True, "vram": vr, "genera": tg,
                                       "tokens": gen, "borrador": acept, "extra": extra})
                    c.say(f"   {nombre:<7} genera {tg:6} t/s   ({gen} tokens"
                          f"{', borrador aceptado ' + acept if acept else ''})   VRAM {vr} MiB", "verde")
                except Exception as e:
                    c.say(f"   {nombre}: fallo ({e})", "amarillo")
                    self.filas.append({"prueba": etiqueta, "tarea": nombre, "ok": False, "extra": extra})
        return True

    def conversacion(self, etiqueta: str, args: list[str]) -> None:
        """Conversacion de 2 turnos: cuanto relee el modelo en el segundo mensaje."""
        c.say(f"-> {etiqueta} (conversacion)", "blanco")
        largo = f"Reference file:\n{CODIGO}\n" * 6 + "\nThese are project notes and code the assistant must keep in mind."
        with self.servidor(etiqueta, args) as s:
            if not s.esperar():
                c.say(f"   no cargo (ver laboratorio/llama-{etiqueta}.log)", "amarillo")
                self.filas.append({"prueba": etiqueta, "tarea": "conversacion", "ok": False})
                return
            try:
                m1 = [{"role": "system", "content": largo},
                      {"role": "user", "content": "In one sentence: what does calcular_total do?"}]
                r1 = chat(s, m1, 80)
                m2 = m1 + [{"role": "assistant", "content": r1["choices"][0]["message"].get("content") or ""},
                           {"role": "user", "content": "And what does aplicar_cupon return?"}]
                r2 = chat(s, m2, 60)
                n1, n2 = int(r1["timings"]["prompt_n"]), int(r2["timings"]["prompt_n"])
                s2 = round(float(r2["timings"].get("prompt_ms", 0)) / 1000, 1)
                c.say(f"   1er mensaje leyo {n1} tokens; 2do mensaje releyo {n2} tokens en {s2} s", "verde")
                self.filas.append({"prueba": etiqueta, "tarea": "conversacion", "ok": True, "vram": c.vram()[0],
                                   "genera": "", "tokens": n2, "borrador": f"2do mensaje: releyo {n2} de {n1 + 20} tokens en {s2} s"})
            except Exception as e:
                c.say(f"   fallo: {e}", "amarillo")
                self.filas.append({"prueba": etiqueta, "tarea": "conversacion", "ok": False})

    def correr(self, solo_aceleradores: bool = False) -> Path:
        c.say(f"=== Laboratorio: {self.m['nombre']} ===", "cian")
        c.say(f"Binario: {self.exe}")
        c.say(f"Contexto: {self.ctx} con cache {self.kv}   (tarda unos 15-30 minutos; no uses el chat ni ComfyUI mientras)")
        c.LAB.mkdir(exist_ok=True)
        (c.LAB / f"ayuda-{self.nombre_bin}.txt").write_text(self.ayuda, encoding="utf-8")
        ngram = "ngram-mod" in self.ayuda
        c.say(f"N-gramas: {'ngram-mod' if ngram else 'este binario no los trae'}\n")
        c.liberar_orquestador("medir")
        c.say("== 1. Base, n-gramas (ngram-mod) y carga sin mmap ==", "cian")
        self.medir("base", self.base())
        if ngram and (not solo_aceleradores or self.m.get("specNgram")):
            self.medir("spec-ngram-mod", self.base() + ["--spec-type", "ngram-mod"])
        if not solo_aceleradores:
            self.experimentos_viejos()
        self.aceleradores()
        f = c.LAB / f"resultados-{self.m['id']}-{self.nombre_bin}-{time.strftime('%Y%m%d-%H%M')}.csv"
        with open(f, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=CAMPOS, lineterminator="\n")
            w.writeheader()
            w.writerows({k: x.get(k, "") for k in CAMPOS} for x in self.filas)
        c.say(f"\nGuardado en {f}", "verde")
        return f

    def experimentos_viejos(self) -> None:
        """Fases 1 (sin mmap), 2 y 3 del laboratorio de siempre."""
        if "--load-mode" in self.ayuda:
            self.medir("load-mode-none", self.base() + ["--load-mode", "none"])
        c.say("\n== 2. Segundo mensaje de una conversacion: cuanto relee ==", "cian")
        self.conversacion("conv-base", self.base())
        if "checkpoint-min-step" in self.ayuda:
            self.conversacion("conv-checkpoints", self.base() + ["--checkpoint-min-step", "1024", "--ctx-checkpoints", "48"])
        if self.kv == "q8_0":
            c.say("\n== 3. Cache de contexto mixta (claves 8 bits, valores 4 bits) ==", "cian")
            self.medir("kv-q8-q4", self.base("q8_0", "q4_0"))

    def _media(self, prueba: str) -> float:
        vs = [x["genera"] for x in self.filas if x["prueba"] == prueba and x.get("ok") and x.get("genera")]
        return sum(vs) / len(vs) if len(vs) == len(TAREAS) else 0.0

    def aceleradores(self) -> None:
        """5. Cache de expertos en la tarjeta (+ MTP integrado) y 6. DFlash. Se mide con este binario y, si no es el
        de PrismML, tambien lo de hoy con el de PrismML (para que el cambio de binario se decida midiendo)."""
        m = self.m
        mtp_integrado = "mtp" in Path(m["archivo"]).name.lower() and not m.get("mtp") and "draft-mtp" in self.ayuda

        def mtp(k: int) -> list[str]:
            return ["--spec-type", "draft-mtp", "--spec-draft-n-max", str(k)]
        expertos = m.get("cpuMoe") or m.get("otCpu")
        if expertos and "moe-cache-mib" in self.ayuda:
            c.say("\n== 5. Cache de expertos en la tarjeta (--moe-cache-mib) ==", "cian")
            prism = c.LLAMA_EXE
            if Path(prism).exists() and Path(prism).resolve() != Path(self.exe).resolve():
                self.medir("base-prism", [prism] + self.base()[1:])           # lo que se usa hoy
                if mtp_integrado:
                    self.medir("mtp1-prism", [prism] + self.base()[1:] + mtp(1))
            if mtp_integrado:
                self.medir("mtp1", self.base() + mtp(1))

            def barrido(prefijo: str, previo: list[str], ref: str) -> None:
                """Caches cada vez mas grandes mientras quepan (con lo que deja libre la prueba 'ref'), y con MTP."""
                usado = next((x["vram"] for x in self.filas if x["prueba"] == ref and x.get("vram")), 0)
                libre = c.vram()[1] - usado - 700 if usado else 4096      # 700 MiB de margen para el escritorio
                c.say(f"   VRAM libre con {ref}: ~{libre} MiB")
                mejor, vel = 0, self._media(ref)
                for mib in [n for n in (512, 1024, 1536, 2048, 3072, 4096, 5120) if n <= libre]:
                    et = f"{prefijo}cache-{mib}"
                    if not self.medir(et, self.base() + previo + ["--moe-cache-mib", str(mib)]):
                        break                                           # no cupo: las mas grandes tampoco
                    if self._media(et) > vel:
                        mejor, vel = mib, self._media(et)
                if mejor and mtp_integrado:
                    for k in (1, 2):
                        self.medir(f"{prefijo}cache-{mejor}-mtp{k}", self.base() + previo + ["--moe-cache-mib", str(mejor)] + mtp(k))
            barrido("moe-", [], "base")
            # Todos los expertos en la RAM: libera la VRAM de las capas de expertos que estaban fijas en la tarjeta para que
            # la cache guarde ahi los que MAS se usan de todas las capas (con contexto grande la base no deja sitio)
            if self.medir("cmoe", self.base() + ["--n-cpu-moe", "999"]):
                barrido("cmoe-", ["--n-cpu-moe", "999"], "cmoe")
        # los drafters de Bonsai 2 27B solo sirven para el (Tiel y Qwen3.6 viven en la misma carpeta: se mira el nombre)
        drafters = sorted(Path(m["archivo"]).parent.glob("*DFlash*.gguf")) if "bonsai" in Path(m["archivo"]).name.lower() else []
        if drafters and "draft-dflash" in self.ayuda:
            c.say("\n== 6. DFlash (borrador por bloques) ==", "cian")
            mejor, vel = None, 0.0
            for d in drafters:
                tag = "full" if "FullRank" in d.name else "svd" if "SVD" in d.name else d.stem[-10:]
                for n in (2, 3, 4):
                    et = f"dflash-{tag}-n{n}"
                    if not self.medir(et, self.base() + ["-md", str(d), "-ngld", "99", "--spec-type", "draft-dflash",
                                                         "--spec-draft-n-max", str(n)]):
                        break
                    if self._media(et) > vel:
                        mejor, vel = (d, tag, n), self._media(et)
            if mejor and "ngram-mod" in self.ayuda:
                d, tag, n = mejor
                self.medir(f"dflash-{tag}-n{n}-ngram", self.base() + ["-md", str(d), "-ngld", "99", "--spec-type",
                                                                      "draft-dflash,ngram-mod", "--spec-draft-n-max", str(n)])


# ---------------------------------------------------------------- decidir y aplicar
def ultimo_csv(mid: str) -> Path | None:
    archivos = sorted(c.LAB.glob(f"resultados-{mid}-*.csv"), key=lambda f: f.stat().st_mtime)
    return archivos[-1] if archivos else None


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def decidir(f: Path) -> tuple[dict, list[str]]:
    filas = list(csv.DictReader(open(f, encoding="utf-8-sig")))
    g = {(r["prueba"], r["tarea"]): r for r in filas if r.get("ok") == "True"}

    def vel(prueba, tarea):
        return _num((g.get((prueba, tarea)) or {}).get("genera"))
    be, bn = vel("base", "editar"), vel("base", "nuevo")
    res, notas = {}, []
    if be and bn:
        se, sn = vel("spec-ngram-mod", "editar"), vel("spec-ngram-mod", "nuevo")
        if se and sn:
            gana = (se + sn) / (be + bn) >= 1.08 and sn >= bn * 0.9
            res["specNgram"] = gana
            notas.append(f"ngram {'SI' if gana else 'no'} (editar {be}->{se}, nuevo {bn}->{sn} t/s)")
        le, ln = vel("load-mode-none", "editar"), vel("load-mode-none", "nuevo")
        if le and ln:
            gana = (le + ln) / (be + bn) >= 1.03
            res["sinMmap"] = gana
            notas.append(f"sin mmap {'SI' if gana else 'no'} ({(be + bn) / 2:.1f}->{(le + ln) / 2:.1f} t/s)")
    cb = _num((g.get(("conv-base", "conversacion")) or {}).get("tokens"))
    cc = _num((g.get(("conv-checkpoints", "conversacion")) or {}).get("tokens"))
    if cb and cc:
        gana = cc < cb * 0.5 and cb > 200
        res["checkpoints"] = gana
        notas.append(f"checkpoints {'SI' if gana else 'no'} (relee {int(cb)}->{int(cc)} tokens)")
    decidir_aceleradores(f, filas, res, notas)
    return res, notas


def _opcion(extra: str, nombre: str) -> str:
    partes = (extra or "").split()
    return partes[partes.index(nombre) + 1] if nombre in partes[:-1] else ""


def decidir_aceleradores(f: Path, filas: list, res: dict, notas: list) -> None:
    """5 y 6. Gana la configuracion mas rapida (media de las dos tareas) si le saca 5% a la base (8% DFlash).
    Las claves "aj:x" van a ajustes[id] de orquestador.json; None = quitar la clave."""
    vel: dict[str, list] = {}
    extra: dict[str, str] = {}
    for r in filas:
        if r.get("ok") == "True" and _num(r.get("genera")):
            vel.setdefault(r["prueba"], []).append(_num(r["genera"]))
            extra[r["prueba"]] = r.get("extra") or ""
    media = {p: sum(v) / len(v) for p, v in vel.items() if len(v) == len(TAREAS)}
    base = media.get("base")
    if not base:
        return
    binario = re.search(r"-(llama[^-]*|binario)-\d{8}-\d{4}\.csv$", f.name)
    if any(p.startswith(("moe-cache-", "cmoe")) for p in media):
        cands = {p: v for p, v in media.items() if p in ("base", "mtp1") or p.startswith(("moe-cache-", "cmoe"))}
        mejor = max(cands, key=cands.get)
        hoy = max([v for p, v in media.items() if p.endswith("-prism")] or [0])
        mib = int(_opcion(extra[mejor], "--moe-cache-mib") or 0)
        k = int(_opcion(extra[mejor], "--spec-draft-n-max") or 0) if "draft-mtp" in extra[mejor] else 0
        gana = bool(mib) and cands[mejor] >= base * 1.05 and cands[mejor] >= hoy * 1.03
        res["moeCacheMib"] = mib if gana else None
        if gana:
            res["aj:mtp"] = bool(k)
            if k:
                res["aj:mtpN"] = k
            if "--n-cpu-moe" in extra[mejor]:
                res["cpuMoe"] = int(_opcion(extra[mejor], "--n-cpu-moe"))     # todos los expertos en RAM
            if binario and binario.group(1) == "llama.cpp":
                res["binario"] = "mainline"
        notas.append(f"cache de expertos {'SI ' + str(mib) + ' MiB' + (f' + MTP {k}' if k else '') if gana else 'no'} "
                     f"(hoy {hoy:.1f}, base {base:.1f}, mejor {mejor} {cands[mejor]:.1f} t/s)")
    dfl = {p: v for p, v in media.items() if p.startswith("dflash-")}
    if dfl:
        mejor = max(dfl, key=dfl.get)
        ref = max(base, media.get("spec-ngram-mod", 0))
        gana = dfl[mejor] >= ref * 1.08
        res["dflash"] = _opcion(extra[mejor], "-md") if gana else None
        res["dflashN"] = int(_opcion(extra[mejor], "--spec-draft-n-max")) if gana else None
        if gana:
            res["specNgram"] = "ngram-mod" in extra[mejor]
        notas.append(f"DFlash {'SI (' + mejor + ')' if gana else 'no'} ({ref:.1f} -> {dfl[mejor]:.1f} t/s, sin pensar)")


def aplicar(solo: str = "") -> None:
    """Aplica a modelos.json lo que gano (deja copia en modelos.json.antes-laboratorio la primera vez)."""
    datos = c.leer_modelos()
    copia = c.MODFILE.with_name("modelos.json.antes-laboratorio")
    if not copia.exists():
        shutil.copy2(c.MODFILE, copia)
    cambios = []
    cfg = c.leer_json(c.ORQ_CFG, {})
    ajustes = cfg.setdefault("ajustes", {})
    cambio_aj = False
    for original in datos.get("modelos", []):
        m = c.plataforma.con_afinado(json.loads(json.dumps(original)))
        f = ultimo_csv(m["id"])
        if not f or m.get("motor") == "strata" or (solo and m["id"] != solo):
            continue
        res, notas = decidir(f)
        for k, v in res.items():
            if k.startswith("aj:"):
                ajustes.setdefault(m["id"], {})[k[3:]] = v
                cambio_aj = True
            elif v:
                m[k] = v
            else:
                m.pop(k, None)
        if notas:
            m["laboratorio"] = time.strftime("%Y-%m-%d") + ": " + "; ".join(notas)
            cambios.append(f"- {m['nombre']}: " + "; ".join(notas))
        c.plataforma.separar_afinado(original, m)
    c.guardar_modelos(datos)
    if cambio_aj:                                  # ajustes del orquestador (MTP con la cache de expertos)
        c.ORQ_CFG.with_suffix(".tmp").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        c.plataforma.reemplazar(c.ORQ_CFG.with_suffix(".tmp"), c.ORQ_CFG)
    c.say("\n=== Aplicado a modelos.json ===", "cian")
    c.say("\n".join(cambios) or "(no habia resultados)")
    c.say("\nRecarga el modelo para usarlo. El boton 'Ngram' de la app sigue mandando por sobre esto.")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--modelo", default="")
    p.add_argument("--ctx", type=int, default=0)
    p.add_argument("--binario", default="")
    p.add_argument("--aplicar", action="store_true", help="al terminar, aplicar lo que gano a modelos.json")
    p.add_argument("--todos-los-modelos", action="store_true", help="probar los modelos que todavia no tienen resultados")
    p.add_argument("--repetir", action="store_true", help="con --todos-los-modelos: volver a probar tambien los ya medidos")
    p.add_argument("--solo-aplicar", action="store_true", help="no medir: solo aplicar los resultados que ya hay")
    p.add_argument("--solo-aceleradores", action="store_true",
                   help="medir solo la base, la cache de expertos y DFlash (fases 5 y 6)")
    p.add_argument("--auto", action="store_true")
    a = p.parse_args()
    c.Auto.activo = a.auto
    if a.solo_aplicar:
        aplicar(a.modelo)
        return
    if a.todos_los_modelos:
        lista = [c.modelo(m["id"]) for m in c.leer_modelos().get("modelos", []) if m.get("motor", "llama") != "strata"]
        lista = [m for m in lista if m and m.get("archivo") and Path(m["archivo"]).exists()]
        faltan = [m for m in lista if a.repetir or not ultimo_csv(m["id"])]
        c.Auto.activo = True
        c.say(f"Modelos a probar: {len(faltan)} de {len(lista)} (unos 10-30 min cada uno; no uses el chat mientras)")
        for i, m in enumerate(faltan, 1):
            c.say(f"\n[{i}/{len(faltan)}] {m['nombre']}", "cian")
            try:
                Laboratorio(m["id"], a.ctx, a.binario).correr(a.solo_aceleradores)
            except SystemExit as e:
                c.say(str(e), "amarillo")
        aplicar()
        return
    if not a.modelo:
        p.error("falta --modelo (o usa --todos-los-modelos / --solo-aplicar)")
    Laboratorio(a.modelo, a.ctx, a.binario).correr(a.solo_aceleradores)
    if a.aplicar:
        aplicar(a.modelo)
    else:
        c.say("Para aplicar lo que gano:  python motor/laboratorio.py --solo-aplicar --modelo " + a.modelo, "cian")


if __name__ == "__main__":
    main()
