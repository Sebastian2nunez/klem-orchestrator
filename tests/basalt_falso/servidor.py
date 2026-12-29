"""Un Basalt de mentira (solo biblioteca estandar) para probar Klem sin una RTX 50: la misma linea de comandos, el mismo .json y las mismas
rutas que documenta. Es estricto como el de verdad: una opcion que no conoce no lo deja arrancar. Escribe mas rapido mientras menos
VRAM reserva (hasta 512) y con el borrador "mtp"; con otro contexto que el del dueno, no carga."""
import argparse
import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

p = argparse.ArgumentParser()
p.add_argument("--config", required=True)
p.add_argument("--port", type=int)
p.add_argument("--api-key", default="")
a = p.parse_args([x for x in sys.argv[1:] if x != "serve"])
cfg = json.loads(re.sub(r"(?m)^\s*//.*$", "", open(a.config, encoding="utf-8").read()))
m = {**cfg.get("engine", {}), **cfg["models"][0]}
raro = set(m) - {"model", "alias", "gpu", "kv", "max-context", "vision", "vram-reserve-mib", "spec", "drafter", "reasoning-budget-tokens",
                    "adapt-swaps", "adapt-every"} \
    | set(cfg["server"]) - {"port", "host", "open", "temperature"} | set(cfg) - {"version", "models", "engine", "server"}
if raro or m["max-context"] != 262144:
    sys.exit(f"no arranca: {raro or m['max-context']}")
open(m["model"], "rb").close()
TPS = 100 - max(512, m.get("vram-reserve-mib", 1024)) / 40 + (0 if m.get("spec") == 0 else 15 if m.get("drafter") == "mtp" else -10)
NACIO = time.time()


class H(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def dar(self, d, codigo=200):
        b = json.dumps(d).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/health":
            return self.dar({"status": "ok", "loaded": time.time() - NACIO > 1})
        self.dar({"data": [{"id": m["alias"]}]} if self.path == "/v1/models" else {}, 200 if self.path == "/v1/models" else 404)

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"] or 0)) or b"{}")
        if a.api_key and self.headers.get("Authorization") != f"Bearer {a.api_key}":
            return self.dar({"error": {"message": "clave"}}, 401)
        if self.path != "/v1/chat/completions" or d.get("model") != m["alias"]:
            return self.dar({"error": {"message": f"no tengo {self.path} {d.get('model')}"}}, 404)
        imagen = "image_url" in json.dumps(d["messages"])
        texto = f"esfuerzo={d.get('reasoning_effort')}" + (" imagen" if imagen else "")
        if d.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for parte in ({"content": texto}, {}):
                fin = None if parte else "stop"
                self.wfile.write(("data: " + json.dumps({"choices": [{"index": 0, "delta": parte, "finish_reason": fin}]}) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
            return
        self.dar({"choices": [{"index": 0, "message": {"role": "assistant", "content": texto}, "finish_reason": "stop"}],
                  "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                  "timings": {"prompt_ms": 200, "decode_ms": 20000 / TPS}})


ThreadingHTTPServer(("127.0.0.1", a.port or cfg["server"]["port"]), H).serve_forever()
