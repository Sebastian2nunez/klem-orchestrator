"""Mide la grafica con y sin overclock: velocidad real (llama-bench) y relojes, potencia y temperatura mientras trabaja.

Corre una vez SIN el OC (--etiqueta stock) y otra CON el OC (--etiqueta oc): al final compara con la medicion anterior.
Cierra juegos y modelos antes (usa la tarjeta entera). No toca ningun ajuste de la grafica.
Uso:  python motor/medir-oc.py --etiqueta oc [--modelo bonsai2-27b] [--repeticiones 3] [--forzar]
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import subprocess
import time
from pathlib import Path

import comun as c

DIR = c.KLEM / "pruebas" / "oc"
CAMPOS = ("clocks.gr,clocks.mem,power.draw,temperature.gpu,utilization.gpu,clocks_throttle_reasons.sw_power_cap,"
          "clocks_throttle_reasons.hw_slowdown,clocks_throttle_reasons.sw_thermal_slowdown")


def smi(consulta: str) -> list[str]:
    out = subprocess.run(["nvidia-smi", f"--query-gpu={consulta}", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, timeout=15).stdout
    return [x.strip() for x in out.splitlines()[0].split(",")]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--etiqueta", default="")
    p.add_argument("--modelo", default="bonsai2-27b")
    p.add_argument("--repeticiones", type=int, default=3)
    p.add_argument("--forzar", action="store_true")
    a = p.parse_args()
    etiqueta = re.sub(r"[^A-Za-z0-9_-]", "", a.etiqueta or input("Etiqueta (stock = sin OC, oc = con OC): ")) or "sin-nombre"
    DIR.mkdir(parents=True, exist_ok=True)
    info = smi("name,driver_version,pcie.link.gen.current,pcie.link.width.current,clocks.max.gr,clocks.max.mem,"
               "power.limit,memory.total,memory.used,temperature.gpu,utilization.gpu")
    c.say(f"\nTarjeta: {info[0]}  (driver {info[1]})", "cian")
    c.say(f"PCIe {info[2]} x{info[3]} | tope nucleo {info[4]} MHz | tope memoria {info[5]} MHz | limite {info[6]} W")
    c.say(f"VRAM en uso ahora: {info[8]} / {info[7]} MiB | uso {info[10]}% | {info[9]} C")
    if int(float(info[8])) > 1500 and not a.forzar:
        raise SystemExit("La tarjeta esta ocupada (juego o modelo cargado). Cierralo y repite, o usa --forzar.")
    m = c.modelo(a.modelo)
    if not m or not m.get("archivo") or not Path(m["archivo"]).exists():
        raise SystemExit(f"No encuentro el modelo '{a.modelo}' (o su archivo) en modelos.json.")
    nombre = "llama-bench.exe" if c.WINDOWS else "llama-bench"
    bench = Path(c.binario(m)).with_name(nombre)
    if not bench.exists():
        bench = Path(c.LLAMA_EXE).with_name(nombre)
    if not bench.exists():
        raise SystemExit(f"No encuentro llama-bench junto a {c.binario(m)} (compilalo con "
                         + ("windows\\compilar-llama.cmd)." if c.WINDOWS else "linux/compilar-llama.sh)."))
    c.say(f"Binario: {bench}\nModelo : {m['id']}\n")
    muestras = DIR / f"muestras-{etiqueta}.csv"
    with open(muestras, "w") as fm:
        muestreo = subprocess.Popen(["nvidia-smi", f"--query-gpu={CAMPOS}", "--format=csv,noheader,nounits", "-l", "1"],
                                    stdout=fm, stderr=subprocess.DEVNULL)
        time.sleep(3)                      # unos segundos en reposo como referencia
        inicio = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 60))
        c.say("Midiendo (1-3 minutos)... no uses la tarjeta mientras tanto.", "amarillo")
        r = subprocess.run([str(bench), "-m", m["archivo"], "-ngl", "99", "-p", "512", "-n", "128", "-r",
                            str(a.repeticiones), "-o", "csv"], capture_output=True, text=True)
        time.sleep(2)
        muestreo.terminate()
    if r.returncode or not r.stdout.strip():
        raise SystemExit(f"llama-bench fallo (codigo {r.returncode}). Si fue por memoria, usa --modelo con uno mas chico.")
    pp = tg = pp_sd = tg_sd = None
    for f in csv.DictReader(io.StringIO(r.stdout)):
        if int(f["n_prompt"]) > 0 and int(f["n_gen"]) == 0:
            pp, pp_sd = float(f["avg_ts"]), float(f["stddev_ts"])
        if int(f["n_gen"]) > 0 and int(f["n_prompt"]) == 0:
            tg, tg_sd = float(f["avg_ts"]), float(f["stddev_ts"])
    filas = [[x.strip() for x in l.split(",")] for l in muestras.read_text().splitlines() if l.count(",") >= 7]
    carga = [f for f in filas if f[4].isdigit() and int(f[4]) >= 80] or filas   # solo los segundos con la tarjeta trabajando

    def prom(i):
        v = [float(f[i]) for f in carga if re.match(r"^[\d.]+$", f[i])]
        return round(sum(v) / len(v), 1) if v else 0

    def maxi(i):
        v = [float(f[i]) for f in carga if re.match(r"^[\d.]+$", f[i])]
        return max(v) if v else 0

    def pct(i):
        return round(100 * sum(1 for f in carga if f[i].startswith("Active")) / len(carga)) if carga else 0
    # errores del driver durante la prueba (OC inestable): Xid en el log del kernel (solo Linux; en Windows queda en 0)
    try:
        k = subprocess.run(["journalctl", "-k", "--since", inicio, "--no-pager"], capture_output=True, text=True, timeout=20).stdout
        errores = len(re.findall(r"NVRM: Xid", k))
    except Exception:
        errores = 0
    res = {"etiqueta": etiqueta, "fecha": time.strftime("%Y-%m-%d %H:%M"), "gpu": info[0], "driver": info[1],
           "modelo": m["id"], "pp512_ts": pp, "tg128_ts": tg, "reloj_nucleo_prom": prom(0), "reloj_nucleo_max": maxi(0),
           "reloj_mem_prom": prom(1), "reloj_mem_max": maxi(1), "watts_prom": prom(2), "watts_max": maxi(2),
           "temp_prom": prom(3), "temp_max": maxi(3), "freno_potencia_pct": pct(5), "freno_hw_pct": pct(6),
           "freno_temp_pct": pct(7), "segundos_carga": len(carga), "errores_driver": errores}
    (DIR / f"oc-{etiqueta}.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    hist = DIR / "historial.csv"
    nuevo = not hist.exists()
    with open(hist, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(res), lineterminator="\n")
        if nuevo:
            w.writeheader()
        w.writerow(res)
    c.say(f"\n=== Resultado '{etiqueta}' ===", "verde")
    c.say(f"Lectura del prompt (pp512): {pp} t/s  (+-{pp_sd})")
    c.say(f"Escritura (tg128)         : {tg} t/s  (+-{tg_sd})")
    c.say(f"Nucleo: {res['reloj_nucleo_prom']} MHz prom (max {res['reloj_nucleo_max']}) | "
          f"Memoria: {res['reloj_mem_prom']} MHz prom (max {res['reloj_mem_max']})")
    c.say(f"Potencia: {res['watts_prom']} W prom (max {res['watts_max']}) | Temperatura: {res['temp_prom']} C prom (max {res['temp_max']})")
    c.say(f"Frenos activos: potencia {res['freno_potencia_pct']}% | termico {res['freno_temp_pct']}% | hardware {res['freno_hw_pct']}%")
    if errores:
        c.say(f"OJO: el driver registro {errores} error(es) Xid durante la prueba. El OC no es estable.", "rojo")
    otras = sorted((f for f in DIR.glob("oc-*.json") if f.name != f"oc-{etiqueta}.json"), key=lambda f: -f.stat().st_mtime)
    if otras:
        o = json.loads(otras[0].read_text())

        def dif(x, y):
            return f"{100 * (x - y) / y:+.1f}%" if x and y else "n/d"
        c.say(f"\n=== Contra '{o['etiqueta']}' ({o['fecha']}) ===", "cian")
        c.say(f"Lectura del prompt: {o['pp512_ts']} -> {pp} t/s  ({dif(pp, o['pp512_ts'])})")
        c.say(f"Escritura         : {o['tg128_ts']} -> {tg} t/s  ({dif(tg, o['tg128_ts'])})")
        c.say(f"Nucleo prom       : {o['reloj_nucleo_prom']} -> {res['reloj_nucleo_prom']} MHz")
        c.say(f"Memoria prom      : {o['reloj_mem_prom']} -> {res['reloj_mem_prom']} MHz")
        c.say(f"Potencia / temp   : {o['watts_prom']} W, {o['temp_prom']} C -> {res['watts_prom']} W, {res['temp_prom']} C")
    c.say(f"\nGuardado en {DIR} (oc-{etiqueta}.json, muestras-{etiqueta}.csv, historial.csv).")


if __name__ == "__main__":
    main()
