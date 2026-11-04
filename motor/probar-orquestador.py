"""Chequeo rapido del orquestador: llama a las rutas que solo LEEN (no carga modelos ni usa la tarjeta).
Uso (con el orquestador encendido):  python motor/probar-orquestador.py [--url http://127.0.0.1:8080]"""
from __future__ import annotations

import argparse
import socket
import time

import httpx

import comun as c

RUTAS = ("/health", "/v1/models", "/app", "/panel", "/api/estado", "/api/config", "/api/opciones", "/api/autopiloto",
         "/api/proyectos", "/api/galeria", "/api/avisos", "/api/aprobaciones", "/api/h3/disponible")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--url", default=f"http://127.0.0.1:{c.PUERTO_ORQ}")
    url = p.parse_args().url.rstrip("/")
    mal = []
    for r in RUTAS:
        t0 = time.time()
        try:
            resp = httpx.get(url + r, timeout=20)
            resp.raise_for_status()
            c.say(f"  OK    {r:<22} {(time.time() - t0) * 1000:5.0f} ms  {len(resp.content):8} bytes", "verde")
        except Exception as e:
            c.say(f"  FALLA {r:<22} {e}", "rojo")
            mal.append(r)
    try:
        e = httpx.get(url + "/api/estado", timeout=20).json()
        c.say("\nServicios: " + ", ".join(f"{k}={'si' if v else 'no'}" for k, v in (e.get("servicios") or {}).items()))
        if e.get("avisosConfig"):
            c.say("Revisar configuracion:", "amarillo")
            for a in e["avisosConfig"]:
                c.say(f"  - {a}", "amarillo")
    except Exception:
        pass
    # el puerto del modelo (8081) no debe responder desde fuera de este PC
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
            sk.connect(("192.168.1.1", 80))
            ip = sk.getsockname()[0]
        with socket.socket() as s:
            s.settimeout(1.5)
            abierto = s.connect_ex((ip, 8081)) == 0
        c.say(f"Ojo: el puerto 8081 responde en {ip} (deberia estar solo en 127.0.0.1)" if abierto
              else "Puerto 8081 cerrado hacia fuera: bien", "amarillo" if abierto else "verde")
    except OSError:
        pass
    c.say()
    if mal:
        c.say(f"{len(RUTAS) - len(mal)} bien, {len(mal)} con falla: {', '.join(mal)}", "rojo")
        return 1
    c.say(f"Todo bien ({len(RUTAS)} rutas).", "verde")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
