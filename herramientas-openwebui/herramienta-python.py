"""
title: Python (calculos, tablas y graficos)
author: Klem Orchestrator
version: 1.2
description: Ejecuta Python en el PC para calculos exactos, fechas, estadisticas, tablas y graficos. Los graficos aparecen en el chat.
"""

import ast
import base64
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

from pydantic import BaseModel, Field

EJECUTOR = r'''
import sys, ast, os
_raices = [os.path.normcase(os.path.abspath(r)) for r in os.environ.get("PY_PERMITIDO", "").split(";") if r]
if _raices:                       # temporales y caches de librerias (matplotlib, pip, etc.) tambien se pueden limpiar
    import tempfile
    _raices += [os.path.normcase(os.path.abspath(x)) for x in (tempfile.gettempdir(), os.path.expanduser("~/.matplotlib"),
                                                              os.path.expanduser("~/.cache"))]
def _guardia(evento, args):
    # Borrar, renombrar o mover solo dentro de las carpetas permitidas (la de trabajo y D:\IA\calc)
    if evento in ("os.remove", "os.rmdir", "shutil.rmtree", "os.rename", "os.truncate") and _raices:
        destino = args[0] if args else ""
        try:
            destino = os.path.normcase(os.path.abspath(os.fspath(destino)))
        except Exception:
            return
        if not any(destino == r or destino.startswith(r + os.sep) for r in _raices):
            raise PermissionError(f"Bloqueado: solo puedo borrar/mover archivos dentro de {_raices} (intentaste {destino})")
if _raices:
    sys.addaudithook(_guardia)
os.environ.setdefault("MPLBACKEND", "Agg")
fuente = open("_codigo.py", encoding="utf-8").read()
arbol = ast.parse(fuente)
if arbol.body and isinstance(arbol.body[-1], ast.Expr):      # como una consola: muestra la ultima expresion
    ultima = arbol.body.pop()
    arbol.body.append(ast.Expr(ast.Call(ast.Name("__mostrar", ast.Load()), [ultima.value], [])))
    ast.fix_missing_locations(arbol)
def __mostrar(v):
    if v is not None:
        print(repr(v) if not isinstance(v, str) else v)
g = {"__name__": "__main__", "__mostrar": __mostrar}
exec(compile(arbol, "codigo", "exec"), g)
try:
    import matplotlib.pyplot as plt
    for i, n in enumerate(plt.get_fignums()):
        plt.figure(n).savefig(f"_grafico_{i + 1}.png", dpi=110, bbox_inches="tight")
except Exception:
    pass
'''

# Siempre bloqueado: cosas que pueden romper el sistema o el disco
PELIGROSO_SIEMPRE = re.compile(r"(\bshutdown\b|\breboot\b|\bpoweroff\b|\bmkfs|\bwipefs\b|\bfdisk\b|\bparted\b|"
                               r"\bdd\s+[^\n]*of=/dev/|\bsudo\b|\bchown\s+-R\s+/|\bchmod\s+-R\s+[0-7]+\s+/(\s|$)|"
                               r"\brm\s+-[a-z]*r[a-z]*f?\s+/(\s|$)|>\s*/dev/sd|\bsystemctl\s+(stop|disable|mask)\b)", re.I)
# Modo "normal" (el de antes): ademas sin borrar archivos ni ejecutar comandos
PELIGROSO_NORMAL = re.compile(r"\b(shutil\.rmtree|os\.remove|os\.unlink|os\.rmdir|os\.system|subprocess|send2trash|"
                              r"Path\([^)]*\)\.unlink|\.rmdir\(|ctypes)", re.I)
PAQUETE_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]*(\[[A-Za-z0-9_,.\-]+\])?([<>=!~]=?[A-Za-z0-9_.*+\-]+(,[<>=!~]=?[A-Za-z0-9_.*+\-]+)*)?$")


WINDOWS = os.name == "nt"


async def _permitido(llamar, titulo: str, texto: str) -> bool:
    """En Windows no hay encierro: nada corre sin que el usuario lo vea y diga que si."""
    if not WINDOWS:
        return True
    if llamar is None:
        return False
    return bool(await llamar({"type": "confirmation", "data": {"title": titulo, "message": f"```\n{texto[:4000]}\n```"}}))


class Tools:
    class Valves(BaseModel):
        python: str = Field(str(Path.home() / "ia" / "venvs" / "calc" / ("Scripts/python.exe" if WINDOWS else "bin/python")),
                            description="Python con numpy, pandas, matplotlib y sympy (si no existe, usa el de Open WebUI)")
        carpeta: str = Field(str(Path.home() / "ia" / "calc" / "trabajo") if WINDOWS else "/mnt/d/IA/calc/trabajo", description="Donde se ejecuta el codigo y quedan los archivos que crea")
        segundos: int = Field(300, description="Tiempo maximo por ejecucion (descargas grandes: subelo)")
        permisos: str = Field("amplio", description="amplio = descarga, extrae, ejecuta comandos e instala librerias; "
                                                     "solo borra/mueve dentro de su carpeta. normal = solo calculos (como antes)")
        guia_excel: str = Field(str(Path.home() / "klem-orchestrator" / "skills" / "excel.md"), description="Guia de Excel en espanol")

    def __init__(self):
        self.valves = self.Valves()

    @staticmethod
    def _archivos(files) -> list:
        """(nombre, ruta) de los archivos que el usuario subio al chat."""
        out = []
        for f in files or []:
            if not isinstance(f, dict):
                continue
            d = f.get("file") if isinstance(f.get("file"), dict) else f
            ruta = d.get("path") or (d.get("meta") or {}).get("path") or f.get("path")
            nombre = d.get("filename") or (d.get("meta") or {}).get("name") or f.get("name") or (Path(ruta).name if ruta else "")
            if ruta and Path(ruta).exists():
                out.append((Path(str(nombre)).name, Path(ruta)))
        return out

    def guia_excel(self) -> str:
        """
        Guia para trabajar con Excel en espanol (Chile): nombres de funciones en espanol e ingles, separador ;
        recetas (BUSCARX, SUMAR.SI.CONJUNTO, tablas dinamicas, formato condicional) y como crear o arreglar
        planillas con Python. Leela ANTES de dar formulas de Excel o de crear/modificar un archivo .xlsx.
        """
        try:
            return Path(self.valves.guia_excel).read_text(encoding="utf-8")
        except Exception as e:
            return f"No pude leer la guia: {e}"

    async def archivos_del_chat(self, __files__=None) -> str:
        """
        Lista los archivos que el usuario subio al chat (Excel, CSV, etc.) con un vistazo: hojas, filas, columnas y
        primeras filas. Usala antes de analizar o modificar un archivo subido. En ejecutar_python esos archivos estan
        en la carpeta actual con su nombre original (ej: pd.read_excel("ventas.xlsx")).
        """
        lista = self._archivos(__files__)
        if not lista:
            return "El usuario no subio archivos en este chat (o no se pueden leer). Pidele que adjunte el archivo con el clip."
        py = self.valves.python if Path(self.valves.python).exists() else sys.executable
        codigo = ("import pandas as pd, sys\n"
                  "for n, r in " + repr([(n, str(r)) for n, r in lista]) + ":\n"
                  "    print('=====', n)\n"
                  "    try:\n"
                  "        if n.lower().endswith(('.xlsx', '.xlsm', '.xls')):\n"
                  "            hojas = pd.read_excel(r, sheet_name=None, nrows=8)\n"
                  "            import openpyxl\n"
                  "            wb = openpyxl.load_workbook(r, read_only=True)\n"
                  "            for h, df in hojas.items():\n"
                  "                ws = wb[h]\n"
                  "                print(f'-- hoja {h}: {ws.max_row} filas x {ws.max_column} columnas')\n"
                  "                print(df.head(5).to_string()[:1500])\n"
                  "        elif n.lower().endswith(('.csv', '.txt')):\n"
                  "            df = pd.read_csv(r, sep=None, engine='python', nrows=8)\n"
                  "            print(df.head(5).to_string()[:1500])\n"
                  "        else:\n"
                  "            print('(no es una tabla; se puede abrir igual por su nombre)')\n"
                  "    except Exception as e:\n"
                  "        print('no pude leerlo:', e)\n")
        try:
            r = subprocess.run([py, "-X", "utf8", "-c", codigo], capture_output=True, text=True, timeout=60,
                               encoding="utf-8", errors="replace")
            return (r.stdout or r.stderr or "(sin salida)")[-6000:]
        except Exception as e:
            return "Archivos: " + ", ".join(n for n, _ in lista) + f" (no pude ver su contenido: {e})"

    async def instalar_libreria(self, paquetes: str, __event_emitter__=None, __event_call__=None) -> str:
        """
        Instala librerias de Python (pip) en el Python de la IA para usarlas despues en ejecutar_python.
        Ejemplos: "requests", "py7zr rarfile", "yt-dlp", "pdfplumber pymupdf", "python-docx", "beautifulsoup4 lxml".
        Usala cuando ejecutar_python falle con ModuleNotFoundError o cuando sepas que necesitas una libreria nueva.
        :param paquetes: nombres de paquetes separados por espacio (se permiten versiones: paquete==1.2)
        """
        if self.valves.permisos != "amplio":
            return "Instalar librerias esta desactivado (permisos = normal en las valvulas de la herramienta)."
        lista = [x for x in re.split(r"[\s,]+", paquetes or "") if x]
        malos = [x for x in lista if not PAQUETE_OK.match(x) or x.startswith("-")]
        if not lista or malos:
            return "Nombres de paquete no validos: " + ", ".join(malos or ["(vacio)"])
        py = self.valves.python if Path(self.valves.python).exists() else sys.executable
        if not await _permitido(__event_call__, "Instalar librerias de Python", " ".join(lista)):
            return "El usuario no aprobo la instalacion."
        uv = Path(shutil.which("uv") or "/no/hay/uv")
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": "Instalando " + " ".join(lista) + "...", "done": False}})
        cmd = [str(uv), "pip", "install", "--python", py, *lista] if uv.exists() else [py, "-m", "pip", "install", *lista]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=900, encoding="utf-8", errors="replace")
            if r.returncode != 0 and not uv.exists() and "No module named pip" in (r.stderr or ""):
                subprocess.run([py, "-m", "ensurepip"], capture_output=True, timeout=300)
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=900, encoding="utf-8", errors="replace")
            texto = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()[-2500:]
        except Exception as e:
            return f"No se pudo instalar: {e}"
        finally:
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": "Instalacion terminada", "done": True}})
        return ("Instalado: " if r.returncode == 0 else "FALLO la instalacion: ") + " ".join(lista) + "\n" + texto

    async def ejecutar_python(self, codigo: str, __event_emitter__=None, __files__=None, __event_call__=None) -> str:
        """
        Ejecuta codigo Python y devuelve lo que imprime. Usala SIEMPRE para cuentas, porcentajes, fechas, conversiones,
        estadisticas, tablas o cualquier numero exacto (no calcules de cabeza), y para graficos con matplotlib
        (aparecen solos en el chat). Hay numpy, pandas, matplotlib, sympy, scipy y openpyxl. Usa print() para mostrar
        resultados (la ultima expresion tambien se muestra). Los archivos que el usuario subio al chat estan en la carpeta
        actual con su nombre original. Los archivos que crees (xlsx, csv, png...) aparecen en el chat para descargar:
        guardalos con un nombre nuevo, nunca sobrescribas el original. Para Excel lee antes guia_excel.
        Tambien puede: descargar de internet (urllib, o requests/yt-dlp si los instalas con instalar_libreria),
        extraer zip/tar (zipfile, tarfile; 7z/rar instalando py7zr/rarfile), leer cualquier archivo del PC por su ruta
        completa, ejecutar programas con subprocess. Solo puede borrar o mover archivos dentro de su carpeta de trabajo.
        Si falta una libreria (ModuleNotFoundError), instalala con instalar_libreria y vuelve a ejecutar.
        :param codigo: el programa completo en Python
        """
        amplio = self.valves.permisos == "amplio"
        if PELIGROSO_SIEMPRE.search(codigo or "") or (not amplio and PELIGROSO_NORMAL.search(codigo or "")):
            return ("No permitido: " + ("ese comando puede danar el sistema o el disco." if amplio else
                    "con permisos 'normal' este Python solo hace calculos y graficos."))
        py = self.valves.python if Path(self.valves.python).exists() else sys.executable
        if not await _permitido(__event_call__, "Ejecutar Python", codigo):
            return "El usuario no aprobo el codigo."
        base = Path(self.valves.carpeta)
        trabajo = base / (time.strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:4])
        trabajo.mkdir(parents=True, exist_ok=True)
        subidos = set()
        for nombre, ruta in self._archivos(__files__):          # los archivos del chat, por su nombre
            try:
                shutil.copy2(ruta, trabajo / nombre)
                subidos.add(nombre)
            except Exception:
                pass
        (trabajo / "_codigo.py").write_text(codigo, encoding="utf-8")
        (trabajo / "_ejecutor.py").write_text(EJECUTOR, encoding="utf-8")
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": "Ejecutando Python...", "done": False}})
        t0 = time.time()
        try:
            r = subprocess.run([py, "-X", "utf8", "_ejecutor.py"], cwd=str(trabajo), capture_output=True, text=True,
                               timeout=max(5, int(self.valves.segundos)), encoding="utf-8", errors="replace",
                               env=dict(os.environ, MPLBACKEND="Agg", PYTHONIOENCODING="utf-8",
                                        PY_PERMITIDO=str(base) if amplio else ""))
            salida, error, codigo_fin = r.stdout, r.stderr, r.returncode
        except subprocess.TimeoutExpired:
            salida, error, codigo_fin = "", f"Se paso de {self.valves.segundos} s (bucle infinito o calculo muy pesado).", 1
        graficos = sorted(trabajo.glob("_grafico_*.png"))
        if graficos and __event_emitter__:
            html = "".join(f'<img style="max-width:100%;border-radius:8px;background:#fff" src="data:image/png;base64,'
                           f'{base64.b64encode(g.read_bytes()).decode()}"><br>' for g in graficos)
            await __event_emitter__({"type": "embeds", "data": {"embeds": [
                f'<html><body style="margin:0;background:transparent">{html}</body></html>']}})
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": f"Python listo en {time.time() - t0:.1f} s",
                                                                "done": True}})
        creados = [f.name for f in trabajo.iterdir() if not f.name.startswith("_") and
                   (f.name not in subidos or f.stat().st_mtime > t0)]
        descargables = [n for n in creados if not n.lower().endswith(".png") or not n.startswith("_grafico")]
        if descargables and __event_emitter__:
            rel = trabajo.name
            enlaces = "".join(
                f'<a class="b" target="_blank" download data-r="{rel}/{n}">⬇ {n}</a>' for n in descargables[:10])
            await __event_emitter__({"type": "embeds", "data": {"embeds": [
                '<html><body style="margin:0;font-family:sans-serif"><style>.b{display:inline-block;margin:4px 6px 4px 0;'
                'padding:7px 12px;border-radius:8px;background:#2b3448;color:#e6e9ef;text-decoration:none;font-size:13px}'
                '</style>' + enlaces + '<script>var h="127.0.0.1",p="http:";try{h=parent.location.hostname;p=parent.location.protocol}'
                'catch(e){}var base=p=="https:"?"https://"+h:"http://"+h+":8080";'
                'document.querySelectorAll("a[data-r]").forEach(function(a){a.href=base+"/calc/"+a.dataset.r;});'
                '</script></body></html>']}})
        partes = []
        if salida.strip():
            partes.append("Salida:\n" + salida.strip()[-8000:])
        if codigo_fin != 0:
            lineas = [l for l in error.strip().splitlines() if "_ejecutor.py" not in l]
            partes.append("ERROR (corrige el codigo y vuelve a ejecutar):\n" + "\n".join(lineas)[-3000:])
        if graficos:
            partes.append(f"{len(graficos)} grafico(s) ya mostrados en el chat.")
        if creados:
            partes.append(f"Archivos creados (ya tienen boton de descarga en el chat; tambien quedan en {trabajo}): "
                          + ", ".join(creados[:20]))
        return "\n\n".join(partes) or "(el codigo no imprimio nada; usa print())"
