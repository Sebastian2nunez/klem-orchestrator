"""Klem con un Strata de mentira, de punta a punta (lo corre GitHub en Linux y Windows): lo encuentra abierto, lo adopta, lo pone de
principal, contesta por el, lo afina midiendo y deja todo como estaba. No es de pytest: usa el orquestador de verdad."""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx

RAIZ = Path(__file__).resolve().parent.parent
FALSO = RAIZ / "tests" / "strata_falso"
KLEM = [sys.executable, "-X", "utf8", str(RAIZ / "terminal" / "klem.py")]


def klem(*args, limite=200) -> None:
    print(f"$ klem {' '.join(args)}", flush=True)             # sin capturar: lo que "iniciar" deja abierto mantendria viva la salida
    assert subprocess.run([*KLEM, *args], timeout=limite).returncode == 0, args


carpeta = Path(sys.argv[1])
carpeta.mkdir(parents=True)
cfg = carpeta / "strata-qwen4.json"
cfg.write_text(json.dumps({"exe": "strata", "args": ["--model", "Qwen4-35B-A3B-IQ3_XXS.gguf", "--max-context", "32768", "--kv", "int8",
                                                       "--vram-reserve-mib", "1536", "--mtp", "mtp.gguf", "--spec", "2"]}), encoding="utf-8")
for f, clave in (("modelos.json", "modelos"), ("orquestador/orquestador.json", "roles")):
    if not (RAIZ / f).exists() or clave not in json.loads((RAIZ / f).read_text(encoding="utf-8")):
        shutil.copy(RAIZ / f.replace(".json", ".ejemplo.json"), RAIZ / f)
abierto = subprocess.Popen([sys.executable, str(FALSO / "serve" / "server.py"), "--engine", "strata", "--config", str(cfg), "--port", "8077"])
time.sleep(2)
roles = lambda: json.loads((RAIZ / "orquestador" / "orquestador.json").read_text(encoding="utf-8"))["roles"]
antes = roles()
try:
    klem("strata", "adoptar")
finally:
    abierto.kill()
    abierto.wait()
mid = "strata-qwen4-35b-a3b-iq3-xxs"
modelos = json.loads((RAIZ / "modelos.json").read_text(encoding="utf-8"))["modelos"]
assert any(m["id"] == mid and m["servidor"].endswith("server.py") for m in modelos), [m["id"] for m in modelos]
klem("strata", "principal")
assert roles()["chat"] == mid
if "--sin-servidor" not in sys.argv:
    klem("iniciar")
    try:
        with httpx.Client(base_url="http://127.0.0.1:8080", timeout=120) as cli:
            def preguntar(texto, **extra):
                r = cli.post("/v1/chat/completions", json={"model": "chat", "messages": [{"role": "user", "content": texto}], **extra})
                assert r.status_code == 200, r.text
                return r.json()["choices"][0]["message"]["content"]
            salidas = [preguntar("hola"), preguntar("Demuestra que la raiz de 2 es irracional y programa un algoritmo que la aproxime."),
                       preguntar("hola", reasoning_effort="medium")]
            ram = cli.get("/api/ram")                      # con un Strata en la lista tiene que seguir andando
            assert ram.status_code == 200 and any(x["id"] == mid and x["tamanoGB"] >= 0 for x in ram.json()["modelos"]), ram.text
        print(salidas)
        klem("medir", "--etiqueta", "prueba")
        assert salidas == ["esfuerzo=low", "esfuerzo=high", "esfuerzo=medium"]
    finally:
        klem("detener")
klem("strata", "afinar", "--auto")
guardado = next(m for m in json.loads((RAIZ / "modelos.json").read_text(encoding="utf-8"))["modelos"] if m["id"] == mid)
guardado = {**guardado, **(guardado.get("windows") or {})}
assert guardado["strataArgs"] == {"--vram-reserve-mib": 512}, guardado
assert guardado["ctxMax"] == 65536, guardado
klem("strata", "volver")
assert roles() == antes
print("Strata de punta a punta: bien")
