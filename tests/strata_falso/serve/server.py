"""Un Strata de mentira (solo biblioteca estandar) para probar Klem sin tarjeta: mismas opciones, mismas rutas. Es mas rapido
mientras menos VRAM reserva, hasta 512; el MTP suma; con --max-context sobre 65536 no carga."""
import argparse
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

p = argparse.ArgumentParser()
for x in ("--engine", "--config", "--port"):
    p.add_argument(x)
a = p.parse_args()
cfg = json.load(open(a.config, encoding="utf-8"))
args = cfg["args"]


def valor(k, d=0):
    return args[args.index(k) + 1] if k in args else d


if int(valor("--max-context")) > 65536:
    sys.exit("no cabe")
TPS = 100 - max(512, int(valor("--vram-reserve-mib", 1536))) / 40 + (15 if "--mtp" in args else 0)
CLAVE = os.environ.get("STRATA_API_KEY")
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
        self.dar({"data": [{"id": "qwen4-falso"}]})

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"] or 0)) or b"{}")
        if CLAVE and self.headers.get("Authorization") != f"Bearer {CLAVE}":
            return self.dar({"error": {"message": "clave"}}, 401)
        if self.path.startswith("/slots"):
            return self.dar({"ok": True})
        if d.get("model") != "qwen4-falso":
            return self.dar({"error": {"message": f"no tengo {d.get('model')}"}}, 404)
        texto = f"esfuerzo={d.get('reasoning_effort')}"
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
                  "usage": {"prompt_tokens": 10, "completion_tokens": 20},
                  "timings": {"prompt_per_second": 500, "predicted_per_second": TPS}})


ThreadingHTTPServer(("127.0.0.1", int(a.port)), H).serve_forever()
