"""Optimizador de parametros de llama.cpp: prueba configuraciones, mide VRAM y velocidad y guarda la mejor en modelos.json.

Fase 1 (lo que mas pesa):
  - MoE (ej. 35B-A3B): cuantas capas de expertos dejar en RAM (cpuMoe) para el contexto pedido.
  - Normal que cabe: el contexto maximo que cabe en la tarjeta.
  - Normal que no cabe: cuantas capas poner en la tarjeta (ngl).
Fase 2: tamano de lote (-ub): cambia la velocidad de LECTURA de prompts largos (Cline, chats largos).
Fase 3: hilos de CPU (solo si parte del modelo corre en la CPU).
Fase 4 (solo MoE): reparto fino con --override-tensor por tercios de capa (up / gate / down) y lotes grandes.
Fase 5: laboratorio (ngram, sin mmap, checkpoints) con motor/laboratorio.py.
Cada medicion de generacion se repite 3 veces y se usa la mediana. En Linux un desborde de VRAM hace fallar la carga
(no hay "memoria compartida" como en Windows); igual se mira la velocidad por si el driver presta RAM. En Windows el driver
no falla: usa RAM y todo va mucho mas lento, asi que manda la velocidad. "compartida" dice cuanta RAM uso la tarjeta (con
expertos en RAM siempre hay algo: llama.cpp la reserva para copiar mas rapido). Lo medido en Windows se guarda aparte.

Uso:  python motor/optimizar.py --modelo <id> [--ctx 32768] [--kv q8_0] [--solo-fase4] [--auto]
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import subprocess
import sys
import time
from dataclasses import asdict, dataclass

import comun as c
import strata

PUERTO = 8091
MARGEN = 300                   # MiB minimos libres en la tarjeta
LOTES = (512, 1024, 2048)      # valores de -ub (512 es el de fabrica)
HILOS = (6, 5, 4)              # Ryzen 5 5600: 6 nucleos fisicos
FRASE = "The history of computing spans mechanical calculators, vacuum tubes, transistors and integrated circuits. "


@dataclass
class Prueba:
    ctx: int
    ngl: int = 99
    cpuMoe: int = 0
    ub: int = 512
    hilos: int = 6
    largo: bool = False          # medir tambien la lectura de un prompt largo
    tercios: int = 0             # fase 4: tercios de capa de expertos en RAM
    minLargo: float = 0.0        # la lectura larga tiene que ser al menos esto (si no, desborda)


@dataclass
class Resultado:
    ctx: int
    ngl: int
    cpuMoe: int
    tercios: int
    ub: int
    hilos: int
    ok: bool = False
    vram: int = 0
    tg: float = 0.0
    pp: float = 0.0
    ppLargo: float = 0.0
    motivo: str = ""
    compartida: int = 0          # MiB de RAM que uso la tarjeta (solo Windows)


def patrones_ot(t: int) -> list[str]:
    """--override-tensor para dejar en RAM 't' tercios de capas de expertos: capas completas 0..(t/3 - 1) y, de la
    siguiente, primero ffn_up y luego tambien ffn_gate."""
    completas, resto = divmod(t, 3)
    p = []
    if completas:
        p.append("blk\\.(" + "|".join(str(i) for i in range(completas)) + ")\\.ffn_.*_exps\\.weight")
    if resto == 1:
        p.append(f"blk\\.{completas}\\.ffn_up_exps\\.weight")
    if resto == 2:
        p.append(f"blk\\.{completas}\\.ffn_(up|gate)_exps\\.weight")
    return p


class Optimizador:
    def __init__(self, a) -> None:
        self.a = a
        self.m = c.modelo(a.modelo)
        if not self.m:
            c.fin(f"No encuentro '{a.modelo}' en modelos.json.")
        if strata.externo(self.m):
            c.fin(f"Este {self.m['motor']} esta agregado a mano: con  klem {self.m['motor']} adoptar  Klem lo puede afinar.")
        if not self.m.get("archivo") or not c.Path(self.m["archivo"]).exists():
            c.fin(f"No existe el archivo del modelo: {self.m.get('archivo')}")
        self.exe = c.binario(self.m)
        self.ayuda = c.ayuda(self.exe)
        aj = c.ajustes(a.modelo)
        self.vision = bool(aj.get("vision") and self.m.get("mmproj") and c.Path(self.m["mmproj"]).exists())
        self.mtp = bool(aj.get("mtp", True) and self.m.get("mtp") and c.Path(self.m["mtp"]).exists()
                        and "draft-mtp" in self.ayuda)
        self.hilos_base = int(self.m.get("hilos") or 6)
        self.es_moe = bool(self.m.get("cpuMoe") or re.search(r"(?i)-A\d+(\.\d+)?B|moe", self.m["archivo"]))
        self.gb = c.Path(self.m["archivo"]).stat().st_size / 2**30
        self.resultados: list[Resultado] = []
        self.min_tg = 0.0        # debajo de esto se considera que desborda
        self.min_pp = 0.0
        self.n_capas = 0
        self.limite = 0
        tok = min(8000, max(1000, a.ctx - 1024))
        self.prompt_corto = FRASE * 45 + "\nWrite a short story about a lighthouse keeper."
        self.prompt_largo = FRASE * (tok // 18) + "\nSummarize the text above in one sentence."

    # ------------------------------------------------------------ una prueba
    def correr(self, o: Prueba) -> Resultado:
        desc = f"ctx {o.ctx}"
        if o.ngl < 99:
            desc += f", capas en tarjeta {o.ngl}"
        if o.tercios:
            desc += f", expertos en RAM {o.tercios // 3} capas + {o.tercios % 3}/3"
        elif o.cpuMoe:
            desc += f", expertos en RAM {o.cpuMoe}"
        if o.ub != 512:
            desc += f", lote {o.ub}"
        if o.hilos != self.hilos_base:
            desc += f", hilos {o.hilos}"
        c.say(f"-> Probando {desc} ...", "blanco")
        args = [self.exe, "-m", self.m["archivo"], "-ngl", str(o.ngl), "-c", str(o.ctx), "-fa", "on",
                "--cache-type-k", self.a.kv, "--cache-type-v", self.a.kv, "-np", "1", "--host", "127.0.0.1",
                "--port", str(PUERTO), "-t", str(o.hilos), "-ub", str(o.ub), "-b", str(max(2048, o.ub))]
        if self.mtp:
            args += ["-md", self.m["mtp"], "--spec-type", "draft-mtp", "-ngld", "99"]
        if self.vision:
            args += ["--mmproj", self.m["mmproj"]] + (["--no-mmproj-offload"] if self.m.get("mmprojEnRam") else [])
        if o.tercios:
            args += [x for p in patrones_ot(o.tercios) for x in ("-ot", f"{p}=CPU")]
        elif o.cpuMoe:
            args += c.args_expertos(self.m, self.exe, o.cpuMoe)
        r = Resultado(o.ctx, o.ngl, o.cpuMoe, o.tercios, o.ub, o.hilos)
        with c.Servidor(args, PUERTO, c.LAB / "optimizar-llama.log") as s:
            listo = s.esperar()
            if not self.n_capas and (mm := re.search(r"n_layer\s*=\s*(\d+)", s.texto_log())):
                self.n_capas = int(mm.group(1))
            if not listo:
                r.motivo = "no cargo (sin memoria o error)" if s.proc.poll() is not None else "no respondio a tiempo"
            else:
                self._medir(s, o, r)
        if r.vram:
            lect = f"   lee prompt largo {r.ppLargo:.0f} t/s" if o.largo else ""
            comp = f" (+{r.compartida} de RAM)" if r.compartida else ""
            c.say(f"   VRAM {r.vram} MiB{comp}   genera {r.tg} t/s   lee {r.pp:.0f} t/s{lect}   {'OK' if r.ok else r.motivo}",
                  "verde" if r.ok else "amarillo")
        else:
            c.say("   " + r.motivo, "amarillo")
        self.resultados.append(r)
        return r

    def _completar(self, s: c.Servidor, prompt: str, n: int) -> dict:
        # ignore_eos: obliga a generar todos los tokens pedidos (si el modelo "termina" antes, no hay nada que medir)
        return s.post("/completion", {"prompt": prompt, "n_predict": n, "cache_prompt": False, "temperature": 0.7,
                                      "ignore_eos": True}, timeout=600)["timings"]

    def _medir(self, s: c.Servidor, o: Prueba, r: Resultado) -> None:
        r.vram = c.vram()[0]
        r.compartida = c.plataforma.vram_compartida(s.proc.pid) or 0
        try:
            self._completar(s, self.prompt_corto, 32)            # calentamiento
            tgs, pps = [], []
            for _ in range(5):
                if len(tgs) >= 3:
                    break
                t = self._completar(s, self.prompt_corto, 128)
                if int(t.get("predicted_n", 0)) >= 32 and float(t.get("predicted_per_second", 0)) > 0:
                    tgs.append(float(t["predicted_per_second"]))
                pps.append(float(t.get("prompt_per_second", 0)))
                if self.min_tg and tgs and tgs[-1] < self.min_tg * 0.6:
                    break                                         # ya es muy lenta: esta desbordando
            if not tgs:
                raise RuntimeError("el modelo no genero texto en 5 intentos")
            r.tg, r.pp = round(c.mediana(tgs), 1), round(c.mediana(pps))
            if o.largo:
                r.ppLargo = round(float(self._completar(s, self.prompt_largo, 8).get("prompt_per_second", 0)))
        except Exception as e:
            r.motivo = f"fallo al generar: {e}"
            return
        r.ok = r.vram <= self.limite
        if not r.ok:
            r.motivo = "desborda la VRAM"
        elif o.largo and r.pp and r.ppLargo < r.pp * 0.5:
            r.ok, r.motivo = False, f"lee el prompt largo muy lento ({r.ppLargo:.0f} t/s): se esta desbordando"
        elif o.largo and o.minLargo and r.ppLargo < o.minLargo:
            r.ok, r.motivo = False, f"lectura de prompt largo ({r.ppLargo:.0f} t/s) no mejora con este lote: se desborda"
        elif self.min_pp and r.pp < self.min_pp:
            r.ok, r.motivo = False, f"lee muy lento ({r.pp:.0f} t/s): se esta desbordando"
        elif self.min_tg and r.tg < self.min_tg:
            r.ok, r.motivo = False, f"muy lento ({r.tg} t/s): se esta desbordando"

    # ------------------------------------------------------------ fases
    def preparar(self) -> None:
        a = self.a
        c.say(f"=== Optimizador: {self.m['nombre']} ===", "cian")
        c.say(f"Archivo: {self.gb:.1f} GB   Tipo: {'MoE' if self.es_moe else 'normal'}   Contexto: {a.ctx}   Cache: {a.kv}")
        if self.vision:
            c.say("Vision activada: las pruebas incluyen el mmproj.")
        if self.mtp:
            c.say("MTP activado: las pruebas incluyen el borrador MTP.")
        c.say("Cada prueba carga el modelo y mide. En total tarda entre 10 y 30 minutos.")
        c.say("Mientras corre no uses juegos ni ComfyUI: lo que ocupe la tarjeta cambia el resultado.\n")
        c.liberar_orquestador("optimizar")
        if c.puerto_ocupado(8188):
            c.say("ComfyUI esta abierto y usa VRAM. Cierralo para medir bien.", "amarillo")
            if c.preguntar("Sigo igual? (s/n)", "s").lower() != "s":
                c.fin("Cancelado.")
        usado, total = c.vram()
        if not total:
            c.fin("No pude leer la VRAM con nvidia-smi.")
        self.total, self.usado0 = total, usado
        self.limite = total - MARGEN
        c.say(f"VRAM en uso antes de cargar: {usado} MiB de {total} (limite para pruebas: {self.limite} MiB)")
        if usado > 1200:
            c.say(f"Otras aplicaciones ya usan {usado} MiB de la tarjeta (navegador, Discord, juegos...).", "amarillo")
            c.say("Lo que se optimice ahora deja ese espacio libre para ellas.", "amarillo")
            if c.preguntar("Sigo igual? (s/n)", "s").lower() != "s":
                c.fin("Cancelado. Cierra esas aplicaciones y vuelve a intentar.")
        c.say()

    def fase1_moe(self, g: dict) -> Resultado:
        ctx, hb = self.a.ctx, self.hilos_base
        base = self.correr(Prueba(ctx, cpuMoe=99, hilos=hb))      # todo en RAM: lo que menos VRAM usa
        if not base.ok:
            c.fin(f"Ni con todos los expertos en RAM cabe este contexto ({ctx}). Prueba con menos contexto o cache q4_0.")
        self.min_tg, self.min_pp = base.tg * 0.9, base.pp * 0.7
        n = self.n_capas or 48
        c.say(f"El modelo tiene {n} capas. Busco cuantas puedo pasar a la tarjeta...", "cian")
        lo, hi, mejor = -1, n, base
        # una prueba chica (4 capas en la tarjeta) dice cuanto ocupa cada capa de expertos: con eso se salta al punto justo
        sonda = max(0, n - 4)
        t = self.correr(Prueba(ctx, cpuMoe=sonda, hilos=hb))
        por_capa = (t.vram - base.vram) / (n - sonda) if t.ok else 0
        if t.ok and por_capa < 50:
            hi = sonda                       # las ultimas capas casi no pesan (seguramente MTP): se busca por mitades
            mejor = t if t.tg >= mejor.tg else mejor
            c.say(f"   Las ultimas capas casi no ocupan VRAM ({por_capa:.0f} MiB c/u): busco por mitades.")
        elif t.ok and t.vram > base.vram:
            hi = sonda
            mejor = t if t.tg >= mejor.tg else mejor
            caben = int((self.limite - base.vram) // por_capa)
            pred = min(sonda, max(0, n - caben))
            c.say(f"   Cada capa de expertos ocupa ~{por_capa:.0f} MiB: deberian caber {caben} (expertos en RAM: {pred})", "cian")
            if pred < sonda:
                t = self.correr(Prueba(ctx, cpuMoe=pred, hilos=hb))
                if t.ok:
                    hi, lo = pred, max(-1, pred - 2)
                    mejor = t if t.tg >= mejor.tg else mejor
                else:
                    lo = pred
        elif not t.ok:
            lo = sonda
        while hi - lo > 1:
            mid = (lo + hi) // 2
            t = self.correr(Prueba(ctx, cpuMoe=mid, hilos=hb))
            if t.ok:
                hi = mid
                mejor = t if t.tg >= mejor.tg else mejor
            else:
                lo = mid
        if hi + 2 <= n:                      # dejar margen a veces es mas rapido
            c.say(f"   (prueba de margen: 2 capas mas en RAM que el minimo ({hi}))")
            t = self.correr(Prueba(ctx, cpuMoe=hi + 2, hilos=hb))
            if t.ok and (t.tg > mejor.tg * 1.02 or (t.tg >= mejor.tg * 0.98 and t.pp >= mejor.pp * 1.08)):
                mejor = t
        g.update(cpuMoe=mejor.cpuMoe, ctx=ctx)
        return mejor

    def fase1_normal(self, g: dict) -> Resultado:
        ctx, hb = self.a.ctx, self.hilos_base
        ctx_ref = min(4096, ctx)
        tam = int(self.gb * 1024)
        if tam + 400 > self.limite - self.usado0:
            c.say(f"El modelo ({tam} MiB) no cabe entero en la VRAM libre; paso directo a repartir capas.", "cian")
            ref = Resultado(ctx_ref, 99, 0, 0, 512, hb)
        else:
            ref = self.correr(Prueba(ctx_ref, hilos=hb))
        if ref.ok:
            self.min_tg = ref.tg * 0.75
            c.say(f"Velocidad de referencia con contexto {ctx_ref}: {ref.tg} t/s. Bajo {self.min_tg:.1f} t/s es desborde.", "cian")
            full = ref if ctx <= ctx_ref else self.correr(Prueba(ctx, hilos=hb))
        else:
            full = ref
        if ref.ok and not full.ok:
            c.say(f"Con contexto {ctx} no cabe. Busco el maximo que si cabe...", "cian")
            lo, hi, mejor = ctx_ref, ctx, ref
            while hi - lo > 2048:
                cc = (lo + hi) // 2 // 1024 * 1024
                t = self.correr(Prueba(cc, hilos=hb))
                lo, mejor, hi = (cc, t, hi) if t.ok else (lo, mejor, cc)
            g.update(ctx=lo, ctxBuscado=True, ngl=None)
            return mejor
        if full.ok:
            c.say("Cabe entero. Busco el contexto maximo...", "cian")
            mejor, lo, hi, paso = full, ctx, 0, ctx
            while True:                      # subir duplicando hasta que no quepa (tope 262144)
                cc = min(lo + paso, 262144)
                if cc <= lo:
                    break
                t = self.correr(Prueba(cc, hilos=hb))
                if not t.ok:
                    hi = cc
                    break
                lo, mejor, paso = cc, t, paso * 2
            while hi and hi - lo > 4096:
                cc = (lo + hi) // 2 // 1024 * 1024
                t = self.correr(Prueba(cc, hilos=hb))
                lo, mejor, hi = (cc, t, hi) if t.ok else (lo, mejor, cc)
            g.update(ctx=lo, ctxBuscado=True, ngl=None)
            return mejor
        n = self.n_capas or 64
        c.say(f"No cabe entero. Busco cuantas de sus {n} capas caben en la tarjeta...", "cian")
        lo, hi, mejor = 0, n + 1, None
        while hi - lo > 1:
            mid = (lo + hi) // 2
            t = self.correr(Prueba(ctx, ngl=mid, hilos=hb))
            if t.ok and mejor and t.tg < mejor.tg * 0.8:     # con mas capas en la tarjeta deberia ir MAS rapido
                t.ok = False
                c.say("   (mas lento que con menos capas: esta desbordando)", "amarillo")
            lo, mejor, hi = (mid, t, hi) if t.ok else (lo, mejor, mid)
        if not mejor:
            c.fin("No logre una configuracion que funcione con este contexto.")
        g.update(ngl=mejor.ngl, ctx=ctx)
        return mejor

    def fase2_lotes(self, g: dict, mejor: Resultado, ngl: int, moe: int, ctx: int) -> Resultado:
        c.say("\n== Fase 2: tamano de lote (velocidad al leer prompts largos) ==", "cian")
        cands: list[Resultado] = []
        for ub in LOTES:
            min_l = cands[-1].ppLargo * 1.10 if cands else 0       # debe leer al menos 10% mejor que el lote anterior
            t = self.correr(Prueba(ctx, ngl, moe, ub, self.hilos_base, True, minLargo=min_l))
            if not t.ok and ub > 512:      # un lote mas grande ocupa mas VRAM: se le hace espacio
                if moe:
                    c.say("   (no cabe; pruebo con 2 capas de expertos mas en RAM)", "amarillo")
                    t = self.correr(Prueba(ctx, ngl, moe + 2, ub, self.hilos_base, True, minLargo=min_l))
                elif 2 < ngl < 99:
                    c.say("   (no cabe; pruebo con 2 capas menos en la tarjeta)", "amarillo")
                    t = self.correr(Prueba(ctx, ngl - 2, 0, ub, self.hilos_base, True, minLargo=min_l))
            if not t.ok:
                c.say("   (este lote no cabe; no pruebo mas grandes)", "amarillo")
                break
            cands.append(t)
        if not cands:
            c.say("   (la repeticion quedo justo al limite; mantengo la fase 1 con el lote de fabrica)", "amarillo")
            mejor.ub = 512
            cands = [mejor]
        base, gan = cands[0], cands[0]
        for cnd in cands:      # el que lee claramente mas rapido (+10%) sin perder mas de 8% al generar
            if cnd.ppLargo > gan.ppLargo * 1.10 and cnd.tg >= base.tg * 0.92:
                gan = cnd
        g["ubatch"] = gan.ub
        if gan.cpuMoe != moe:
            g["cpuMoe"] = gan.cpuMoe
        if gan.ngl != ngl:
            g["ngl"] = gan.ngl
        return gan

    def fase3_hilos(self, g: dict, mejor: Resultado) -> Resultado:
        if not (mejor.cpuMoe or mejor.ngl < 99):
            c.say("\nEl modelo entero corre en la tarjeta: los hilos de CPU no cambian la velocidad, no los pruebo.")
            return mejor
        c.say("\n== Fase 3: hilos de CPU ==", "cian")
        for h in HILOS:
            if h == mejor.hilos:
                continue
            t = self.correr(Prueba(mejor.ctx, mejor.ngl, mejor.cpuMoe, mejor.ub, h, True))
            if t.ok and t.tg > mejor.tg * 1.03 and t.ppLargo >= mejor.ppLargo * 0.95:
                mejor = t
        g["hilos"] = mejor.hilos
        return mejor

    def fase4_tercios(self, g: dict, mejor: Resultado) -> Resultado:
        g["otCpu"] = None
        moe = mejor.cpuMoe
        if not (self.es_moe and 0 < moe < 99):
            return mejor
        c.say("\n== Fase 4: reparto fino por tercios de capa (--override-tensor) ==", "cian")
        ctx, ngl, h = mejor.ctx, mejor.ngl, mejor.hilos
        t0 = 3 * moe
        cands = [mejor]
        for t in (t0 - 1, t0 - 2):           # mismo lote: 1 y 2 tercios mas a la tarjeta
            if t < 1:
                continue
            r = self.correr(Prueba(ctx, ngl, moe, mejor.ub, h, True, t))
            if not r.ok:
                break
            cands.append(r)
        desde = t0
        for ub in (1024, 2048):              # lotes mas grandes: lo minimo en RAM para que quepan
            if ub <= mejor.ub:
                continue
            for t in range(desde, t0 + 7):
                r = self.correr(Prueba(ctx, ngl, moe, ub, h, True, t, mejor.ppLargo * 1.10))
                if r.ok:
                    cands.append(r)
                    desde = t
                    break
            else:
                c.say(f"   (lote {ub} no cabe ni con 2 capas mas en RAM)", "amarillo")
                break

        def puntaje(x: Resultado) -> float:  # pesa generar y leer prompts largos
            return x.tg + x.ppLargo / 20
        ref, gan = mejor, mejor
        for cnd in cands:
            if cnd.tg >= ref.tg * 0.93 and puntaje(cnd) > puntaje(gan) and puntaje(cnd) > puntaje(ref) * 1.03:
                gan = cnd
        if gan is ref:
            c.say("Fase 4: el reparto por capas completas ya era el mejor. Se mantiene.")
            return mejor
        g["ubatch"] = gan.ub
        if gan.tercios:
            g["otCpu"] = patrones_ot(gan.tercios)
            g["cpuMoe"] = math.ceil(gan.tercios / 3)
        c.say(f"Fase 4 mejoro: genera {gan.tg} t/s (antes {ref.tg}), lee prompt largo {gan.ppLargo:.0f} t/s "
              f"(antes {ref.ppLargo:.0f})", "verde")
        return gan

    # ------------------------------------------------------------ todo
    def ejecutar(self) -> None:
        a, m = self.a, self.m
        self.preparar()
        g: dict = {}
        if not a.solo_fase4 and self.es_moe and m.get("cpuMoe") and int(m["cpuMoe"]) < 99:
            c.say(f"Este modelo ya tiene un reparto optimizado (expertos en RAM: {m['cpuMoe']}).", "cian")
            if c.preguntar("Hago solo la fase 4 (afinar por tercios y lotes, ~10-15 min) en vez de todo? (s/n)", "n") == "s":
                a.solo_fase4 = True
        if a.solo_fase4:
            if not (self.es_moe and m.get("cpuMoe")):
                c.fin("La fase 4 es para modelos MoE que ya tienen expertos en RAM (pasa primero el optimizador completo).")
            c.say("== Referencia: la configuracion guardada ==", "cian")
            mejor = self.correr(Prueba(a.ctx, 99, int(m["cpuMoe"]), int(m.get("ubatch") or 512), self.hilos_base, True))
            if not mejor.ok:
                c.fin(f"La configuracion guardada no cabe con contexto {a.ctx} y cache {a.kv}. Pasa el optimizador completo.")
            self.min_tg, self.min_pp = mejor.tg * 0.8, mejor.pp * 0.7
            g.update(cpuMoe=int(m["cpuMoe"]), ctx=a.ctx, ubatch=mejor.ub, hilos=mejor.hilos)
        else:
            c.say("== Fase 1: repartir el modelo entre tarjeta y RAM ==", "cian")
            mejor = self.fase1_moe(g) if self.es_moe else self.fase1_normal(g)
            ngl = int(g["ngl"]) if g.get("ngl") is not None else 99
            moe = int(g.get("cpuMoe") or 0)
            self.min_tg = max(self.min_tg, mejor.tg * 0.8)      # en las fases 2 y 3, caer mucho de velocidad = desborde
            mejor = self.fase2_lotes(g, mejor, ngl, moe, int(g["ctx"]))
            mejor = self.fase3_hilos(g, mejor)
        mejor = self.fase4_tercios(g, mejor)
        self.resumen(g, mejor)
        if c.preguntar("Guardo estos ajustes en el modelo? (s/n)", "s").lower() == "s":
            self.guardar(g, mejor)
        c.say("\n== Fase 5: laboratorio (ngram, carga sin mmap, checkpoints; unos 10-20 min) ==", "cian")
        if c.preguntar("Pruebo tambien estas optimizaciones y aplico solo las que ganen? (s/n)", "s").lower() == "s":
            subprocess.run([sys.executable, str(c.KLEM / "motor" / "laboratorio.py"), "--modelo", a.modelo,
                            "--ctx", str(a.ctx), "--aplicar", "--auto"])
        if not c.Auto.activo:
            c.preguntar("Enter para cerrar", "")

    def resumen(self, g: dict, mejor: Resultado) -> None:
        c.say("\n=== Resultado ===", "cian")
        c.say(f"Mejor: genera {mejor.tg} t/s, lee prompt largo {mejor.ppLargo:.0f} t/s, VRAM {mejor.vram} MiB de {self.total}",
              "verde")
        if g.get("otCpu"):
            c.say(f"Expertos en RAM (override-tensor): {mejor.tercios // 3} capas + {mejor.tercios % 3}/3", "verde")
        elif g.get("cpuMoe") is not None:
            c.say(f"Expertos en RAM (cpuMoe): {g['cpuMoe']}", "verde")
        if g.get("ngl") is not None:
            c.say(f"Capas en la tarjeta (ngl): {g['ngl']}", "verde")
        c.say(f"Lote (-ub): {g.get('ubatch', 512)}   Hilos: {g.get('hilos', mejor.hilos)}   "
              f"Contexto con cache {self.a.kv}: {g['ctx']}", "verde")
        c.LAB.mkdir(exist_ok=True)
        f = c.LAB / f"optimizacion-{self.a.modelo}.csv"
        with open(f, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(asdict(self.resultados[0])), lineterminator="\n") if self.resultados else None
            if w:
                w.writeheader()
                w.writerows(asdict(r) for r in self.resultados)
        c.say(f"Todas las pruebas quedaron en {f}\n")

    def guardar(self, g: dict, mejor: Resultado) -> None:
        datos = c.leer_modelos()
        campo_ctx = "ctxMaxQ4" if self.a.kv == "q4_0" else "ctxMax"
        for original in datos.get("modelos", []):
            if original.get("id") != self.a.modelo:
                continue
            m = c.plataforma.con_afinado(json.loads(json.dumps(original)))
            if g.get("cpuMoe") is not None:
                m["cpuMoe"] = int(g["cpuMoe"])
            if g.get("otCpu"):
                m["otCpu"] = list(g["otCpu"])
            else:
                m.pop("otCpu", None)
            if "hilos" in g:
                m["hilos"] = int(g["hilos"])
            if "ngl" in g:
                if g["ngl"] is not None:
                    m["ngl"] = int(g["ngl"])
                else:
                    m.pop("ngl", None)
            if int(g.get("ubatch", 512)) != 512:
                m["ubatch"] = int(g["ubatch"])
            else:
                m.pop("ubatch", None)
            # el contexto maximo solo se reemplaza si se busco, o si el probado es mayor que el guardado
            if g.get("ctxBuscado") or int(g["ctx"]) > int(m.get(campo_ctx) or 0):
                m[campo_ctx] = int(g["ctx"])
            m["optimizado"] = (f"{time.strftime('%Y-%m-%d')}: genera {mejor.tg} t/s, lee {mejor.ppLargo:.0f} t/s, "
                               f"ctx {g['ctx']} cache {self.a.kv}")
            c.plataforma.separar_afinado(original, m)      # en Windows va aparte: no pisa lo medido en Linux
        c.guardar_modelos(datos)
        c.say("Guardado. Recarga el modelo desde la app (Sistema) para usarlo.", "verde")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--modelo", required=True)
    p.add_argument("--ctx", type=int, default=32768)
    p.add_argument("--kv", default="q8_0")
    p.add_argument("--solo-fase4", action="store_true")
    p.add_argument("--auto", action="store_true", help="responde solo a las preguntas")
    a = p.parse_args()
    c.Auto.activo = a.auto
    m = c.modelo(a.modelo)
    if m and strata.externo(m) and m.get("servidor"):      # Strata tiene otras perillas
        import basalt_klem
        import strata_klem
        raise SystemExit((basalt_klem if strata.es_basalt(m) else strata_klem).Afinador(m, a.ctx).correr())
    Optimizador(a).ejecutar()


if __name__ == "__main__":
    main()
