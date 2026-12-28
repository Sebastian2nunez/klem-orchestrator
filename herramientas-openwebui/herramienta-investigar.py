"""
title: Investigar en internet
author: Klem Orchestrator
version: 1.1
description: Busca en internet y lee varias paginas en paralelo, devolviendo solo los parrafos relevantes con fuentes numeradas. Pensado para modelos locales: una llamada, poco contexto. La logica vive en orquestador\\web_nucleo.py.
requirements: httpx
"""

import importlib.util
import sys
from pathlib import Path

from pydantic import BaseModel, Field


def _ro(p):
    """Convierte rutas viejas con letra de disco ('D:\\IA\\...') de las valvulas en '/mnt/d/IA/...' (KLEM_DISCOS)."""
    import os, re
    if not isinstance(p, str):
        return p
    d = {k.strip().upper(): v.strip() for k, _, v in
         (x.partition("=") for x in os.environ.get("KLEM_DISCOS", "" if os.name == "nt" else "D=/mnt/d").split(";") if "=" in x)}
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", p)
    return str(Path(d[m.group(1).upper()]) / m.group(2).replace("\\", "/")) if m and m.group(1).upper() in d else p


class Tools:
    class Valves(BaseModel):
        carpeta_nucleo: str = Field(str(Path.home() / "Klem Orchestrator" / r"orquestador"), description="Donde esta web_nucleo.py")
        paginas: int = Field(4, description="Cuantas paginas leer por investigacion (mas = mas completo, mas contexto)")
        caracteres_por_pagina: int = Field(2500, description="Texto maximo que se toma de cada pagina")
        searxng_url: str = Field("", description="Opcional: tu instancia SearXNG (ej http://localhost:8888). Vacio = DuckDuckGo")

    def __init__(self):
        self.valves = self.Valves()
        self._mod = None
        self._mtime = 0.0

    def _w(self):
        ruta = Path(_ro(self.valves.carpeta_nucleo)) / "web_nucleo.py"
        mt = ruta.stat().st_mtime
        if self._mod is None or mt != self._mtime:
            spec = importlib.util.spec_from_file_location("web_nucleo", ruta)
            mod = importlib.util.module_from_spec(spec)
            sys.modules["web_nucleo"] = mod
            spec.loader.exec_module(mod)
            self._mod, self._mtime = mod, mt
        return self._mod

    async def investigar(self, pregunta: str, busquedas: str = "", __event_emitter__=None) -> str:
        """
        Investiga en internet en UNA llamada: busca, lee varias paginas a la vez y devuelve los parrafos relevantes
        con fuentes numeradas. Usala para datos actuales (precios, versiones, noticias, quien es, horarios) o cuando
        no estes seguro. Despues responde citando [1], [2] y lista las fuentes.
        :param pregunta: lo que hay que averiguar, en una frase
        :param busquedas: opcional, 1 a 3 busquedas distintas separadas por ; (ej: "godot 4.7 xr hand tracking; openxr godot manos"). Busca en ingles si el tema es tecnico
        """
        async def avisar(t):
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": t, "done": False}})
        consultas = [c.strip() for c in (busquedas or "").split(";") if c.strip()]
        try:
            r = await self._w().investigar(pregunta, consultas, self.valves.paginas, self.valves.caracteres_por_pagina,
                                          self.valves.searxng_url, avisar)
        except Exception as e:
            r = f"No pude investigar: {e}"
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": "Investigacion lista", "done": True}})
        return r

    async def leer_pagina(self, url: str, enfoque: str = "") -> str:
        """
        Lee una pagina concreta. Con 'enfoque' devuelve solo las partes que tienen que ver con eso (ahorra contexto).
        :param url: direccion completa con https://
        :param enfoque: opcional, que buscar dentro de la pagina
        """
        try:
            return await self._w().leer_enfocado(url, enfoque)
        except Exception as e:
            return f"No pude leer {url}: {e}"
