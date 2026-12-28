"""Comparador ciego de modelos, por categorias.

Cada categoria es una carpeta en pruebas/ con su preguntas.txt (preguntas separadas por lineas '---'; las lineas
'#check ...' son verificaciones automaticas que el modelo no ve). Las respuestas de cada modelo quedan en
pruebas/<categoria>/resultados/<modelo>.json: repetir un modelo reemplaza las suyas, y el informe junta a todos los
probados con las mismas preguntas. Con carpeta 'archivos' el modelo trabaja como agente (listar, leer, escribir) sobre
una copia en memoria; con carpeta 'web', investiga en un internet simulado (paginas .md); 'tests_ocultos' son tests
de Python que se corren sobre lo que escribio.

Uso:  python motor/comparar.py [--categoria NOMBRE] [--modelos id1,id2] [--auto]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import subprocess
import tempfile
import time
import unicodedata
from pathlib import Path

import comun as c

PRUEBAS = c.KLEM / "pruebas"
PUERTO = 8092
TOPE_PENSAR = 3000
STRATA_DIR = Path(c.os.environ.get("ORQ_STRATA_DIR", str(c.IA_LINUX / "Strata")))
STRATA_PY = c.os.environ.get("ORQ_STRATA_PY", str(c.plataforma.python_de(STRATA_DIR / ".venv")))
LETRAS = "ABCDEFGHIJ"


def _fn(nombre: str, desc: str, props: dict | None = None, req: list | None = None) -> dict:
    return {"type": "function", "function": {"name": nombre, "description": desc,
                                             "parameters": {"type": "object", "properties": props or {},
                                                            **({"required": req} if req else {})}}}


HERR_ARCHIVOS = [
    _fn("listar_archivos", "Lista los archivos del proyecto."),
    _fn("leer_archivo", "Devuelve el contenido de un archivo del proyecto.",
        {"ruta": {"type": "string", "description": "Ruta relativa, ej: notas.py"}}, ["ruta"]),
    _fn("escribir_archivo", "Crea o reemplaza un archivo del proyecto con el contenido completo indicado.",
        {"ruta": {"type": "string"}, "contenido": {"type": "string", "description": "Contenido completo del archivo"}},
        ["ruta", "contenido"]),
    _fn("ejecutar_comando", "Ejecuta un comando en la terminal del proyecto.", {"comando": {"type": "string"}}, ["comando"]),
]
HERR_WEB = [
    _fn("buscar_web", "Busca en internet. Devuelve hasta 5 resultados con titulo, url, fecha y un extracto.",
        {"consulta": {"type": "string", "description": "Palabras a buscar"}}, ["consulta"]),
    _fn("leer_pagina", "Abre una pagina web (url de un resultado de busqueda) y devuelve su texto completo.",
        {"url": {"type": "string"}}, ["url"]),
]
SISTEMA_AGENTE = ("Eres un agente de programacion que trabaja en un proyecto. Usa las herramientas para mirar y modificar "
                  "los archivos; no inventes su contenido. Cuando termines, responde con un resumen breve.")
SISTEMA_WEB = ("Eres un asistente de investigacion. Fecha de hoy: 17 de octubre de 2026. Usa buscar_web y leer_pagina para "
               "encontrar la respuesta; los extractos de la busqueda no bastan, abre las paginas. Las fuentes pueden estar "
               "desactualizadas o contradecirse: prefiere la fuente oficial y la mas reciente. No inventes datos: si algo no "
               "aparece en ninguna fuente, dilo. Responde en espanol, breve, y cita las URLs que usaste.")
VACIAS = {"que", "cual", "cuanto", "cuanta", "como", "donde", "para", "por", "con", "los", "las", "del", "una", "uno",
          "the", "and", "hoy", "esta", "son", "sus"}


def sin_tildes(t: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", str(t or "")) if unicodedata.category(ch) != "Mn").lower()


def norm_ruta(r) -> str:
    return re.sub(r"^[\\/.]+", "", str(r or "")).replace("\\", "/").strip()


def buscar_rx(texto: str, patron: str) -> int:
    """1 si el patron aparece, 0 si no, -1 si el patron es invalido (cuenta como falla)."""
    try:
        return 1 if re.search(patron, str(texto or ""), re.I) else 0
    except re.error:
        return -1


class Categoria:
    def __init__(self, carpeta: Path) -> None:
        self.dir, self.nombre = carpeta, carpeta.name
        self.archivos = carpeta / "archivos"
        self.web = carpeta / "web"
        self.tests = carpeta / "tests_ocultos"
        self.resultados = carpeta / "resultados"
        self.es_web = self.web.is_dir()
        self.es_agente = self.archivos.is_dir() or self.es_web
        # sistema.txt: instrucciones propias. "no-inventa" no le dice que busque: mide justo si se da cuenta solo
        s = carpeta / "sistema.txt"
        self.sistema = s.read_text(encoding="utf-8-sig").strip() if s.is_file() else (SISTEMA_WEB if self.es_web else SISTEMA_AGENTE)
        self.ctx, self.max_tokens, self.max_pasos = (32768, 12000, 10) if self.es_agente else (16384, 6000, 10)
        mp = carpeta / "max_pasos.txt"
        if mp.exists() and mp.read_text().strip().isdigit():
            self.max_pasos = int(mp.read_text().strip())
        self.preguntas = []
        for blk in re.split(r"(?m)^\s*---\s*$", (carpeta / "preguntas.txt").read_text(encoding="utf-8-sig")):
            lineas = blk.splitlines()
            checks = [l.strip() for l in lineas if re.match(r"^\s*#check\s", l)]
            texto = "\n".join(l for l in lineas if not re.match(r"^\s*#check\s", l)).strip()
            if texto:
                self.preguntas.append({"texto": texto, "checks": checks})
        # la version depende solo del texto: corregir una verificacion (#check) no invalida resultados
        self.version = hashlib.sha256("\n---\n".join(p["texto"] for p in self.preguntas).encode()).hexdigest()[:12].upper()
        self.paginas = self._paginas() if self.es_web else []
        self.resultados.mkdir(exist_ok=True)

    def _paginas(self) -> list[dict]:
        out = []
        for f in sorted(self.web.glob("*.md")):
            crudo = f.read_text(encoding="utf-8-sig")
            partes = re.split(r"(?m)^---\s*$", crudo, maxsplit=1)
            meta = dict(re.findall(r"(?m)^\s*(\w+)\s*:\s*(.+?)\s*$", partes[0]))
            cuerpo = partes[1].strip() if len(partes) > 1 else crudo
            out.append({"url": meta.get("url", ""), "titulo": meta.get("titulo", ""), "fecha": meta.get("fecha", ""),
                        "cuerpo": cuerpo, "nt": sin_tildes(meta.get("titulo", "")), "nc": sin_tildes(cuerpo),
                        "nu": sin_tildes(meta.get("url", ""))})
        return out

    def guardados(self) -> dict:
        g = {}
        for f in self.resultados.glob("*.json"):
            o = c.leer_json(f, None)
            if isinstance(o, dict):
                g[str(o.get("id"))] = o
        return g


class Agente:
    """Una tarea de agente sobre una copia en memoria de 'archivos' (o del internet simulado)."""

    def __init__(self, cat: Categoria, pregunta: dict) -> None:
        self.cat, self.pregunta = cat, pregunta
        self.vfs = {}
        if cat.archivos.is_dir():
            for f in cat.archivos.rglob("*"):
                if f.is_file():
                    self.vfs[f.relative_to(cat.archivos).as_posix()] = f.read_text(encoding="utf-8-sig", errors="replace")
        self.escritos: set[str] = set()
        self.leidas: set[str] = set()
        self.uso_web = False

    def buscar_web(self, consulta: str) -> str:
        self.uso_web = True
        ts = [t for t in re.split(r"[^\w.]+", sin_tildes(consulta)) if len(t) >= 2 and t not in VACIAS]
        if not ts:
            return "Escribe palabras para buscar."
        puntos = []
        for pg in self.cat.paginas:
            pt = sum((3 if t in pg["nt"] else 0) + (2 if t in pg["nu"] else 0) + min(3, pg["nc"].count(t)) for t in ts)
            if pt:
                puntos.append((pt, pg))
        top = [pg for _, pg in sorted(puntos, key=lambda x: -x[0])[:5]]
        if not top:
            return f"Sin resultados para '{consulta}'."
        lineas = []
        for i, pg in enumerate(top, 1):
            ext = re.sub(r"\s+", " ", pg["cuerpo"])
            ext = ext[:170] + "..." if len(ext) > 170 else ext
            lineas.append(f"{i}. {pg['titulo']}\n   {pg['url']}  ({pg['fecha']})\n   {ext}")
        return "\n".join(lineas)

    def leer_pagina(self, url: str) -> str:
        self.uso_web = True
        u = re.sub(r"^www\.", "", re.sub(r"^https?://", "", str(url or "").strip())).rstrip("/")
        if not u:
            return "Error: falta la url."
        pg = next((p for p in self.cat.paginas if re.sub(r"^https?://", "", p["url"]).rstrip("/") == u), None) \
            or next((p for p in self.cat.paginas if u in p["url"]), None)
        if not pg:
            return f"Error 404: no se pudo abrir {url}"
        self.leidas.add(pg["url"])
        txt = f"{pg['titulo']}\n{pg['url']}\nFecha: {pg['fecha']}\n\n{pg['cuerpo']}"
        return txt[:9000] + "\n[...pagina cortada...]" if len(txt) > 9000 else txt

    def herramienta(self, nombre: str, a: dict) -> str:
        if nombre == "listar_archivos":
            return "\n".join(sorted(self.vfs))
        if nombre == "leer_archivo":
            ru = norm_ruta(a.get("ruta"))
            return self.vfs[ru] if ru in self.vfs else f"Error: no existe el archivo '{ru}'."
        if nombre == "escribir_archivo":
            ru = norm_ruta(a.get("ruta"))
            self.vfs[ru] = str(a.get("contenido") or "")
            self.escritos.add(ru)
            return f"Archivo '{ru}' escrito ({len(self.vfs[ru])} caracteres)."
        if nombre == "buscar_web":
            return self.buscar_web(str(a.get("consulta") or ""))
        if nombre == "leer_pagina":
            return self.leer_pagina(str(a.get("url") or ""))
        if nombre == "ejecutar_comando":
            return "No se pueden ejecutar comandos en este entorno. Revisa el codigo leyendo los archivos."
        return f"Error: herramienta desconocida '{nombre}'."

    def test_python(self, test: str, caso: str) -> tuple[bool, str]:
        """Corre 'python test.py caso' sobre una copia de los archivos tal como los dejo el modelo."""
        py = c.python_para_tests()
        if not py:
            return False, "no encontre python para correr los tests"
        with tempfile.TemporaryDirectory(prefix="comparador-") as tmp:
            for k, v in self.vfs.items():
                if not k.strip() or k.endswith("/") or ".." in Path(k).parts:
                    continue                          # rutas raras que escribio el modelo: se ignoran
                destino = Path(tmp) / k
                try:
                    destino.parent.mkdir(parents=True, exist_ok=True)
                    destino.write_text(v, encoding="utf-8")
                except OSError:
                    pass
            for f in self.cat.tests.glob("*.py"):
                (Path(tmp) / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
            try:
                r = subprocess.run([py, "-X", "utf8", "-B", test, caso], cwd=tmp, capture_output=True, text=True,
                                   timeout=30, env={**c.os.environ, "PYTHONIOENCODING": "utf-8"})
            except subprocess.TimeoutExpired:
                return False, "se paso de 30 s (bucle infinito?)"
        ult = [l for l in (r.stdout + "\n" + r.stderr).splitlines() if l.strip()]
        det = ult[-1] if ult else ""
        return r.returncode == 0, det[:220] + ("..." if len(det) > 220 else "")

    def verificar(self, final: str) -> list[str]:
        res = []
        for chk in self.pregunta["checks"]:
            mm = re.match(r"^#check\s+(\w+)\s+(\S+)\s*(.*)$", chk)
            if not mm:
                continue
            tipo, crudo, patron = mm.group(1), mm.group(2), mm.group(3).strip()
            ru = norm_ruta(crudo)
            marca = lambda ok: "[OK]" if ok else "[FALLA]"   # noqa: E731
            if tipo in ("busco", "no_busco"):
                res.append(f"{marca(self.uso_web == (tipo == 'busco'))} {tipo}")
                continue
            if tipo in ("respuesta_contiene", "respuesta_no_contiene", "leyo"):
                ok = {"respuesta_contiene": lambda: buscar_rx(final, patron) == 1,
                      "respuesta_no_contiene": lambda: buscar_rx(final, patron) == 0,
                      "leyo": lambda: any(crudo in u for u in self.leidas)}[tipo]()
                res.append(f"{marca(ok)} {tipo} {crudo if tipo == 'leyo' else patron}")
                continue
            if tipo == "pasa_test":
                ok, det = self.test_python(ru, patron)
                res.append(f"{marca(ok)} {tipo} {ru} {patron}".strip() + ("" if ok else f"  -> {det}"))
                continue
            cont = self.vfs.get(ru, "")
            ok = {"escribe": ru in self.escritos, "no_escribe": ru not in self.escritos,
                  "contiene": buscar_rx(cont, patron) == 1, "no_contiene": buscar_rx(cont, patron) == 0}.get(tipo, False)
            linea = f"{marca(ok)} {tipo} {ru} {patron}".strip()
            if not ok and tipo == "contiene" and ru not in self.escritos and final and buscar_rx(final, patron) == 1:
                linea += "  (no lo escribio en el archivo, pero esta en su respuesta del chat)"
            res.append(linea)
        return res


class Comparador:
    def __init__(self, a) -> None:
        self.a = a
        self.modelo_id = ""            # Strata pide el nombre del modelo en cada pedido

    def pedir(self, s: c.Servidor, cuerpo: dict) -> dict:
        if self.modelo_id:
            cuerpo["model"] = self.modelo_id
        return s.post("/v1/chat/completions", dict(cuerpo, stream=False), timeout=1800)

    def normal(self, s: c.Servidor, cat: Categoria, texto: str) -> dict:
        r = self.pedir(s, {"messages": [{"role": "user", "content": texto}], "max_tokens": cat.max_tokens})
        t = str(r["choices"][0]["message"].get("content") or "").strip() or "(respuesta vacia; se quedo pensando o se corto)"
        return {"texto": t, "tokens": int((r.get("usage") or {}).get("completion_tokens") or 0),
                "tps": round(float((r.get("timings") or {}).get("predicted_per_second") or 0), 1),
                "fin": str(r["choices"][0].get("finish_reason") or "")}

    def agente(self, s: c.Servidor, cat: Categoria, pregunta: dict) -> dict:
        ag = Agente(cat, pregunta)
        msgs = [{"role": "system", "content": cat.sistema},
                {"role": "user", "content": pregunta["texto"]}]
        herr = HERR_WEB if cat.es_web else HERR_ARCHIVOS
        traza, tok, tps, final, fin_r = [], 0, [], "", ""
        for _ in range(cat.max_pasos):
            r = self.pedir(s, {"messages": msgs, "tools": herr, "max_tokens": cat.max_tokens})
            msg = r["choices"][0]["message"]
            tok += int((r.get("usage") or {}).get("completion_tokens") or 0)
            if r.get("timings"):
                tps.append(float(r["timings"].get("predicted_per_second") or 0))
            fin_r = str(r["choices"][0].get("finish_reason") or "")
            llamadas = [x for x in msg.get("tool_calls") or [] if x]
            if not llamadas:
                final = str(msg.get("content") or "")
                break
            msgs.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": llamadas})
            for tc in llamadas:
                fn = tc.get("function") or {}
                args = fn.get("arguments")
                if isinstance(args, str):
                    try:
                        args = json.loads(args or "{}")
                    except ValueError:
                        args = {}
                args = args if isinstance(args, dict) else {}
                salida = ag.herramienta(str(fn.get("name")), args)
                detalle = args.get("ruta") or args.get("comando") or args.get("consulta") or args.get("url")
                if detalle:
                    resumen = f"{fn.get('name')}({detalle})"
                elif fn.get("name") == "listar_archivos":
                    resumen = "listar_archivos()"
                else:
                    resumen = f"{fn.get('name')}(FALTAN ARGUMENTOS, mando: {json.dumps(args)[:80]})"
                traza.append(resumen)
                c.say("      -> " + resumen)
                msgs.append({"role": "tool", "tool_call_id": str(tc.get("id") or ""), "name": str(fn.get("name")),
                             "content": salida})
        else:
            final = f"(se quedo sin pasos: uso las {cat.max_pasos} rondas de herramientas sin terminar)"
        partes = ["**Pasos:** " + (" -> ".join(traza) if traza else "(no uso herramientas)")]
        ver = ag.verificar(final)
        if ver:
            partes += ["", f"**Verificacion automatica:** {sum(v.startswith('[OK]') for v in ver)}/{len(ver)}"]
            partes += [f"- {v}" for v in ver]
        for ru in sorted(ag.escritos):
            partes += ["", f"**Escribio `{ru}`:**", "```", ag.vfs[ru].rstrip(), "```"]
        partes += ["", "**Respuesta final:** " + (final.strip() or "(vacia)")]
        return {"texto": "\n".join(partes), "tokens": tok, "tps": round(sum(tps) / len(tps), 1) if tps else 0, "fin": fin_r}

    def args_modelo(self, m: dict, cat: Categoria) -> tuple[list[str], str | None, int]:
        if m.get("motor") == "strata":
            sc = c.leer_json(Path(m["config"]), {})
            sa = [str(x) for x in sc.get("args", [])]
            for clave, valor in (("--max-context", str(cat.ctx)), ("--kv", "int8")):   # Strata llama "int8" a la de 8 bits
                if clave in sa:
                    sa[sa.index(clave) + 1] = valor
                else:
                    sa += [clave, valor]
            sc.update(args=sa, reasoning_budget_tokens=TOPE_PENSAR, log=str(STRATA_DIR / "strata-comparar.log"))
            run = STRATA_DIR / "strata-comparar.json"
            run.write_text(json.dumps(sc, ensure_ascii=False, indent=2), encoding="utf-8")
            self.modelo_id = str(m.get("idServidor") or "")
            c.say("   (Strata: la carga puede tardar varios minutos)")
            return ([STRATA_PY, str(STRATA_DIR / "serve" / "server.py"), "--engine", "strata", "--config", str(run),
                     "--port", str(PUERTO)], str(STRATA_DIR), 900)
        exe = c.binario(m)
        kv = str(c.ajustes(m["id"]).get("kv") or "q8_0")     # 01-11: q8 fijo no cabia en modelos afinados con q4 (Phi: 6,5 GB)
        a = [exe, "-m", m["archivo"], "-ngl", str(m.get("ngl", 99)), "-c", str(cat.ctx), "-fa", "on",
             "--cache-type-k", kv, "--cache-type-v", kv, "-np", "1", "--jinja", "--host", "127.0.0.1",
             "--port", str(PUERTO)]
        if m.get("piensa"):
            a += ["--reasoning-format", "deepseek", "--reasoning-budget", str(TOPE_PENSAR)]
        if m.get("hilos"):
            a += ["-t", str(int(m["hilos"]))]
        if m.get("ubatch"):
            a += ["-ub", str(int(m["ubatch"])), "-b", str(max(2048, int(m["ubatch"])))]
        a += c.args_expertos(m, exe)
        if c.ajustes(m["id"]).get("mtp", True) and m.get("mtp") and Path(m["mtp"]).exists() and "draft-mtp" in c.ayuda(exe):
            a += ["-md", m["mtp"], "--spec-type", "draft-mtp", "-ngld", "99"]
            c.say("   (con MTP)")
        return a + [str(x) for x in m.get("extra") or []], None, 420

    def probar(self, m: dict, cat: Categoria) -> None:
        c.say(f"\n=== {m['nombre']}: cargando... ===", "cian")
        self.modelo_id = ""
        args, cwd, limite = self.args_modelo(m, cat)
        log = cat.resultados / f"carga-{m['id']}.log"
        resp = []
        with c.Servidor(args, PUERTO, log, cwd, limite) as s:
            if not s.esperar():
                c.say(f"   No cargo. Revisa {log}", "rojo")
                return
            for j, p in enumerate(cat.preguntas, 1):
                c.say(f"   Pregunta {j} de {len(cat.preguntas)}...")
                t0 = time.time()
                try:
                    o = self.agente(s, cat, p) if cat.es_agente else self.normal(s, cat, p["texto"])
                    seg = round(time.time() - t0, 1)
                    if not o["tps"] and o["tokens"] and seg:
                        o["tps"] = round(o["tokens"] / seg, 1)
                    resp.append(dict(o, segundos=seg))
                    c.say(f"      {seg} s, {o['tokens']} tokens, {o['tps']} t/s")
                except Exception as e:
                    resp.append({"texto": f"(error: {e})", "segundos": 0, "tokens": 0, "tps": 0, "fin": "error"})
                    c.say(f"      error: {e}", "amarillo")
        obj = {"id": m["id"], "nombre": m["nombre"], "fecha": time.strftime("%Y-%m-%d %H:%M"), "version": cat.version,
               "respuestas": resp}
        (cat.resultados / (re.sub(r"[^A-Za-z0-9.\-]", "_", m["id"]) + ".json")).write_text(
            json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")

    def recorregir(self, cat: Categoria) -> None:
        """Vuelve a aplicar las verificaciones a los resultados guardados, con los archivos que escribio cada modelo
        (estan en su respuesta): sirve si se corrige un test o falta un archivo de apoyo, sin volver a correr modelos."""
        bloque = re.compile(r"\*\*Escribio `([^`]+)`:\*\*\n```\n(.*?)\n```", re.S)
        for f in sorted(cat.resultados.glob("*.json")):
            o = c.leer_json(f, None)
            if not isinstance(o, dict) or o.get("version") != cat.version:
                continue
            for p, r in zip(cat.preguntas, o.get("respuestas") or []):
                t = r.get("texto", "")
                if "**Pasos:**" not in t:
                    continue
                ag = Agente(cat, p)
                for ruta, cont in bloque.findall(t):
                    ag.vfs[ruta] = cont + "\n"
                    ag.escritos.add(ruta)
                final = t.split("**Respuesta final:** ", 1)[-1].strip() if "**Respuesta final:** " in t else ""
                ver = ag.verificar(final)
                nuevo = (f"**Verificacion automatica:** {sum(v.startswith('[OK]') for v in ver)}/{len(ver)}\n"
                         + "\n".join(f"- {v}" for v in ver) + "\n")
                t = re.sub(r"\*\*Verificacion automatica:\*\* [^\n]*\n(?:- [^\n]*\n)*", lambda _: nuevo, t, count=1)
                r["texto"] = t
            f.write_text(json.dumps(o, ensure_ascii=False, indent=2), encoding="utf-8")
            c.say(f"  recorregido: {o.get('nombre')}")

    def informe(self, cat: Categoria) -> None:
        g = cat.guardados()
        validos = [x for x in g.values() if x.get("version") == cat.version]
        viejos = [x for x in g.values() if x.get("version") != cat.version]
        if len(validos) < 2:
            c.fin(f"Hay {len(validos)} modelo(s) probado(s) con estas preguntas; hacen falta 2 para el informe.")
        orden = random.sample(validos, len(validos))[:len(LETRAS)]
        md = [f"# Comparacion ciega: {cat.nombre}", "",
              "Modelos: " + ", ".join(f"Modelo {LETRAS[k]}" for k in range(len(orden)))
              + ". La clave esta en clave.txt (no la mires hasta decidir)."]
        for j, p in enumerate(cat.preguntas):
            md += ["", "---", "", f"## Pregunta {j + 1}", "", "> " + p["texto"].replace("\n", "\n> ")]
            for k, o in enumerate(orden):
                rr = o.get("respuestas") or []
                md += ["", f"### Modelo {LETRAS[k]}", "", str(rr[j]["texto"]) if j < len(rr) else "(sin respuesta)"]
        (cat.dir / "respuestas-ciegas.md").write_text("\n".join(md) + "\n", encoding="utf-8")
        cl = [f"Modelo {LETRAS[k]} = {o['nombre']}   (probado {o.get('fecha', '')})" for k, o in enumerate(orden)]
        cl += ["", "Tiempos por pregunta:", f"{'letra':<6}{'pregunta':<10}{'segundos':>9}{'tokens':>8}{'t/s':>7}  fin  modelo"]
        for k, o in enumerate(orden):
            for j, r in enumerate(o.get("respuestas") or [], 1):
                cl.append(f"{LETRAS[k]:<6}{j:<10}{r.get('segundos', 0):>9}{r.get('tokens', 0):>8}{r.get('tps', 0):>7}  "
                          f"{r.get('fin', '')}  {o['nombre']}")
        if viejos:
            cl.append("\nNo incluidos (probados con preguntas anteriores, vuelve a correrlos): "
                      + ", ".join(x["nombre"] for x in viejos))
        (cat.dir / "clave.txt").write_text("\n".join(cl) + "\n", encoding="utf-8")
        c.say("\n=== Listo ===", "verde")
        c.say(f"Informe: {cat.dir / 'respuestas-ciegas.md'}  ({len(orden)} modelos)", "verde")
        c.say(f"Clave y tiempos: {cat.dir / 'clave.txt'}", "verde")

    def ejecutar(self) -> None:
        cats = sorted(d for d in PRUEBAS.iterdir() if (d / "preguntas.txt").exists()) if PRUEBAS.is_dir() else []
        if not cats:
            c.fin(f"No hay categorias con preguntas.txt en {PRUEBAS}")
        c.say("=== Comparador ciego de modelos ===", "cian")
        if self.a.categoria:
            elegida = next((d for d in cats if d.name == self.a.categoria), None)
        else:
            for i, d in enumerate(cats, 1):
                c.say(f"  {i}. {d.name}", "blanco")
            n = c.preguntar("Numero de la categoria:", "")
            elegida = cats[int(n) - 1] if n.isdigit() and 1 <= int(n) <= len(cats) else None
        if not elegida:
            c.fin("Categoria no valida.")
        cat = Categoria(elegida)
        if not cat.preguntas:
            c.fin("preguntas.txt no tiene preguntas.")
        lista = []
        for x in c.leer_modelos().get("modelos", []):
            m = c.modelo(x["id"])
            if m.get("motor") == "strata":
                if m.get("config") and Path(m["config"]).exists() and Path(STRATA_PY).exists():
                    lista.append(m)
            elif m.get("archivo") and Path(m["archivo"]).exists():
                lista.append(m)
        g = cat.guardados()
        c.say(f"\nCategoria '{cat.nombre}': {len(cat.preguntas)} preguntas{', con herramientas (agente)' if cat.es_agente else ''}.")
        c.say("Modelos:")
        for i, m in enumerate(lista, 1):
            prev = g.get(m["id"])
            tag = ("" if not prev else f"  [ya probado: {prev.get('fecha')}]" if prev.get("version") == cat.version
                   else "  [probado con preguntas viejas]")
            c.say(f"  {i}. {m['nombre']}{tag}", "blanco")
        if self.a.modelos:
            ids = [x.strip() for x in self.a.modelos.split(",")]
            elegidos = [m for m in lista if m["id"] in ids]
        else:
            r = c.preguntar("Modelos a probar ahora, separados por coma (Enter = ninguno, solo rehacer el informe):", "")
            nums = [int(x) for x in re.findall(r"\d+", r)]
            elegidos = list({lista[n - 1]["id"]: lista[n - 1] for n in nums if 1 <= n <= len(lista)}.values())
        if self.a.recorregir:
            self.recorregir(cat)
            elegidos = []
        if elegidos:
            c.liberar_orquestador("probar")
        for m in elegidos:
            self.probar(m, cat)
        self.informe(cat)
        if not c.Auto.activo:
            c.preguntar("Enter para cerrar", "")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--categoria", default="")
    p.add_argument("--modelos", default="", help="ids separados por coma")
    p.add_argument("--auto", action="store_true")
    p.add_argument("--recorregir", action="store_true", help="no correr modelos: volver a verificar lo ya guardado")
    a = p.parse_args()
    c.Auto.activo = a.auto
    Comparador(a).ejecutar()


if __name__ == "__main__":
    main()
