"""Nucleo de la herramienta de imagenes de Open WebUI (ComfyUI).
La herramienta pegada en Open WebUI es solo un envoltorio que carga este archivo, asi que los cambios
aqui se aplican sin volver a pegar nada. Guias de prompt por workflow: comfy-workflows\\<workflow>.md
"""

import asyncio
import base64
import copy
import json
import os
import random
import re
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode

import httpx


def _ruta_os(p):
    """Convierte rutas viejas con letra de disco ('D:\\IA\\...') de las valvulas en '/mnt/d/IA/...' (KLEM_DISCOS)."""
    if not isinstance(p, str):
        return p
    discos = {k.strip().upper(): v.strip() for k, _, v in
              (x.partition("=") for x in os.environ.get("KLEM_DISCOS", "D=/mnt/d").split(";") if "=" in x)}
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", p)
    if not m or m.group(1).upper() not in discos:
        return p
    return str(Path(discos[m.group(1).upper()]) / m.group(2).replace("\\", "/"))


class _Valvulas:
    def __init__(self, v):
        self._v = v

    def __getattr__(self, k):
        return _ruta_os(getattr(self._v, k))


class Nucleo:
    _ultimo_borrador = ""          # ruta FreeVideo/... del ultimo borrador hecho desde el chat

    def __init__(self, valves):
        self.valves = _Valvulas(valves)
        self._previo = None

    # ------------------------------------------------------------ workflows
    def _workflows(self) -> dict:
        carpeta = Path(self.valves.carpeta_workflows)
        return {f.stem: f for f in sorted(carpeta.glob("*.json")) if not f.stem.startswith("_")} if carpeta.is_dir() else {}

    @staticmethod
    def _es_formato_api(wf) -> bool:
        return isinstance(wf, dict) and bool(wf) and "nodes" not in wf and all(
            isinstance(v, dict) and "class_type" in v for v in wf.values())

    @staticmethod
    def _es_editor(wf: dict) -> bool:
        return any(n.get("class_type") == "LoadImage" for n in wf.values())

    def guia(self, nombre: str) -> dict:
        """Lee <workflow>.md: lineas 'clave: valor' arriba (prefijo, negativo, ancho, alto), luego --- y la guia libre."""
        f = Path(self.valves.carpeta_workflows) / f"{nombre}.md"
        res = {"prefijo": "", "negativo": "", "ancho": 0, "alto": 0, "texto": "", "familia": "", "loras": ""}
        if not f.is_file():
            return res
        try:
            t = f.read_text(encoding="utf-8-sig")
        except Exception:
            return res
        cab, sep, resto = t.partition("\n---")
        if not sep:
            cab, resto = "", t
        for linea in cab.splitlines():
            k, _, v = linea.partition(":")
            k = k.strip().lower()
            if k in ("prefijo", "negativo", "familia", "loras"):
                res[k] = v.strip()
            elif k in ("ancho", "alto"):
                try:
                    res[k] = int(v.strip())
                except ValueError:
                    pass
        res["texto"] = resto.strip()
        return res

    def _cargar(self, f: Path):
        try:
            wf = json.loads(f.read_text(encoding="utf-8-sig"))
        except Exception:
            return None
        return wf if self._es_formato_api(wf) else None

    def _elegir(self, nombre: str, editor: bool):
        """Devuelve (nombre, workflow) o (None, mensaje de error)."""
        wfs = self._workflows()
        if not wfs:
            return None, f"No hay workflows en {self.valves.carpeta_workflows}. Exporta uno desde ComfyUI con Export (API)."
        cargados = {k: self._cargar(f) for k, f in wfs.items()}
        malos = [k for k, wf in cargados.items() if wf is None]
        validos = {k: wf for k, wf in cargados.items() if wf is not None and self._es_editor(wf) == editor}
        if nombre:
            if nombre not in wfs:
                return None, f"No existe el workflow '{nombre}'. Disponibles: {', '.join(wfs)}"
            if cargados[nombre] is None:
                return None, f"{wfs[nombre].name} no esta en formato API. En ComfyUI usa Workflow -> Export (API)."
            if nombre not in validos:
                return None, (f"'{nombre}' es un workflow de {'generar' if editor else 'editar'}; "
                              f"usa {'generar_imagen' if editor else 'editar_imagen'}.")
            return nombre, validos[nombre]
        pref = self.valves.editor_por_defecto if editor else self.valves.workflow_por_defecto
        if pref in validos:
            return pref, validos[pref]
        if validos:
            k = next(iter(validos))
            return k, validos[k]
        extra = f" (sin formato API: {', '.join(malos)})" if malos else ""
        return None, f"No hay workflows de {'edicion (con Load Image)' if editor else 'generacion'}{extra}."

    @staticmethod
    def _preparar(wf: dict, prompt: str, ancho: int, alto: int, negativo_guia: str = "") -> dict:
        wf = copy.deepcopy(wf)
        CLAVES = ("text", "prompt", "positive_prompt", "text_g", "text_l", "string", "value")

        def campo_texto(nid, vistos=0):
            """Sigue el cable desde el sampler hasta el nodo que tiene el texto."""
            nodo = wf.get(str(nid))
            if not nodo or vistos > 6:
                return None
            ins = nodo.get("inputs", {})
            for k in CLAVES:
                if isinstance(ins.get(k), str):
                    return (str(nid), k)
            for k in CLAVES + ("conditioning", "positive"):
                if isinstance(ins.get(k), list):
                    return campo_texto(ins[k][0], vistos + 1)
            return None

        mejor, negativo = None, None
        for nodo in wf.values():
            ins = nodo.get("inputs", {})
            if mejor is None and isinstance(ins.get("positive"), list):
                mejor = campo_texto(ins["positive"][0])
                if isinstance(ins.get("negative"), list):
                    negativo = campo_texto(ins["negative"][0])
        if mejor is None:
            # respaldo: el texto mas largo, solo en campos de texto
            largo = -1
            for nid, nodo in wf.items():
                for k, v in nodo.get("inputs", {}).items():
                    if k in CLAVES and isinstance(v, str) and len(v) > largo:
                        mejor, largo = (nid, k), len(v)
        if mejor is None:
            raise ValueError("no encontre donde va el prompt en el workflow")
        if negativo and negativo != mejor and not wf[negativo[0]]["inputs"][negativo[1]].strip():
            wf[negativo[0]]["inputs"][negativo[1]] = negativo_guia or ("worst quality, low quality, bad anatomy, bad hands, "
                                                                       "extra fingers, blurry, jpeg artifacts, watermark, signature")
        wf[mejor[0]]["inputs"][mejor[1]] = prompt
        for nodo in wf.values():
            ins = nodo.get("inputs", {})
            for k in ("seed", "noise_seed"):
                if isinstance(ins.get(k), (int, float)):
                    ins[k] = random.randint(1, 2**48)
            if ("Latent" in nodo.get("class_type", "") or nodo.get("class_type") == "ModelSamplingFlux") \
                    and isinstance(ins.get("width"), int):
                ins["width"], ins["height"] = ancho, alto
        return wf

    # ------------------------------------------------------------ LoRAs
    @staticmethod
    def _familia(wf: dict, guia: dict) -> str:
        """qwen / sdxl / flux... segun la guia (familia:) o adivinando por los nodos del workflow."""
        if guia.get("familia"):
            return guia["familia"].strip().lower()
        txt = json.dumps(wf).lower()
        if "qwen" in txt:
            return "qwen"
        if "flux" in txt:
            return "flux"
        if any("Checkpoint" in n.get("class_type", "") for n in wf.values()):
            return "sdxl"
        return ""

    def _notas_loras(self) -> dict:
        """loras.md: una linea por LoRA -> 'archivo | base: qwen | fuerza: 0.8 | palabras: x, y | para: ...'"""
        f = Path(self.valves.carpeta_workflows) / "loras.md"
        notas = {}
        if not f.is_file():
            return notas
        for linea in f.read_text(encoding="utf-8-sig").splitlines():
            linea = linea.strip().lstrip("-* ").strip()
            if not linea or linea.startswith("#") or "|" not in linea:
                continue
            partes = [x.strip() for x in linea.split("|")]
            d = {"archivo": partes[0]}
            for x in partes[1:]:
                k, _, v = x.partition(":")
                d[k.strip().lower()] = v.strip()
            clave = (d.get("nombre") or Path(partes[0]).stem).strip().lower()   # nombre: permite 2+ usos del mismo archivo
            notas[clave] = d
        return notas

    async def _loras_instaladas(self) -> list[str]:
        comfy = self.valves.comfy_url.rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=15) as cli:
                r = await cli.get(comfy + "/models/loras")
                if r.status_code == 200 and isinstance(r.json(), list):
                    return r.json()
                r = await cli.get(comfy + "/object_info/LoraLoaderModelOnly")
                return r.json()["LoraLoaderModelOnly"]["input"]["required"]["lora_name"][0]
        except Exception:
            return []

    async def _resolver_loras(self, pedido: str, familia: str):
        """'pixel:0.8, otra' -> ([(archivo, fuerza, palabras)], error)."""
        pedido = (pedido or "").strip()
        if not pedido:
            return [], ""
        instaladas = await self._loras_instaladas()
        if not instaladas:
            return [], "No pude ver las LoRAs de ComfyUI (esta iniciado?) o no hay ninguna en models/loras."
        notas = self._notas_loras()
        res = []
        por_archivo = {Path(a).name.lower(): a for a in instaladas}
        for trozo in [t.strip() for t in pedido.split(",") if t.strip()]:
            nombre, _, fz = trozo.partition(":")
            n = nombre.strip().lower()
            nota = notas.get(n)
            if nota is None:     # coincidencia parcial con un nombre de loras.md
                nota = next((d for k, d in notas.items() if n in k), None)
            archivo = por_archivo.get(Path(nota["archivo"]).name.lower()) if nota else None
            if archivo is None:
                cand = [a for a in instaladas if Path(a).stem.lower() == n] or [a for a in instaladas if n in a.lower()]
                if not cand:
                    return [], (f"No hay una LoRA que coincida con '{nombre.strip()}'. Instaladas: {', '.join(instaladas)}"
                                + (f". Nombres en loras.md: {', '.join(notas)}" if notas else ""))
                archivo = cand[0]
                nota = nota or notas.get(Path(archivo).stem.lower(), {})
            base = (nota.get("base") or "").lower()
            if base and familia and base not in familia and familia not in base:
                return [], (f"La LoRA {archivo} es para {base} y este workflow es {familia}: no son compatibles. "
                            f"Usa un workflow {base} o una LoRA para {familia}.")
            try:
                fuerza = float(fz) if fz.strip() else float(nota.get("fuerza") or 0.8)
            except ValueError:
                fuerza = 0.8
            res.append((archivo, max(-2.0, min(2.0, fuerza)), nota.get("palabras", "")))
        return res, ""

    @staticmethod
    def _poner_loras(wf: dict, loras: list, con_clip: bool) -> dict:
        """Inserta nodos LoRA entre el modelo y los samplers (y el CLIP, en SDXL)."""
        if not loras:
            return wf
        wf = copy.deepcopy(wf)
        consumidores = [n for n in wf.values() if isinstance(n.get("inputs", {}).get("model"), list)
                        and any(x in n.get("class_type", "") for x in ("Sampler", "Guider", "ModelSampling", "Hires"))]
        if not consumidores:
            consumidores = [n for n in wf.values() if isinstance(n.get("inputs", {}).get("model"), list)]
        if not consumidores:
            raise ValueError("no encontre el modelo en el workflow para ponerle la LoRA")
        enlace_modelo = consumidores[0]["inputs"]["model"]
        clips = [n for n in wf.values() if isinstance(n.get("inputs", {}).get("clip"), list)
                 and "TextEncode" in n.get("class_type", "")]
        enlace_clip = clips[0]["inputs"]["clip"] if (con_clip and clips) else None
        siguiente = max(int(k) for k in wf if str(k).isdigit()) + 1 if any(str(k).isdigit() for k in wf) else 900
        m_actual, c_actual = enlace_modelo, enlace_clip
        for archivo, fuerza, _ in loras:
            nid = str(siguiente)
            siguiente += 1
            if c_actual is not None:
                wf[nid] = {"class_type": "LoraLoader", "inputs": {"model": m_actual, "clip": c_actual, "lora_name": archivo,
                                                                 "strength_model": fuerza, "strength_clip": fuerza}}
                m_actual, c_actual = [nid, 0], [nid, 1]
            else:
                wf[nid] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": m_actual, "lora_name": archivo,
                                                                          "strength_model": fuerza}}
                m_actual = [nid, 0]
        nuevos = {str(k) for k in range(siguiente - len(loras), siguiente)}
        for k, n in wf.items():
            if k in nuevos:
                continue
            ins = n.get("inputs", {})
            if ins.get("model") == enlace_modelo:
                ins["model"] = m_actual
            if enlace_clip is not None and ins.get("clip") == enlace_clip:
                ins["clip"] = c_actual
        return wf

    async def listar_loras(self) -> str:
        instaladas = await self._loras_instaladas()
        if not instaladas:
            return "No hay LoRAs instaladas en ComfyUI (carpeta models/loras) o ComfyUI no esta iniciado."
        notas = self._notas_loras()
        lin, usados = [], set()
        nombres = {Path(a).name.lower() for a in instaladas}
        for clave, d in notas.items():
            if Path(d["archivo"]).name.lower() in nombres:
                usados.add(Path(d["archivo"]).name.lower())
                extra = " | ".join(f"{k}: {v}" for k, v in d.items() if k not in ("archivo", "nombre") and v)
                lin.append(f"- {clave} ({Path(d['archivo']).stem}) | {extra}")
        for a in instaladas:
            if Path(a).name.lower() not in usados:
                lin.append(f"- {Path(a).stem} (sin notas en loras.md: base desconocida)")
        return ("LoRAs instaladas (usa el nombre en el parametro loras, ej 'nombre:0.8'; base = para que modelo sirve):\n"
                + "\n".join(lin))

    def _ruta_ultima(self) -> Path:
        return Path(self.valves.carpeta_workflows) / "_ultima_imagen.png"

    def _guardar_ultima(self, datos: bytes) -> None:
        try:
            self._ruta_ultima().write_bytes(datos)
        except Exception:
            pass

    @staticmethod
    def _ultimo_pedido_usuario(mensajes) -> str:
        for msg in reversed(mensajes or []):
            if msg.get("role") == "user":
                c = msg.get("content")
                if isinstance(c, list):
                    c = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
                return (c or "").strip()[:2000]
        return ""

    @staticmethod
    def _n_usuario(mensajes) -> int:
        return sum(1 for m in (mensajes or []) if m.get("role") == "user")

    def _leer_pedidos(self) -> dict:
        try:
            return json.loads((Path(self.valves.carpeta_workflows) / "_ultimo_pedido.json").read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _repetido(self, accion: str, mensajes, prompt: str) -> str | None:
        """Bloquea solo la repeticion accidental: mismo mensaje del usuario y mismo prompt recien hecho.
        Varias imagenes distintas para un mismo mensaje si se permiten (hasta maximo_por_mensaje)."""
        pedido = self._ultimo_pedido_usuario(mensajes)
        if not pedido:
            return None
        prev = self._leer_pedidos()
        if prev.get("pedido") != pedido or prev.get("n") != self._n_usuario(mensajes) or prev.get("accion") != accion:
            return None
        hechos = prev.get("hechos", [])
        p = (prompt or "").strip().lower()
        for h in hechos:
            if h.get("prompt") == p and time.time() - h.get("hora", 0) < 120:
                return ("TAREA YA COMPLETADA: esa misma imagen ya se genero y el usuario ya la tiene en el chat. "
                        "Si el usuario pidio varias, usa un prompt distinto para cada una; si no, responde con un comentario breve.")
        if len(hechos) >= max(1, int(self.valves.maximo_por_mensaje)):
            return (f"Ya se generaron {len(hechos)} imagenes para este mensaje (el maximo). "
                    "No llames mas herramientas de imagen; responde al usuario con un comentario breve.")
        return None

    def _anotar_pedido(self, accion: str, mensajes, prompt: str) -> None:
        pedido, n = self._ultimo_pedido_usuario(mensajes), self._n_usuario(mensajes)
        prev = self._leer_pedidos()
        if prev.get("pedido") == pedido and prev.get("n") == n and prev.get("accion") == accion:
            hechos = prev.get("hechos", [])
        else:
            hechos = []
        hechos.append({"prompt": (prompt or "").strip().lower(), "hora": time.time()})
        try:
            (Path(self.valves.carpeta_workflows) / "_ultimo_pedido.json").write_text(json.dumps(
                {"pedido": pedido, "n": n, "accion": accion, "hechos": hechos}), encoding="utf-8")
        except Exception:
            pass

    async def _aviso(self, emisor, texto: str, fin: bool = False):
        if emisor:
            await emisor({"type": "status", "data": {"description": texto, "done": fin}})

    # ------------------------------------------------------------ herramientas
    async def listar_workflows_de_imagen(self) -> str:
        """
        Lista los workflows de imagen disponibles, separados en los de generar y los de editar.
        """
        gen, edi, malos = [], [], []
        for k, f in self._workflows().items():
            wf = self._cargar(f)
            (malos if wf is None else edi if self._es_editor(wf) else gen).append(k)
        if not (gen or edi or malos):
            return f"No hay workflows en {self.valves.carpeta_workflows}"
        txt = f"Para generar: {', '.join(gen) or 'ninguno'}. Para editar: {', '.join(edi) or 'ninguno'}."
        if malos:
            txt += f" Sin formato API (no sirven): {', '.join(malos)}."
        pred_g = self.valves.workflow_por_defecto if self.valves.workflow_por_defecto in gen else (gen[0] if gen else "")
        pred_e = self.valves.editor_por_defecto if self.valves.editor_por_defecto in edi else (edi[0] if edi else "")
        txt += f"\nPredeterminados: generar = {pred_g or '-'}, editar = {pred_e or '-'}."
        for k in gen + edi:
            g = self.guia(k)
            if g["texto"]:
                fam = self._familia(self._cargar(self._workflows()[k]) or {}, g)
                txt += f"\n\n## Guia de prompt para {k}" + (f" (modelo base: {fam})" if fam else "") + f"\n{g['texto']}"
                if g["prefijo"]:
                    txt += f"\n(La herramienta agrega sola al inicio: {g['prefijo']})"
        if (Path(self.valves.carpeta_workflows) / "loras.md").is_file():
            txt += "\n\nHay LoRAs disponibles: listar_loras las muestra (solo sirven con workflows de su mismo modelo base)."
        return txt

    async def generar_imagen(self, prompt: str, workflow: str = "", ancho: int = 1024, alto: int = 1024,
                             __messages__=None, __event_emitter__=None, loras: str = "", cantidad: int = 1,
                             prompts: list | None = None) -> str:
        """
        Genera una imagen nueva con ComfyUI. Escribe el prompt en ingles, detallado (sujeto, entorno, luz, estilo, camara).
        :param prompt: descripcion detallada de la imagen, en ingles
        :param workflow: nombre del workflow de generacion (vacio = el predeterminado); ver listar_workflows_de_imagen
        :param ancho: ancho en pixeles (multiplo de 64, por defecto 1024)
        :param alto: alto en pixeles (multiplo de 64, por defecto 1024)
        :param cantidad: cuantas imagenes con este prompt (cada una con otra semilla), todas de una vez
        """
        # varias de una vez: van todas juntas a la cola de ComfyUI y la tarjeta se libera una sola vez
        lista = [str(p) for p in (prompts or []) if str(p).strip()] or \
            [prompt] * max(1, min(int(cantidad or 1), int(getattr(self.valves, "maximo_por_pedido", 50))))
        rep = self._repetido("generar", __messages__, lista[0])
        if rep:
            return rep
        nombre, base = self._elegir(workflow, editor=False)
        if nombre is None:
            return base
        g = self.guia(nombre)
        ancho = int(ancho or 0) or g["ancho"] or 1024
        alto = int(alto or 0) or g["alto"] or 1024
        ancho = max(256, min(2048, ancho // 16 * 16))
        alto = max(256, min(2048, alto // 16 * 16))
        familia = self._familia(base, g)
        loras_ok, err = await self._resolver_loras(loras or g["loras"], familia)
        if err:
            return err

        def completar(prompt: str) -> str:
            if g["prefijo"]:
                primera = g["prefijo"].split(",")[0].strip().lower()
                if primera and primera not in prompt.lower():
                    prompt = g["prefijo"].rstrip(", ") + ", " + prompt
            for _, _, palabras in loras_ok:
                clave = [x.strip().lower() for x in palabras.split(",") if x.strip()][:2]
                if clave and not all(x in prompt.lower() for x in clave):
                    prompt = palabras.strip().rstrip(",") + ", " + prompt
            return prompt
        lista = [completar(p) for p in lista]
        try:          # _preparar pone una semilla nueva en cada uno: con el mismo prompt salen imagenes distintas
            wfs = [self._poner_loras(self._preparar(base, p, ancho, alto, g["negativo"]), loras_ok, con_clip=familia == "sdxl")
                   for p in lista]
        except ValueError as e:
            return f"Workflow {nombre}: {e}"
        detalle = f"{ancho}x{alto}" + (", LoRA " + " + ".join(f"{Path(a).stem} {f:g}" for a, f, _ in loras_ok) if loras_ok else "")
        res = await self._ejecutar(wfs if len(wfs) > 1 else wfs[0], nombre, detalle, __event_emitter__)
        if res.startswith("TAREA COMPLETADA"):
            self._anotar_pedido("generar", __messages__, lista[0])
        return res

    async def editar_imagen(self, instruccion: str, workflow: str = "", __messages__=None,
                            __event_emitter__=None, loras: str = "") -> str:
        """
        Edita una imagen con ComfyUI: la ultima que el usuario subio al chat o, si no hay, la ultima generada.
        Escribe la instruccion en ingles y concreta: que cambiar y que debe quedar igual.
        :param instruccion: que cambiar, en ingles (ej: "change the jacket to red, keep everything else the same")
        :param workflow: nombre del workflow de edicion (vacio = el predeterminado)
        """
        rep = self._repetido("editar", __messages__, instruccion)
        if rep:
            return rep
        nombre, base = self._elegir(workflow, editor=True)
        if nombre is None:
            return base
        comfy = self.valves.comfy_url.rstrip("/")
        await self._aviso(__event_emitter__, "Buscando la imagen a editar...")
        datos = await self._ultima_imagen(__messages__ or [])
        if not datos:
            await self._aviso(__event_emitter__, "No encontre una imagen", True)
            return "No encontre ninguna imagen en el chat. Pidele al usuario que suba la imagen a editar."
        g = self.guia(nombre)
        familia = self._familia(base, g)
        lista, err = await self._resolver_loras(loras or g["loras"], familia)
        if err:
            return err
        try:
            wf = self._preparar(base, instruccion, 1024, 1024, g["negativo"])
            wf = self._poner_loras(wf, lista, con_clip=familia == "sdxl")
        except ValueError as e:
            return f"Workflow {nombre}: {e}"
        try:
            async with httpx.AsyncClient(timeout=60) as cli:
                r = await cli.post(comfy + "/upload/image",
                                   files={"image": (f"editar_{uuid.uuid4().hex[:8]}.png", datos, "image/png")},
                                   data={"overwrite": "true", "type": "input"})
            r.raise_for_status()
            sub = r.json()
            nombre_img = (sub["subfolder"] + "/" if sub.get("subfolder") else "") + sub["name"]
        except Exception as e:
            await self._aviso(__event_emitter__, "No pude subir la imagen a ComfyUI", True)
            return f"No pude subir la imagen a ComfyUI ({comfy}): {e}. Inicia ComfyUI desde el panel del orquestador."
        for nodo in wf.values():
            if nodo.get("class_type") == "LoadImage":
                nodo["inputs"]["image"] = nombre_img
                break
        res = await self._ejecutar(wf, nombre, "edicion", __event_emitter__)
        if res.startswith("TAREA COMPLETADA"):
            self._anotar_pedido("editar", __messages__, instruccion)
        return res

    # ------------------------------------------------------------ sprites para juegos
    FONDO_VERDE = ("isolated on a perfectly flat solid pure green background (#00FF00), no shadow, no floor, no ground, "
                   "nothing else in the image, clean sharp edges")

    @staticmethod
    def _quitar_verde(datos: bytes, tamano: int, pixel: bool, anclar_abajo: bool) -> bytes:
        """Fondo verde -> transparente (con bordes suaves y sin halo verde), recorta y ajusta al tamano pedido."""
        from io import BytesIO
        import numpy as np
        from PIL import Image
        im = Image.open(BytesIO(datos)).convert("RGB")
        a = np.asarray(im).astype(np.int16)
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        exceso = g - np.maximum(r, b)                       # cuanto "mas verde" que el resto es cada pixel
        alfa = np.clip(255 - (exceso - 25) * 6, 0, 255)     # >67 de exceso: transparente; <25: opaco
        alfa[(g < 90) | (exceso < 25)] = 255
        borde = (alfa < 255) & (alfa > 0)
        g2 = np.where(borde | (exceso > 0), np.minimum(g, np.maximum(r, b) + 8), g)   # quita el reflejo verde
        rgba = np.dstack([r, g2, b, alfa]).clip(0, 255).astype(np.uint8)
        out = Image.fromarray(rgba, "RGBA")
        caja = out.getchannel("A").point(lambda v: 255 if v > 20 else 0).getbbox()
        if caja:
            out = out.crop(caja)
        if pixel:
            lado = max(out.size)
            esc = tamano / lado
            out = out.resize((max(1, round(out.width * esc)), max(1, round(out.height * esc))), Image.BOX)
            al = out.getchannel("A").point(lambda v: 255 if v > 110 else 0)
            rgb = out.convert("RGB").quantize(colors=32, method=Image.Quantize.MEDIANCUT).convert("RGB")
            out = rgb.convert("RGBA")
            out.putalpha(al)
        else:
            out.thumbnail((tamano, tamano), Image.LANCZOS)
        lienzo = Image.new("RGBA", (tamano, tamano), (0, 0, 0, 0))
        x = (tamano - out.width) // 2
        y = tamano - out.height if anclar_abajo else (tamano - out.height) // 2
        lienzo.paste(out, (x, y), out)
        buf = BytesIO()
        lienzo.save(buf, "PNG")
        return buf.getvalue()

    async def _bytes_ultimo(self) -> bytes | None:
        im = (getattr(self, "ultimos", None) or [None])[0]
        if not im:
            return None
        q = urlencode({"filename": im["filename"], "subfolder": im.get("subfolder", ""), "type": im.get("type", "output")})
        try:
            async with httpx.AsyncClient(timeout=60) as cli:
                r = await cli.get(self.valves.comfy_url.rstrip("/") + f"/view?{q}")
            return r.content if r.status_code == 200 else None
        except Exception:
            return None

    async def crear_sprites(self, descripcion: str, carpeta_proyecto: str, nombre: str, poses: str = "idle",
                            tipo: str = "personaje", estilo: str = "", tamano: int = 128, pixel_art: bool = False,
                            __event_emitter__=None) -> str:
        from io import BytesIO
        from PIL import Image
        raiz = Path(_ruta_os(carpeta_proyecto or ""))
        proyecto = next((d for d in [raiz, *raiz.parents] if (d / "project.godot").exists()), None) if raiz.exists() else None
        if not proyecto:
            return f"No encontre un proyecto de Godot (project.godot) en {carpeta_proyecto}. Crea el proyecto primero."
        nombre = re.sub(r"[^\w\-]", "_", (nombre or "sprite").strip().lower())[:40] or "sprite"
        lista = [re.sub(r"[^\w\-]", "_", p.strip().lower()) for p in re.split(r"[,|;]", poses or "idle") if p.strip()][:8] or ["idle"]
        tamano = max(16, min(1024, int(tamano or 128)))
        es_personaje = (tipo or "personaje").lower().startswith(("pers", "char", "enem"))
        wfs = list(self._workflows().keys())
        anime = pixel_art or any(w in (estilo or "").lower() for w in ("anime", "pixel", "cartoon", "chibi", "2d"))
        wf = next((w for w in wfs if "wai" in w.lower()), "") if anime else ""
        carpeta = proyecto / "assets" / "sprites" / nombre
        carpeta.mkdir(parents=True, exist_ok=True)
        estilo_txt = (estilo + ", " if estilo else "") + ("pixel art style, 16-bit video game sprite, " if pixel_art else "2D video game sprite, ")
        if es_personaje:
            base_txt = f"{estilo_txt}{descripcion}, single character, full body visible from head to feet, side view facing right"
        elif (tipo or "").lower().startswith(("fond", "back")):
            base_txt = f"{estilo_txt}{descripcion}, side-scrolling game background, wide landscape, no characters"
        else:
            base_txt = f"{estilo_txt}{descripcion}, single object, centered, whole object visible"
        es_fondo = (tipo or "").lower().startswith(("fond", "back"))
        hechos, errores = [], []
        base_bytes = None
        for i, pose in enumerate(lista if not es_fondo else ["fondo"]):
            await self._aviso(__event_emitter__, f"Sprite {nombre}: {pose} ({i + 1}/{len(lista)})...")
            if i == 0:
                prompt = base_txt + ("" if es_fondo else f", {pose.replace('_', ' ')} pose, " + self.FONDO_VERDE)
                res = await self.generar_imagen(prompt, wf, 1024, 576 if es_fondo else 1024, None, __event_emitter__)
            else:
                self._guardar_ultima(base_bytes)                 # editar SIEMPRE desde la primera pose (mismo personaje)
                instr = (f"Same character with exactly the same design, outfit, colors and proportions, now in a "
                         f"{pose.replace('_', ' ')} pose, full body, side view facing right. Keep the perfectly flat solid "
                         "pure green (#00FF00) background, no shadow.")
                res = await self.editar_imagen(instr, "", None, __event_emitter__)
            if not res.startswith("TAREA COMPLETADA"):
                errores.append(f"{pose}: {res[:150]}")
                if i == 0:
                    break
                continue
            datos = await self._bytes_ultimo()
            if not datos:
                errores.append(f"{pose}: no pude bajar la imagen")
                continue
            if i == 0:
                base_bytes = datos
            if es_fondo:
                im = Image.open(BytesIO(datos)).convert("RGB")
                buf = BytesIO()
                im.save(buf, "PNG")
                png = buf.getvalue()
            else:
                png = self._quitar_verde(datos, tamano, bool(pixel_art), es_personaje)
            (carpeta / f"{pose}.png").write_bytes(png)
            hechos.append(pose)
        if not hechos:
            return "No pude crear el sprite: " + "; ".join(errores)
        rel = carpeta.relative_to(proyecto).as_posix()
        extra = ""
        if not es_fondo:
            ims = [Image.open(carpeta / f"{p}.png") for p in hechos]
            hoja = Image.new("RGBA", (tamano * len(ims), tamano), (0, 0, 0, 0))
            for k, im in enumerate(ims):
                hoja.paste(im, (k * tamano, 0))
            hoja.save(carpeta / f"{nombre}_hoja.png")
            ext = "\n".join(f'[ext_resource type="Texture2D" path="res://{rel}/{p}.png" id="{k + 1}_{p}"]'
                            for k, p in enumerate(hechos))
            anims = ", ".join('{\n"frames": [{\n"duration": 1.0,\n"texture": ExtResource("%d_%s")\n}],\n"loop": true,\n'
                              '"name": &"%s",\n"speed": 5.0\n}' % (k + 1, p, p) for k, p in enumerate(hechos))
            tres = (f'[gd_resource type="SpriteFrames" load_steps={len(hechos) + 1} format=3]\n\n{ext}\n\n'
                    f'[resource]\nanimations = [{anims}]\n')
            (carpeta / f"{nombre}_frames.tres").write_text(tres, encoding="utf-8")
            extra = (f"\n- res://{rel}/{nombre}_frames.tres (SpriteFrames: asignalo a un AnimatedSprite2D y usa "
                     f"play(\"{hechos[0]}\"))\n- res://{rel}/{nombre}_hoja.png (todas las poses en una fila de {tamano}px)")
            if pixel_art:
                extra += "\nPixel art: en el Sprite pon texture_filter = Nearest para que no se vea borroso."
        await self._aviso(__event_emitter__, f"Sprites listos en {rel}", True)
        return (f"TAREA COMPLETADA: sprites de '{nombre}' guardados en el proyecto (fondo transparente, {tamano}px):\n"
                + "\n".join(f"- res://{rel}/{p}.png" for p in hechos) + extra
                + (f"\nNo salieron: {'; '.join(errores)}" if errores else "")
                + "\nGodot los importa solo al abrir el proyecto. Responde con un resumen breve y como usarlos.")

    # ------------------------------------------------------------ video y musica
    NEG_WAN = ("色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，低质量，JPEG压缩残留，丑陋的，"
               "残缺的，多余的手指，画得不好的手部，画得不好的脸部，畸形的，毁容的，形态畸形的肢体，手指融合，静止不动的画面，杂乱的背景，三条腿，"
               "背景人很多，倒着走")
    CALIDADES_VIDEO = {"rapida": (832, 480), "media": (960, 544), "alta": (1280, 704)}

    async def _mostrar_medios(self, medios, nombre, detalle, segundos, emisor, base: str = "") -> str:
        comfy = (base or self.valves.comfy_url).rstrip("/")
        html = ""
        async with httpx.AsyncClient(timeout=120) as cli:
            for im in medios:
                q = urlencode({"filename": im["filename"], "subfolder": im.get("subfolder", ""), "type": im.get("type", "output")})
                enlace = f"{comfy}{im['url']}" if im.get("url") else f"{comfy}/view?{q}"
                try:
                    r = await cli.get(enlace)
                    datos = r.content if r.status_code == 200 else b""
                except Exception:
                    datos = b""
                ext = im["filename"].rsplit(".", 1)[-1].lower()
                es_video = ext in ("mp4", "webm")
                tipo = {"mp4": "video/mp4", "webm": "video/webm", "mp3": "audio/mpeg", "flac": "audio/flac",
                        "wav": "audio/wav", "ogg": "audio/ogg"}.get(ext, "application/octet-stream")
                src = f"data:{tipo};base64," + base64.b64encode(datos).decode() if datos else enlace
                etiqueta = "video" if es_video else "audio"
                attrs = 'loop playsinline style="max-width:100%;border-radius:10px"' if es_video else 'style="width:100%"'
                archivo = im["filename"]
                html += (f'<{etiqueta} controls {attrs} src="{src}"></{etiqueta}><br>'
                         f'<a href="{enlace}" download="{archivo}">Descargar {archivo}</a><br>')
        if emisor:
            pagina = ('<html><body style="margin:0;background:transparent;font-family:sans-serif;color:#ccc">'
                      + html + "</body></html>")
            try:
                await emisor({"type": "embeds", "data": {"embeds": [pagina]}})
            except Exception:
                pass
        await self._aviso(emisor, f"Listo en {segundos} s", True)
        cual = "el video" if any(m["filename"].lower().endswith((".mp4", ".webm")) for m in medios) else "el audio"
        return (f"TAREA COMPLETADA: {cual} ya esta en el chat con su reproductor ({nombre}, {detalle}, {segundos} s). "
                "No vuelvas a llamar a la herramienta para este pedido. Responde con un comentario breve.")

    async def _modelos_comfy(self, carpeta: str) -> list[str]:
        try:
            async with httpx.AsyncClient(timeout=15) as cli:
                r = await cli.get(self.valves.comfy_url.rstrip("/") + f"/models/{carpeta}")
                return r.json() if r.status_code == 200 else []
        except Exception:
            return []

    def _grafo_wan(self, prompt: str, ancho: int, alto: int, cuadros: int, imagen: str | None,
                   lora_turbo: str | None = None, escalador: str | None = None) -> dict:
        g = {
            # fp8 "rapido": el modelo pasa de ~10 GB a ~5 GB y cabe entero en la tarjeta (antes se repartia con la RAM)
            "37": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.2_ti2v_5B_fp16.safetensors", "weight_dtype": "fp8_e4m3fn_fast"}},
            "38": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan", "device": "default"}},
            "39": {"class_type": "VAELoader", "inputs": {"vae_name": "wan2.2_vae.safetensors"}},
            "48": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["37", 0], "shift": 8}},
            "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["38", 0]}},
            "7": {"class_type": "CLIPTextEncode", "inputs": {"text": self.NEG_WAN, "clip": ["38", 0]}},
            "55": {"class_type": "Wan22ImageToVideoLatent", "inputs": {"vae": ["39", 0], "width": ancho, "height": alto,
                                                                       "length": cuadros, "batch_size": 1}},
            "3": {"class_type": "KSampler", "inputs": {"model": ["48", 0], "positive": ["6", 0], "negative": ["7", 0],
                                                       "latent_image": ["55", 0], "seed": random.randint(1, 2**48),
                                                       "steps": 20, "cfg": 5, "sampler_name": "uni_pc", "scheduler": "simple", "denoise": 1}},
            # decodificar por partes: evita el pico de VRAM y los "cuelgues" largos de la tarjeta (pantalla negra / TDR)
            "8": {"class_type": "VAEDecodeTiled", "inputs": {"samples": ["3", 0], "vae": ["39", 0], "tile_size": 512,
                                                             "overlap": 64, "temporal_size": 32, "temporal_overlap": 8}},
            "57": {"class_type": "CreateVideo", "inputs": {"images": ["8", 0], "fps": 24}},
            "58": {"class_type": "SaveVideo", "inputs": {"video": ["57", 0], "filename_prefix": "video/Klem", "format": "auto", "codec": "auto"}},
        }
        if imagen:
            g["56"] = {"class_type": "LoadImage", "inputs": {"image": imagen}}
            g["55"]["inputs"]["start_image"] = ["56", 0]
        if lora_turbo:          # Turbo: 4 pasos sin CFG (unas 10 veces menos trabajo que 20 pasos con CFG 5)
            g["60"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["37", 0], "lora_name": lora_turbo, "strength_model": 1.0}}
            g["48"]["inputs"]["model"] = ["60", 0]
            g["3"]["inputs"].update(steps=4, cfg=1, sampler_name="euler", scheduler="simple")
        if escalador:           # generar chico y agrandar cada cuadro con un modelo de escalado (x2)
            g["61"] = {"class_type": "UpscaleModelLoader", "inputs": {"model_name": escalador}}
            g["62"] = {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["61", 0], "image": ["8", 0]}}
            g["57"]["inputs"]["images"] = ["62", 0]
        return g

    async def generar_video(self, prompt: str, segundos: int = 5, calidad: str = "rapida", desde_imagen: bool = False,
                            __messages__=None, __event_emitter__=None, turbo: bool = True, escalar: bool = False,
                            imagen_subida: str = "", orientacion: str = "", motor: str = "wan", escenas: str = "",
                            voz_personajes: str = "", narracion: str = "", voz_narrador: str = "",
                            borrador: bool = False, remasterizar: str = "") -> str:
        if remasterizar:
            motor = "h3"
        else:
            rep = self._repetido("video", __messages__, prompt)
            if rep:
                return rep
        if (motor or "").lower() in ("h3", "minimax") and not imagen_subida:
            orq = self.valves.orquestador_url.rstrip("/")
            try:
                async with httpx.AsyncClient(timeout=10) as cli:
                    disp = (await cli.get(orq + "/api/h3/disponible")).json()
            except Exception:
                disp = {}
            if remasterizar and not disp.get("instalado"):
                return "Para remasterizar hace falta MiniMax H3 (FreeVideo), y no esta instalado."
            if disp.get("instalado"):
                res = await self._video_h3(prompt, segundos, calidad, desde_imagen, __messages__, __event_emitter__, orientacion,
                                           escenas, voz_personajes, narracion, voz_narrador, borrador, remasterizar)
                if res.startswith("TAREA COMPLETADA") and not remasterizar:
                    self._anotar_pedido("video", __messages__, prompt)
                return res
        ancho, alto = self.CALIDADES_VIDEO.get((calidad or "rapida").lower(), self.CALIDADES_VIDEO["rapida"])
        cuadros = max(1, min(121, int(segundos or 5) * 24 // 4 * 4 + 1))
        nombre_img = imagen_subida or None          # ya subida a ComfyUI (pestana Estudio)
        if desde_imagen and not nombre_img:
            datos = await self._ultima_imagen(__messages__ or [])
            if not datos:
                return "No encontre una imagen para animar. Pidele al usuario que suba una o genera una primero."
            try:
                async with httpx.AsyncClient(timeout=60) as cli:
                    r = await cli.post(self.valves.comfy_url.rstrip("/") + "/upload/image",
                                       files={"image": (f"video_{uuid.uuid4().hex[:8]}.png", datos, "image/png")},
                                       data={"overwrite": "true", "type": "input"})
                r.raise_for_status()
                sub = r.json()
                nombre_img = (sub["subfolder"] + "/" if sub.get("subfolder") else "") + sub["name"]
            except Exception as e:
                return f"No pude subir la imagen a ComfyUI: {e}"
            try:                                     # misma orientacion que la imagen (si no, se deforma)
                from io import BytesIO
                from PIL import Image
                w, h = Image.open(BytesIO(datos)).size
                orientacion = "vertical" if h > w * 1.1 else "cuadrada" if h > w * 0.9 else "horizontal"
            except Exception:
                pass
        if orientacion == "vertical":
            ancho, alto = alto, ancho
        elif orientacion == "cuadrada":
            ancho = alto = max(32, (ancho + alto) // 2 // 32 * 32)
        lora = None
        if turbo:
            lora = next((x for x in await self._modelos_comfy("loras") if "ti2v_5b_turbo" in x.lower()), None)
        esc = None
        if escalar:
            ups = await self._modelos_comfy("upscale_models")
            esc = next((x for x in ups if "x2" in x.lower() or "2x" in x.lower()), ups[0] if ups else None)
            if not esc:
                return "No hay modelo de escalado instalado (carpeta upscale_models). Genera sin escalar o instala uno."
        self._minutos_extra = 45
        extra = (", turbo 4 pasos" if lora else "") + (f", escalado x2 ({esc})" if esc else "")
        res = await self._ejecutar(self._grafo_wan(prompt, ancho, alto, cuadros, nombre_img, lora, esc), "Wan 2.2 5B",
                                   f"{ancho}x{alto}, {cuadros} cuadros{', desde imagen' if nombre_img else ''}{extra}", __event_emitter__)
        if res.startswith("TAREA COMPLETADA"):
            self._anotar_pedido("video", __messages__, prompt)
        return res

    async def _video_h3(self, prompt, segundos, calidad, desde_imagen, mensajes, emisor, orientacion="", escenas="",
                        voz_personajes="", narracion="", voz_narrador="", borrador=False, remasterizar="") -> str:
        """Video con MiniMax H3 (FreeVideo) a traves del orquestador, que maneja la tarjeta y la RAM.
        borrador=True: solo la primera pasada (rapida, baja resolucion). remasterizar='FreeVideo/...': segunda pasada de ese borrador."""
        from urllib.parse import parse_qsl, urlsplit
        orq = self.valves.orquestador_url.rstrip("/")
        img = b""
        if desde_imagen:
            img = await self._ultima_imagen(mensajes or [])
            if not img:
                return "No encontre una imagen para animar. Pidele al usuario que suba una o genera una primero."
        cal = (calidad or "normal").lower()
        cuerpo = {"motor": "h3", "prompt": prompt, "segundos": segundos,
                  "calidad": cal if cal in ("rapida", "normal", "alta") else "normal", "orientacion": orientacion or "",
                  "escenas": escenas or "", "voz_personajes": voz_personajes or "", "narracion": narracion or "",
                  "voz_narrador": voz_narrador or "", "borrador": bool(borrador and not remasterizar),
                  "remasterizar": remasterizar or ""}
        if remasterizar:
            cuerpo["titulo"] = remasterizar.split("/")[-1]
            img = b""
        if img:
            cuerpo["imagen_b64"] = base64.b64encode(img).decode()
        t0 = time.monotonic()
        largo = float(segundos or 5) > 15
        if remasterizar:
            await self._aviso(emisor, "Remasterizando el borrador (segunda pasada, unos 6-9 minutos)...")
        elif borrador:
            await self._aviso(emisor, "Haciendo un borrador rapido (unos 4 minutos)...")
        else:
          await self._aviso(emisor, "Preparando MiniMax H3" + (" para un video largo (se hace por partes; puede tardar "
                                                             "mucho)..." if largo else " (el primer video tarda mas)..."))
        t = {}
        async with httpx.AsyncClient(timeout=60) as cli:
            try:
                r = await cli.post(orq + "/api/estudio/video", json=cuerpo)
                r.raise_for_status()
                tid = r.json()["trabajo"]["id"]
            except Exception as e:
                await self._aviso(emisor, "No pude pedir el video", True)
                return f"No pude pedir el video al orquestador: {e}"
            fin, ultimo, visto = time.monotonic() + (8 * 3600 if largo else 50 * 60), "", 0.0
            while time.monotonic() < fin:
                await asyncio.sleep(4)
                try:
                    t = (await cli.get(f"{orq}/api/estudio/trabajo/{tid}")).json()
                except Exception:
                    continue
                etapa = re.sub(r"\d+", "", t.get("mensaje") or "")
                if t.get("mensaje") and (etapa != ultimo or time.monotonic() - visto > 30):
                    ultimo, visto = etapa, time.monotonic()
                    await self._aviso(emisor, ultimo)
                if t.get("estado") in ("listo", "error"):
                    break
        if t.get("estado") != "listo" or not t.get("archivos"):
            await self._aviso(emisor, "El video fallo", True)
            return f"No se pudo generar el video con MiniMax H3: {t.get('mensaje') or 'se acabo el tiempo'}"
        a = t["archivos"][0]
        q = dict(parse_qsl(urlsplit(a["url"]).query))
        medio = {"filename": q.get("filename", a["nombre"]), "subfolder": q.get("subfolder", ""), "type": q.get("type", "output")}
        self.ultimos = [medio]
        nombre = "MiniMax H3" + (" (borrador)" if borrador and not remasterizar else " (remasterizado)" if remasterizar else "")
        res = await self._mostrar_medios([medio], nombre, t.get("mensaje", ""), int(time.monotonic() - t0), emisor,
                                         base=orq + "/h3")
        ruta = a.get("remaster") or ""
        if borrador and not remasterizar and ruta:
            Nucleo._ultimo_borrador = ruta
            res += (f"\n\nES UN BORRADOR (baja resolucion). Dile al usuario que si le gusta puede pedir que lo remasterices; "
                    f"para eso usa remasterizar_video con borrador=\"{ruta}\".")
        elif remasterizar:
            res += ("\n\nSi el usuario quiere aun mas nitidez o mas resolucion, la herramienta Medios tiene mejorar_video "
                    "(archivo='ultimo_generado'); tarda varios minutos.")
        return res

    async def remasterizar_video(self, borrador: str = "", __event_emitter__=None) -> str:
        ruta = (borrador or Nucleo._ultimo_borrador or "").strip().replace("\\", "/")
        if not ruta:
            return ("No se que borrador remasterizar. Pidele al usuario que haga primero un borrador "
                    "(generar_video con borrador=true) o que lo remasterice desde la Galeria del panel.")
        if ".." in ruta or not ruta.startswith("FreeVideo/"):
            return "Esa ruta no es un borrador de FreeVideo (debe empezar con FreeVideo/)."
        return await self.generar_video("", 5, "normal", False, None, __event_emitter__, True, False, "", "", "h3",
                                        remasterizar=ruta)

    async def listar_voces(self) -> str:
        orq = self.valves.orquestador_url.rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=15) as cli:
                v = (await cli.get(orq + "/api/voz/voces")).json()
        except Exception as e:
            return f"No pude leer las voces: {e}"
        if not v.get("instalada"):
            return "La voz no esta instalada. Dile al usuario que corra 'bash linux/instalar-multimedia.sh voz' en la carpeta Klem Orchestrator."
        lineas = []
        for p in v["propias"]:
            d = p.get("descripcion") or ""
            lineas.append(f"- {p['nombre']} ({d if d and d != 'clonada' else 'clonada'})")
        return ("Voces del usuario (clonadas o creadas):\n" + ("\n".join(lineas) or "- (ninguna todavia)") +
                "\n\nPredefinidas (aceptan 'estilo' con el tono, ej 'alegre, ritmo rapido'): " + ", ".join(v["predefinidas"]) +
                "\n\nTambien: voz='descrita' con 'estilo' describiendo la voz (ej 'mujer joven, voz suave y dulce').")

    async def generar_voz(self, texto: str, voz: str = "", idioma: str = "es", estilo: str = "",
                          __event_emitter__=None) -> str:
        orq = self.valves.orquestador_url.rstrip("/")
        t0, t = time.monotonic(), {}
        await self._aviso(__event_emitter__, "Preparando la voz...")
        async with httpx.AsyncClient(timeout=60) as cli:
            try:
                r = await cli.post(orq + "/api/estudio/voz", json={"texto": texto, "voz": voz, "idioma": idioma, "estilo": estilo})
                r.raise_for_status()
                tid = r.json()["trabajo"]["id"]
            except Exception as e:
                await self._aviso(__event_emitter__, "No pude pedir la voz", True)
                return f"No pude pedir la voz al orquestador: {e}"
            fin, ultimo, visto = time.monotonic() + 40 * 60, "", 0.0
            while time.monotonic() < fin:
                await asyncio.sleep(2)
                try:
                    t = (await cli.get(f"{orq}/api/estudio/trabajo/{tid}")).json()
                except Exception:
                    continue
                etapa = re.sub(r"\d+", "", t.get("mensaje") or "")
                if t.get("mensaje") and (etapa != ultimo or time.monotonic() - visto > 30):
                    ultimo, visto = etapa, time.monotonic()
                    await self._aviso(__event_emitter__, ultimo)
                if t.get("estado") in ("listo", "error"):
                    break
        if t.get("estado") != "listo" or not t.get("archivos"):
            await self._aviso(__event_emitter__, "La voz fallo", True)
            return f"No se pudo generar la voz: {t.get('mensaje') or 'se acabo el tiempo'}"
        a = t["archivos"][0]
        medio = {"filename": a["nombre"], "url": a["url"]}
        self.ultimos = [medio]
        return await self._mostrar_medios([medio], f"voz {voz or 'predefinida'}", t.get("mensaje", ""),
                                          int(time.monotonic() - t0), __event_emitter__, base=orq)

    def _grafo_musica(self, estilo: str, letra: str, segundos: float, idioma: str, bpm: int, tonalidad: str) -> dict:
        semilla = random.randint(1, 2**31)
        return {
            "97": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "ace_step_1.5_turbo_aio.safetensors"}},
            "94": {"class_type": "TextEncodeAceStepAudio1.5", "inputs": {
                "clip": ["97", 1], "tags": estilo, "lyrics": letra or "[Instrumental]", "seed": semilla, "bpm": int(bpm),
                "duration": float(segundos), "timesignature": "4", "language": idioma or "es", "keyscale": tonalidad,
                "generate_audio_codes": True, "cfg_scale": 2.0, "temperature": 0.85, "top_p": 0.9, "top_k": 0, "min_p": 0.0}},
            "78": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["97", 0], "shift": 3}},
            "47": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["94", 0]}},
            "98": {"class_type": "EmptyAceStep1.5LatentAudio", "inputs": {"seconds": float(segundos), "batch_size": 1}},
            "3": {"class_type": "KSampler", "inputs": {"model": ["78", 0], "positive": ["94", 0], "negative": ["47", 0],
                                                       "latent_image": ["98", 0], "seed": semilla, "steps": 8, "cfg": 1,
                                                       "sampler_name": "euler", "scheduler": "simple", "denoise": 1}},
            "18": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["3", 0], "vae": ["97", 2]}},
            "106": {"class_type": "SaveAudioMP3", "inputs": {"audio": ["18", 0], "filename_prefix": "audio/Klem", "quality": "V0"}},
        }

    async def generar_musica(self, estilo: str, letra: str = "", segundos: int = 60, idioma: str = "es", bpm: int = 120,
                             tonalidad: str = "C major", __messages__=None, __event_emitter__=None) -> str:
        rep = self._repetido("musica", __messages__, estilo + letra)
        if rep:
            return rep
        segundos = max(5, min(300, int(segundos or 60)))
        self._minutos_extra = 20
        res = await self._ejecutar(self._grafo_musica(estilo, letra, segundos, idioma, bpm, tonalidad), "ACE-Step 1.5",
                                   f"{segundos} s, {bpm} bpm, {tonalidad}", __event_emitter__)
        if res.startswith("TAREA COMPLETADA"):
            self._anotar_pedido("musica", __messages__, estilo + letra)
        return res

    # ------------------------------------------------------------ internos
    async def _ultima_imagen(self, mensajes: list):
        """Busca desde el final: imagenes adjuntas (data: o http) o la ultima generada por esta herramienta."""
        async def bajar(url: str):
            if url.startswith("data:"):
                try:
                    return base64.b64decode(url.split(",", 1)[1])
                except Exception:
                    return None
            if url.startswith("http"):
                try:
                    async with httpx.AsyncClient(timeout=60) as cli:
                        r = await cli.get(url)
                    return r.content if r.status_code == 200 and r.content else None
                except Exception:
                    return None
            return None

        for msg in reversed(mensajes):
            urls = []
            c = msg.get("content")
            texto = ""
            if isinstance(c, list):
                for p in c:
                    if not isinstance(p, dict):
                        continue
                    if p.get("type") == "image_url":
                        u = p.get("image_url")
                        urls.append(u.get("url", "") if isinstance(u, dict) else str(u))
                    elif p.get("type") == "text":
                        texto += " " + p.get("text", "")
            elif isinstance(c, str):
                texto = c
            for im in msg.get("images") or []:
                urls.append(im if isinstance(im, str) else (im or {}).get("url", ""))
            for f in msg.get("files") or []:
                if isinstance(f, dict) and (f.get("type") == "image" or str(f.get("url", "")).startswith("data:image")):
                    urls.append(f.get("url", ""))
            urls += re.findall(r"\((https?://[^)\s]+/view\?[^)\s]+)\)", texto)
            for u in reversed([u for u in urls if u]):
                b = await bajar(u)
                if b:
                    return b
        try:
            if self._ruta_ultima().exists():        # la ultima que genero esta herramienta
                return self._ruta_ultima().read_bytes()
        except Exception:
            pass
        return None

    async def _ejecutar(self, wf: dict, nombre: str, detalle: str, __event_emitter__=None) -> str:
        self._previo = None
        try:
            return await self._ejecutar_interno(wf, nombre, detalle, __event_emitter__)
        except asyncio.CancelledError:
            # el usuario corto el mensaje: cancelar en ComfyUI, soltar la tarjeta y volver a cargar el modelo de texto
            await asyncio.shield(self._limpiar_tras_cancelar())
            raise

    async def _limpiar_tras_cancelar(self) -> None:
        comfy = self.valves.comfy_url.rstrip("/")
        orq = self.valves.orquestador_url.rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=15) as cli:
                for ruta, cuerpo in (("/interrupt", {}), ("/queue", {"clear": True}),
                                     ("/free", {"unload_models": True, "free_memory": False})):
                    try:
                        await cli.post(comfy + ruta, json=cuerpo)
                    except Exception:
                        pass
                await asyncio.sleep(3)
                if self._previo and self.valves.recargar_modelo_al_terminar:
                    try:
                        await cli.post(orq + "/api/cargar", json={"modelo": self._previo})
                    except Exception:
                        pass
        except Exception:
            pass

    async def _ejecutar_interno(self, wf: dict | list, nombre: str, detalle: str, __event_emitter__=None) -> str:
        wfs = wf if isinstance(wf, list) else [wf]         # varias imagenes: todas a la cola de una vez
        wf = wfs[0]
        comfy = self.valves.comfy_url.rstrip("/")
        async with httpx.AsyncClient(timeout=30) as cli:
            # 1. liberar la tarjeta del modelo de texto
            orq = self.valves.orquestador_url.rstrip("/")
            previo, previo_moe = None, False
            try:
                previo = ((await cli.get(orq + "/api/estado", timeout=10)).json().get("modelo") or {}).get("id")
                self._previo = previo
                if previo:
                    for mm in (await cli.get(orq + "/api/config", timeout=10)).json().get("modelos", []):
                        if mm.get("id") == previo:
                            previo_moe = bool(mm.get("moe")) or mm.get("motor") == "strata"
            except Exception:
                pass
            modo_ram = (self.valves.modo_ram or "auto").lower()
            if modo_ram == "siempre":
                soltar_ram = True
            elif modo_ram == "nunca":
                soltar_ram = False
            elif modo_ram == "manual":
                soltar_ram = bool(self.valves.liberar_ram_despues)
            else:
                soltar_ram = previo_moe
            convive = False
            if previo:       # modelo chico + workflow liviano (ej. Bonsai 9B + WAI): caben juntos, no se descarga
                try:
                    familia = self._familia(wf, self.guia(nombre))
                    convive = bool((await cli.get(orq + "/api/imagen/convive", params={"familia": familia},
                                                  timeout=10)).json().get("convive"))
                except Exception:
                    convive = False
            if convive:
                previo, soltar_ram = None, False      # nada que recargar al final
            else:
                await self._aviso(__event_emitter__, "Liberando la tarjeta del modelo de texto...")
                try:
                    await cli.post(orq + "/api/descargar", timeout=90)
                except Exception:
                    pass
            # 1b. si ComfyUI no esta abierto, se lo pide al orquestador (asi no tiene que estar siempre ocupando RAM)
            try:
                await cli.get(comfy + "/system_stats", timeout=5)
            except Exception:
                await self._aviso(__event_emitter__, "Abriendo ComfyUI...")
                try:
                    await cli.post(orq + "/api/servicio", json={"nombre": "comfyui", "accion": "iniciar", "abrir": False},
                                   timeout=30)
                except Exception:
                    pass
                for _ in range(90):
                    await asyncio.sleep(2)
                    try:
                        if (await cli.get(comfy + "/system_stats", timeout=5)).status_code == 200:
                            break
                    except Exception:
                        pass
            # 2. mandar el trabajo (o los trabajos: ComfyUI los hace en fila, sin volver a cargar sus modelos)
            n = len(wfs)
            await self._aviso(__event_emitter__, f"Trabajando con {nombre} ({detalle}{f', {n} imagenes' if n > 1 else ''})...")
            pids = []
            for w in wfs:
                try:
                    r = await cli.post(comfy + "/prompt", json={"prompt": w, "client_id": str(uuid.uuid4())})
                except Exception as e:
                    await self._aviso(__event_emitter__, "ComfyUI no responde", True)
                    return f"ComfyUI no responde en {comfy}: {e}. Inicialo desde el panel del orquestador."
                if r.status_code != 200:
                    await self._aviso(__event_emitter__, "ComfyUI rechazo el workflow", True)
                    return f"ComfyUI rechazo el workflow: {r.text[:800]}"
                pids.append(r.json().get("prompt_id"))
            # 3. esperar los resultados (el tiempo maximo crece con la cantidad)
            t0, salidas, error = time.time(), {}, ""
            limite = max(self.valves.minutos_maximos, getattr(self, "_minutos_extra", 0)) * 60 + 120 * (n - 1)
            while time.time() - t0 < limite and len(salidas) < n:
                await asyncio.sleep(2)
                for pid in pids:
                    if pid in salidas:
                        continue
                    try:
                        h = (await cli.get(f"{comfy}/history/{pid}")).json().get(pid)
                    except Exception:
                        continue
                    if not h:
                        continue
                    estado = h.get("status", {})
                    if estado.get("status_str") == "error":
                        msgs = [m for m in estado.get("messages", []) if m and m[0] == "execution_error"]
                        error = msgs[0][1].get("exception_message", "") if msgs else "error"
                        salidas[pid] = []
                        continue
                    hechas = [x for s in h.get("outputs", {}).values() for x in s.get("images", []) + s.get("audio", [])]
                    if hechas or estado.get("completed"):
                        salidas[pid] = hechas
                if len(salidas) < n:
                    await self._aviso(__event_emitter__, f"Trabajando con {nombre}... "
                                      + (f"{len(salidas)}/{n} listas, " if n > 1 else "") + f"{int(time.time() - t0)} s")
            imagenes = [x for pid in pids for x in salidas.get(pid, [])]
            if error and not imagenes:
                await self._aviso(__event_emitter__, "Error en ComfyUI", True)
                return f"ComfyUI fallo: {error[:600]}"
            # 4. soltar la tarjeta para que vuelva el modelo de texto
            if self.valves.liberar_tarjeta_despues or soltar_ram or \
                    (self.valves.recargar_modelo_al_terminar and previo):
                await self._aviso(__event_emitter__, "Liberando la memoria de ComfyUI...")
                try:
                    await cli.post(comfy + "/free", json={"unload_models": True,
                                                          "free_memory": bool(soltar_ram)})
                except Exception:
                    pass
                # ComfyUI libera en su propio hilo: esperar a que de verdad suelte la tarjeta (max 20 s)
                fin = time.time() + 20
                while time.time() < fin:
                    await asyncio.sleep(1)
                    try:
                        dev = (await cli.get(comfy + "/system_stats", timeout=5)).json()["devices"][0]
                        if dev.get("torch_vram_total", 0) < 1.0e9:
                            break
                    except Exception:
                        await asyncio.sleep(2)
                        break
            # 5. volver a cargar el modelo de texto que estaba (en segundo plano)
            if self.valves.recargar_modelo_al_terminar and previo:
                try:
                    await cli.post(orq + "/api/cargar", json={"modelo": previo}, timeout=10)
                except Exception:
                    pass
        if not imagenes:
            await self._aviso(__event_emitter__, "No salio ninguna imagen", True)
            return "No salio ninguna imagen (se acabo el tiempo o el workflow no tiene Save Image)."
        segundos = int(time.time() - t0)
        self.ultimos = [dict(im) for im in imagenes]
        medios = [im for im in imagenes if im["filename"].lower().endswith((".mp4", ".webm", ".mp3", ".flac", ".wav", ".ogg"))]
        if medios:
            return await self._mostrar_medios(medios, nombre, detalle, segundos, __event_emitter__)
        md, archivos = "", []
        async with httpx.AsyncClient(timeout=60) as cli:
            for im in imagenes:
                q = urlencode({"filename": im["filename"], "subfolder": im.get("subfolder", ""), "type": im.get("type", "output")})
                url = f"{comfy}/view?{q}"
                md += f"![imagen]({url})\n"
                try:
                    r = await cli.get(url)
                    if r.status_code == 200 and r.content:
                        tipo = r.headers.get("content-type", "image/png").split(";")[0]
                        archivos.append({"type": "image", "url": f"data:{tipo};base64," + base64.b64encode(r.content).decode()})
                        self._guardar_ultima(r.content)
                except Exception:
                    pass
        modo = (self.valves.modo_mostrar or "archivo").lower()
        if __event_emitter__:
            if archivos and modo in ("archivo", "ambos"):
                await __event_emitter__({"type": "files", "data": {"files": archivos}})
            if modo in ("markdown", "ambos") or not archivos:
                await __event_emitter__({"type": "message", "data": {"content": md}})
        if len(imagenes) > 1:
            await self._aviso(__event_emitter__, f"{len(imagenes)} imagenes listas en {segundos} s", True)
            return (f"TAREA COMPLETADA: las {len(imagenes)} imagenes ya se adjuntaron al chat y el usuario las ve (workflow "
                    f"{nombre}, {detalle}, {segundos} s en total). No vuelvas a llamar a la herramienta para este pedido, "
                    "no las repitas ni pongas enlaces. Responde al usuario con un comentario breve.")
        await self._aviso(__event_emitter__, f"Imagen lista en {segundos} s", True)
        return (f"TAREA COMPLETADA: la imagen ya se adjunto al chat y el usuario la ve (workflow {nombre}, {detalle}, {segundos} s). "
                "No vuelvas a llamar a la herramienta para este pedido, no repitas la imagen ni pongas enlaces. "
                "Responde al usuario con un comentario breve.")
