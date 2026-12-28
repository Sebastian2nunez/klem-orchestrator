"""Un programa con cola propia para la tarjeta, de mentira y chico, con la forma que motor/klem_gpu.py sabe unir a Klem: las mismas
funciones y el mismo orden en su worker. Aqui los trabajos son scripts de Python y "descargar" y "vaciar" solo lo anotan."""
import json
import os
import subprocess
import sys
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(AQUI, "trabajo", "_gpu")
USA_COMFY = ("con_comfy",)
RAM_MIN_GB, RAM_AVISO_GB = 0.1, 0.2


def anotar(texto):
    with open(os.path.join(AQUI, "pasos.txt"), "a", encoding="utf-8") as f:
        f.write(texto + "\n")


def descargar_strata():
    anotar("descargar propio")


def abrir_comfy():
    anotar("abrir comfy")


def vaciar_comfy():
    anotar("vaciar comfy")


def vivo(pid):
    if not pid:
        return False
    if os.name == "nt":
        r = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], capture_output=True, text=True)
        return str(pid) in r.stdout
    try:
        return open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def leer(nombre, defecto):
    try:
        return json.load(open(os.path.join(DIR, nombre), encoding="utf-8"))
    except (OSError, ValueError):
        return defecto


def escribir(nombre, d):
    os.makedirs(DIR, exist_ok=True)
    json.dump(d, open(os.path.join(DIR, nombre), "w", encoding="utf-8"))


def estado_actual():
    return leer("actual.json", None)


def guardar(e):
    escribir("actual.json", e)


def ram_libre_gb():
    return 8.0


def cola_cargar():
    return leer("cola.json", [])


def cola_quitar(id_):
    escribir("cola.json", [e for e in cola_cargar() if e["id"] != id_])


def lanzar_trabajo(entry):
    p = subprocess.Popen([sys.executable] + entry["cmd"][1:], cwd=AQUI)
    e = {"id": entry["id"], "pid": p.pid, "cmd": [sys.executable] + entry["cmd"][1:], "corriendo": True, "proceso": 0}
    lanzados[p.pid] = p
    guardar(e)
    anotar("lanzo " + entry["id"])
    return e


lanzados = {}


def cmd_worker():
    os.makedirs(DIR, exist_ok=True)
    open(os.path.join(DIR, "worker.pid"), "w").write(str(os.getpid()))
    while not os.path.exists(os.path.join(DIR, "basta")):
        cola = cola_cargar()
        if not cola:
            time.sleep(0.5)
            continue
        entry = cola[0]
        if ram_libre_gb() < RAM_MIN_GB:
            time.sleep(1)
            continue
        try:
            if entry.get("comfy") or any(k in " ".join(entry["cmd"]) for k in USA_COMFY):
                abrir_comfy()
            else:
                vaciar_comfy()
            descargar_strata()
            e = lanzar_trabajo(entry)
            cola_quitar(entry["id"])
        except Exception as ex:
            print("WORKER_FALLO", ex, flush=True)
            time.sleep(1)
            continue
        while vivo(e["pid"]):
            time.sleep(0.5)
        e["codigo"], e["corriendo"] = lanzados[e["pid"]].wait(), False
        guardar(e)
        vaciar_comfy()
        anotar("termino " + e["id"])


if __name__ == "__main__":
    if sys.argv[1] == "worker":
        cmd_worker()
