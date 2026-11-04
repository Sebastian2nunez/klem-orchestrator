"""
Orquestador IA (ia-v25)
=======================
Un solo punto de entrada para la app propia, Cline, Open WebUI y lo que sea que hable "OpenAI":
  http://localhost:8080/v1   -> API compatible con OpenAI
  http://localhost:8080/     -> panel de control

Cada pedido trae un "model". Puede ser un ROL (arquitecto, constructor, revisor, chat)
o el id de un modelo de modelos.json. Si ese modelo no esta cargado, el orquestador
descarga el actual y carga el pedido con SUS ajustes (los del optimizador y los del panel),
espera a que este listo y responde. Los pedidos se atienden de a uno, en orden de llegada.

Dependencias: requirements.txt (fastapi, uvicorn, httpx y pocas mas).
"""
from __future__ import annotations

import asyncio
import contextlib
import base64
import collections
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import uuid
from urllib.parse import urlencode
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse


# ---------------------------------------------------------------- partes
# El codigo esta dividido en orquestador/partes/NN_*.py (cada una < 610 lineas, para que las IA las lean enteras).
# Se cargan en orden en ESTE espacio de nombres: es igual que tener un solo archivo. Los errores muestran la parte.
import __future__ as _fut

_CARPETA = Path(__file__).resolve().parent
if str(_CARPETA) not in sys.path:          # avisos, medios, herramientas_codigo... se importan aunque se corra desde otra carpeta
    sys.path.insert(0, str(_CARPETA))
PARTES = sorted((_CARPETA / "partes").glob("[0-9][0-9]_*.py"))
for _parte in PARTES:
    exec(compile(_parte.read_text(encoding="utf-8"), str(_parte), "exec",
                 flags=_fut.annotations.compiler_flag, dont_inherit=True), globals())


if __name__ == "__main__":
    main()
