"""Klem con un Basalt de mentira, de punta a punta (lo corre GitHub en Linux y Windows): lo encuentra abierto, adopta sus dos modelos,
lo pone de principal, contesta por el, lo afina midiendo y deja todo como estaba. No es de pytest: usa el orquestador de verdad."""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx

RAIZ = Path(__file__).resolve().parent.parent
KLEM = [sys.executable, "-X", "utf8", str(RAIZ / "terminal" / "klem.py")]


def klem(*args, limite=200) -> None:
    print(f"$ klem {' '.join(args)}", flush=True)
    assert subprocess.run([*KLEM, *args], timeout=limite).returncode == 0, args


def armar(carpeta: Path) -> Path:
    """La carpeta como la de Basalt: bin/basalt(.exe), basalt_config.json y los modelos en models/."""
    (carpeta / "bin").mkdir(parents=True)
    (carpeta / "models").mkdir()
    for n in ("uno", "dos"):
        (carpeta / "models" / f"{n}.basalt").write_bytes(b"x")
    guion = RAIZ / "tests" / "basalt_falso" / "servidor.py"
    if sys.platform != "win32":
        exe = carpeta / "bin" / "basalt"
        exe.write_text(f"#!{sys.executable}\nimport runpy\nrunpy.run_path({str(guion)!r}, run_name='__main__')\n", encoding="utf-8")
        exe.chmod(0o755)
        return exe
    # un python.exe con otro nombre: "basalt.exe serve" corre el archivo "serve" de la carpeta donde se abre
    base = Path(sys.base_prefix)
    exe = carpeta / "bin" / "basalt.exe"
    shutil.copy(base / "python.exe", exe)
    for d in base.glob("*.dll"):
        shutil.copy(d, exe.parent)
    dll = f"python{sys.version_info[0]}{sys.version_info[1]}"
    (exe.parent / f"{dll}._pth").write_text(f"{base / 'Lib'}\n{base / 'DLLs'}\n", encoding="utf-8")
    shutil.copy(guion, carpeta / "serve")
    return exe


carpeta = Path(sys.argv[1]).resolve() / "basalt-v0.8.0-windows-x64"
exe = armar(carpeta)
cfg = carpeta / "basalt_config.json"
cfg.write_text("""{
  // mis modelos: http://ejemplo
  "version": 2,
  "models": [
    {"model": "models/uno.basalt", "alias": "qwen4", "kv": "nvfp4", "max-context": 262144, "vision": "cpu"},
    {"model": "models/dos.basalt", "alias": "otro", "kv": "nvfp4", "max-context": 262144, "vision": "cpu"}
  ],
  "engine": {"vram-reserve-mib": 1024},
  "server": {"port": 8078, "open": true}
}""", encoding="utf-8")
original = cfg.read_text(encoding="utf-8")
for f, clave in (("modelos.json", "modelos"), ("orquestador/orquestador.json", "roles")):
    if not (RAIZ / f).exists() or clave not in json.loads((RAIZ / f).read_text(encoding="utf-8")):
        shutil.copy(RAIZ / f.replace(".json", ".ejemplo.json"), RAIZ / f)
roles = lambda: json.loads((RAIZ / "orquestador" / "orquestador.json").read_text(encoding="utf-8"))["roles"]
antes = roles()
abierto = subprocess.Popen([str(exe), "serve", "--config", "basalt_config.json"], cwd=carpeta)      # ruta relativa, como el acceso directo
time.sleep(3)
assert abierto.poll() is None, "el Basalt de mentira no abrio"
try:
    klem("basalt", "adoptar")
finally:
    abierto.kill()
    abierto.wait()
mid = "basalt-qwen4"
de_klem = lambda: {m["id"]: m for m in json.loads((RAIZ / "modelos.json").read_text(encoding="utf-8"))["modelos"]}
assert mid in de_klem() and "basalt-otro" in de_klem(), list(de_klem())
klem("basalt", "principal")
assert roles()["chat"] == mid
if "--sin-servidor" not in sys.argv:
    klem("iniciar")
    try:
        with httpx.Client(base_url="http://127.0.0.1:8080", timeout=120) as cli:
            def preguntar(texto, **extra):
                r = cli.post("/v1/chat/completions", json={"model": "chat", "messages": [{"role": "user", "content": texto}], **extra})
                assert r.status_code == 200, r.text
                return r.json()["choices"][0]["message"]["content"]
            foto = [{"type": "text", "text": "hola"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,iVBORw0KGgo="}}]
            salidas = [preguntar("hola"), preguntar("Demuestra que la raiz de 2 es irracional y programa un algoritmo que la aproxime."),
                       preguntar(foto, reasoning_effort="medium")]
            print(salidas, flush=True)
            assert salidas == ["esfuerzo=low", "esfuerzo=high", "esfuerzo=medium imagen"]
            assert cli.get("/api/ram").status_code == 200
            assert cli.post("/unload?wait=60").status_code == 200        # otros programas le piden asi la tarjeta a Basalt
            assert not cli.get("/api/estado").json()["modelo"]
            assert preguntar("hola") == "esfuerzo=low"                    # y vuelve solo
        klem("medir", "--etiqueta", "prueba")
    finally:
        klem("detener")
klem("basalt", "afinar", "--auto", limite=400)
guardado = {**de_klem()[mid], **(de_klem()[mid].get("windows") or {})}
assert guardado["strataArgs"] == {"vram-reserve-mib": 512, "drafter": "mtp"}, guardado
assert guardado["ctxMax"] == 262144, guardado
assert cfg.read_text(encoding="utf-8") == original, "cambio el archivo del dueno"
klem("basalt", "laboratorio", "revisar", "--config", str(cfg))
klem("basalt", "laboratorio", "probar", "--solo", "vram,bus", "--config", str(cfg), limite=500)
ganador = json.loads((RAIZ / "laboratorio" / "basalt" / "basalt_config.ganador.json").read_text(encoding="utf-8"))
assert ganador["models"][0]["vram-reserve-mib"] == 512 and ganador["models"][1]["vram-reserve-mib"] == 1024, ganador
assert cfg.read_text(encoding="utf-8") == original, "el laboratorio cambio el archivo del dueno"
klem("basalt", "volver")
assert roles() == antes
print("Basalt de punta a punta: bien")
