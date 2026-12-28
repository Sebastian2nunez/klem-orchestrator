"""De punta a punta, con un Basalt y un gpu.py de mentira: Klem y los trabajos de afuera se reparten la tarjeta con una sola fila.
Solo para una copia limpia (GitHub Actions): usa y cambia modelos.json y orquestador.json. Corre despues de basalt_punta_a_punta.py.

  python tests/trabajos_punta_a_punta.py CARPETA_VACIA"""
import json
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

RAIZ = Path(__file__).resolve().parent.parent
KLEM = [sys.executable, str(RAIZ / "terminal" / "klem.py")]


def klem(*a, limite=180):
    r = subprocess.run([*KLEM, *a], timeout=limite)
    assert r.returncode == 0, a


carpeta = Path(sys.argv[1]).resolve()
carpeta.mkdir(parents=True)
shutil.copy(RAIZ / "tests" / "gpu_falso" / "gpu.py", carpeta / "gpu.py")
(carpeta / "corto.py").write_text("import time; time.sleep(4)\n", encoding="utf-8")
(carpeta / "con_comfy.py").write_text("import time; time.sleep(4)\n", encoding="utf-8")
D = carpeta / "trabajo" / "_gpu"
D.mkdir(parents=True)


def encolar(*ids, script="corto.py"):
    cola = json.loads((D / "cola.json").read_text(encoding="utf-8")) if (D / "cola.json").exists() else []
    (D / "cola.json").write_text(json.dumps([*cola, *[{"id": i, "cmd": ["PY", script]} for i in ids]]), encoding="utf-8")


pasos = lambda: (carpeta / "pasos.txt").read_text(encoding="utf-8").splitlines() if (carpeta / "pasos.txt").exists() else []


def esperar(que, limite=90):
    fin = time.time() + limite
    while not que():
        assert time.time() < fin, (pasos(), trabajos(), estado())
        time.sleep(0.3)


cli = httpx.Client(base_url="http://127.0.0.1:8080", timeout=120)
estado = lambda: {k: v for k, v in cli.get("/api/estado").json().items() if k in ("modelo", "estado", "trabajo", "eventos")}
REG = RAIZ / "orquestador" / "registros" / "pedidos.jsonl"
pedidos = lambda: [json.loads(x) for x in REG.read_text(encoding="utf-8").splitlines()] if REG.exists() else []
trabajos = lambda: [x for x in pedidos() if x.get("trabajo")]


def preguntar():
    r = cli.post("/v1/chat/completions", json={"model": "chat", "stream": True, "messages": [{"role": "user", "content": "hola"}]})
    assert r.status_code == 200, r.text


cfg_ruta = RAIZ / "orquestador" / "orquestador.json"
cfg = json.loads(cfg_ruta.read_text(encoding="utf-8"))
antes = json.dumps(cfg, ensure_ascii=False, indent=2)
cfg["trabajosGpu"] = {"ramModeloGB": 0.1, "colchon": 8}
cfg["roles"]["chat"] = "basalt-qwen4"
cfg_ruta.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
original = (carpeta / "gpu.py").read_bytes()
klem("trabajos", "adaptar", str(carpeta / "gpu.py"))
assert (carpeta / "gpu.py").read_bytes() != original
worker = None
try:
    abrir = lambda: subprocess.Popen([sys.executable, str(carpeta / "gpu.py"), "worker"], cwd=carpeta)
    # 1. con Klem cerrado hace lo suyo
    worker = abrir()
    encolar("solo")
    esperar(lambda: "termino solo" in pasos())
    assert pasos() == ["vaciar comfy", "descargar propio", "lanzo solo", "vaciar comfy", "termino solo"], pasos()
    (carpeta / "pasos.txt").unlink()
    klem("iniciar")
    preguntar()
    assert estado()["modelo"]["id"] == "basalt-qwen4"
    # 2. dos seguidos: Klem saca el modelo una vez, no se vacia ComfyUI entre medio, y al final el modelo vuelve solo
    encolar("uno", "dos", script="con_comfy.py")
    esperar(lambda: "lanzo uno" in pasos())
    e = estado()
    assert not e["modelo"] and e["trabajo"]["corre"] and e["trabajo"]["nombre"] == "uno", e
    esperar(lambda: "termino dos" in pasos())
    assert "descargar propio" not in pasos() and "vaciar comfy" not in pasos(), pasos()
    esperar(lambda: estado()["estado"] == "listo")
    assert [(t["trabajo"], t["clase"], t["sigueDeOtro"], t["codigo"]) for t in trabajos()] == [
        ("con_comfy.py", "imagen", False, 0), ("con_comfy.py", "imagen", True, 0)], trabajos()
    # 3. el chat pregunta a la mitad: el trabajo no se corta, y el que sigue (largo, no se sabe cuanto) lo deja pasar
    encolar("tres", "cuatro")
    esperar(lambda: "lanzo tres" in pasos())
    hora = {}
    h = threading.Thread(target=lambda: (preguntar(), hora.update(chat=time.time(), pasos=pasos())))
    h.start()
    h.join(60)
    assert "termino tres" in hora["pasos"] and "lanzo cuatro" not in hora["pasos"], hora
    esperar(lambda: "termino cuatro" in pasos())
    assert any(f.get("trasTrabajo") == "afinado" for f in pedidos()), pedidos()[-3:]
    # 4. se cae el programa entero a la mitad: Klem recupera la tarjeta y el chat contesta
    encolar("cinco")
    esperar(lambda: "lanzo cinco" in pasos())
    worker.kill()
    preguntar()
    assert len(trabajos()) == 5 and trabajos()[-1]["codigo"] is None, trabajos()
    # 5. modo simple: uno por uno
    klem("trabajos", "modo", "simple")
    worker = abrir()
    encolar("seis", "siete")
    esperar(lambda: "termino siete" in pasos() and len(trabajos()) == 7)        # Klem lo anota un segundo despues
    assert [t["sigueDeOtro"] for t in trabajos()[-2:]] == [False, False], trabajos()
    klem("trabajos")
    # 6. la pagina de esperas y sus salidas
    r = cli.get("/api/esperas").json()
    assert r["trabajos"] == 7 and r["pedidos"] >= 3 and r["ahorro"]["recargas"] >= 1 and r["cambios"], r
    assert "/api/esperas.csv" in cli.get("/esperas").text
    texto = cli.get("/api/esperas.csv").text
    assert texto.startswith("inicio,semana,clase") and "cinco" not in texto and "hola" not in texto
    klem("esperas")
    klem("esperas", "exportar", str(carpeta / "esperas.sqlite"))
    con = sqlite3.connect(carpeta / "esperas.sqlite")
    assert con.execute("SELECT count(*) FROM esperas WHERE clase = 'imagen'").fetchone() == (2,)
    con.close()
finally:
    (D / "basta").touch()
    if worker:
        time.sleep(1)
        worker.kill()
    klem("detener")
    cfg_ruta.write_text(antes, encoding="utf-8")
klem("trabajos", "deshacer", str(carpeta / "gpu.py"))
assert (carpeta / "gpu.py").read_bytes() == original
print("Trabajos de la tarjeta de punta a punta: bien")
