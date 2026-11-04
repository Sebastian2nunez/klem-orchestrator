"""
title: Medios (video, audio, voz y 3D)
author: Klem Orchestrator
version: 1.3
description: Trabaja con los videos, audios e imagenes que el usuario adjunta: sacar el audio, recortar, convertir, transcribir y resumir, clonar una voz y hablar con ella, ponerle audio a un video, sacar cuadros, mejorar la nitidez de un video con IA y crear modelos 3D. Entrega cada resultado en el chat con reproductor y boton de descarga. La logica vive en el orquestador (orquestador\\medios.py).
requirements: httpx
"""

import asyncio
import json
import time
from pathlib import Path

import httpx
from pydantic import BaseModel, Field

EXT_VIDEO = (".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".flv", ".wmv", ".3gp", ".ts", ".mpeg", ".mpg")
EXT_AUDIO = (".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".opus", ".wma")
EXT_IMAGEN = (".png", ".jpg", ".jpeg", ".webp", ".bmp")

ESTILO = ('<style>body{margin:0;font-family:sans-serif;color:#ccc;background:transparent}'
          '.b{display:inline-block;margin:4px 6px 10px 0;padding:7px 12px;border-radius:8px;background:#2b3448;'
          'color:#e6e9ef;text-decoration:none;font-size:13px}video,img,model-viewer{max-width:100%;border-radius:10px}'
          'model-viewer{width:100%;height:340px;background:#1b1f27}audio{width:100%}</style>')
SCRIPT = ('<script>var h="127.0.0.1",p="http:";try{h=parent.location.hostname;p=parent.location.protocol}catch(e){}'
          'var base=p=="https:"?"https://"+h:"http://"+h+":8080";'
          'document.querySelectorAll("[data-s]").forEach(function(a){a.setAttribute("src",base+a.dataset.s);});'
          'document.querySelectorAll("a[data-r]").forEach(function(a){a.href=base+a.dataset.r;});</script>')


class Tools:
    class Valves(BaseModel):
        orquestador_url: str = Field("http://127.0.0.1:8080", description="Direccion del Orquestador IA")
        max_caracteres_transcripcion: int = Field(40000, description="Cuanto texto de una transcripcion se le pasa al modelo")
        horas_maximas: float = Field(2.0, description="Tiempo maximo por trabajo (transcripciones largas)")

    def __init__(self):
        self.valves = self.Valves()
        self.vistos: dict = {}            # chat -> [(nombre, ruta)] de lo adjuntado

    # ---------------------------------------------------------------- archivos
    @staticmethod
    def _de(files) -> list:
        out = []
        for f in files or []:
            if not isinstance(f, dict):
                continue
            d = f.get("file") if isinstance(f.get("file"), dict) else f
            ruta = d.get("path") or (d.get("meta") or {}).get("path") or f.get("path")
            nombre = d.get("filename") or (d.get("meta") or {}).get("name") or f.get("name") or (Path(ruta).name if ruta else "")
            if ruta and Path(ruta).exists():
                out.append((Path(str(nombre)).name, str(Path(ruta))))
        return out

    def _adjuntos(self, files, mensajes, meta) -> list:
        chat = str((meta or {}).get("chat_id") or "x")
        lista = list(self.vistos.get(chat, []))
        for m in mensajes or []:
            if isinstance(m, dict):
                lista += self._de(m.get("files"))
        lista += self._de(files)
        unicos = []
        for x in lista:
            if x not in unicos:
                unicos.append(x)
        self.vistos[chat] = unicos[-30:]
        return unicos

    def _elegir(self, archivo: str, tipos: tuple, files, mensajes, meta) -> str:
        """'' = el ultimo adjunto del tipo pedido; un nombre = ese adjunto; 'ultimo', ruta o enlace = tal cual."""
        a = (archivo or "").strip()
        adj = self._adjuntos(files, mensajes, meta)
        if a and (a.lower() in ("ultimo", "último", "anterior") or "/medios/archivo/" in a or "/voz/archivo/" in a
                  or Path(a).is_file()):
            return a
        if a:
            for n, r in reversed(adj):
                if n.lower() == a.lower() or a.lower() in n.lower():
                    return r
            raise RuntimeError(f"no encuentro '{a}' entre los adjuntos ({', '.join(n for n, _ in adj) or 'no hay'})")
        for n, r in reversed(adj):
            if n.lower().endswith(tipos):
                return r
        raise RuntimeError("no hay ningun archivo adjunto de ese tipo en este chat: pidele al usuario que lo adjunte con el clip "
                           "(o usa archivo='ultimo' para el ultimo resultado)")

    # ---------------------------------------------------------------- orquestador
    async def _trabajo(self, accion: str, datos: dict, emisor) -> dict:
        orq = self.valves.orquestador_url.rstrip("/")
        async with httpx.AsyncClient(timeout=30) as cli:
            r = await cli.post(f"{orq}/api/medios/{accion}", json=datos)
            if r.status_code != 200:
                raise RuntimeError(f"el orquestador no acepto el trabajo ({r.status_code}): {r.text[:300]}. "
                                   "Si dice 404, reinicia el orquestador.")
            tid = r.json()["trabajo"]
            fin = time.time() + self.valves.horas_maximas * 3600
            ultimo = ""
            while time.time() < fin:
                await asyncio.sleep(2)
                try:
                    t = (await cli.get(f"{orq}/api/medios/trabajo/{tid}")).json()
                except Exception:
                    continue
                if t.get("estado") == "listo":
                    return t.get("resultado") or {}
                if t.get("estado") == "error":
                    raise RuntimeError(t.get("error") or "fallo")
                if emisor and t.get("aviso") and t["aviso"] != ultimo:
                    ultimo = t["aviso"]
                    await emisor({"type": "status", "data": {"description": ultimo, "done": False}})
        raise RuntimeError("se acabo el tiempo")

    async def _mostrar(self, res: dict, emisor) -> None:
        if not emisor:
            return
        html, modelo3d = "", False
        for a in res.get("archivos") or []:
            url = a["url"]
            if a["tipo"] == "video":
                html += f'<video controls playsinline data-s="{url}"></video><br>'
            elif a["tipo"] == "audio":
                html += f'<audio controls data-s="{url}"></audio><br>'
            elif a["tipo"] == "imagen":
                html += f'<img data-s="{url}"><br>'
            elif a["tipo"] == "3d":
                modelo3d = True
                html += f'<model-viewer data-s="{url}" camera-controls auto-rotate shadow-intensity="1"></model-viewer><br>'
            html += f'<a class="b" target="_blank" download data-r="{url}?descargar=1">⬇ {a["nombre"]} ({a.get("mb", "?")} MB)</a><br>'
        if not html:
            return
        cabeza = ('<script type="module" src="https://unpkg.com/@google/model-viewer@3.5.0/dist/model-viewer.min.js"></script>'
                  if modelo3d else "")
        await emisor({"type": "embeds", "data": {"embeds": [f"<html><head>{cabeza}{ESTILO}</head><body>{html}{SCRIPT}</body></html>"]}})

    async def _hacer(self, accion: str, datos: dict, emisor, inicio_txt: str) -> str:
        if emisor:
            await emisor({"type": "status", "data": {"description": inicio_txt, "done": False}})
        t0 = time.time()
        try:
            res = await self._trabajo(accion, datos, emisor)
        except Exception as e:
            if emisor:
                await emisor({"type": "status", "data": {"description": "No se pudo", "done": True}})
            return f"ERROR: {e}"
        await self._mostrar(res, emisor)
        if emisor:
            await emisor({"type": "status", "data": {"description": f"Listo en {time.time() - t0:.0f} s", "done": True}})
        nombres = ", ".join(a["nombre"] for a in res.get("archivos") or [])
        return (f"TAREA COMPLETADA: {res.get('texto', '')}. " +
                (f"El resultado ({nombres}) ya esta en el chat con reproductor y boton de descarga; no pongas enlaces ni "
                 "rutas. Para seguir trabajando sobre este resultado usa archivo='ultimo'. " if nombres else "") +
                "Responde al usuario con un comentario breve.")

    # ---------------------------------------------------------------- funciones para el modelo
    async def archivos_adjuntos(self, __files__=None, __messages__=None, __metadata__=None) -> str:
        """
        Lista los archivos que el usuario adjunto en este chat (videos, audios, imagenes) con su duracion.
        Usala si no sabes que archivo usar.
        """
        adj = self._adjuntos(__files__, __messages__, __metadata__)
        if not adj:
            return "No hay archivos adjuntos en este chat. Pidele al usuario que adjunte el archivo con el clip."
        return "Adjuntos: " + ", ".join(n for n, _ in adj)

    async def sacar_audio(self, archivo: str = "", formato: str = "mp3", inicio: str = "", fin: str = "",
                          __files__=None, __messages__=None, __metadata__=None, __event_emitter__=None) -> str:
        """
        Saca el audio de un video (o convierte un audio) y lo entrega para descargar.
        :param archivo: nombre del adjunto; vacio = el ultimo video o audio adjunto; 'ultimo' = el ultimo resultado
        :param formato: mp3 (por defecto), wav, ogg, flac, m4a u opus
        :param inicio: desde donde, en segundos o mm:ss (vacio = desde el principio)
        :param fin: hasta donde, en segundos o mm:ss (vacio = hasta el final)
        """
        try:
            ruta = self._elegir(archivo, EXT_VIDEO + EXT_AUDIO, __files__, __messages__, __metadata__)
        except Exception as e:
            return f"ERROR: {e}"
        return await self._hacer("audio", {"archivo": ruta, "formato": formato, "inicio": inicio, "fin": fin},
                                 __event_emitter__, "Sacando el audio...")

    async def recortar(self, inicio: str = "", fin: str = "", archivo: str = "",
                       __files__=None, __messages__=None, __metadata__=None, __event_emitter__=None) -> str:
        """
        Recorta un video o audio entre dos tiempos y entrega el recorte para descargar.
        :param inicio: desde donde, en segundos o mm:ss (ej. "12" o "1:05")
        :param fin: hasta donde, en segundos o mm:ss (vacio = hasta el final)
        :param archivo: nombre del adjunto; vacio = el ultimo video o audio adjunto; 'ultimo' = el ultimo resultado
        """
        try:
            ruta = self._elegir(archivo, EXT_VIDEO + EXT_AUDIO, __files__, __messages__, __metadata__)
        except Exception as e:
            return f"ERROR: {e}"
        return await self._hacer("recortar", {"archivo": ruta, "inicio": inicio, "fin": fin}, __event_emitter__,
                                 "Recortando...")

    async def mejorar_video(self, archivo: str = "", resolucion: str = "1080",
                            __files__=None, __messages__=None, __metadata__=None, __event_emitter__=None) -> str:
        """
        Mejora un video con IA (SeedVR2): mas nitidez y detalle, y lo agranda. Sirve para videos del usuario
        (borrosos, de baja calidad) y para los generados. Tarda varios minutos por cada 5 s de video: avisale antes.
        :param archivo: nombre del adjunto; vacio = el ultimo video adjunto; 'ultimo' = el ultimo resultado de Medios; 'ultimo_generado' = el ultimo video hecho con generar_video
        :param resolucion: lado corto del resultado: 720, 1080 (recomendado) o 1440
        """
        try:
            a = (archivo or "").strip()
            ruta = a if a.lower() in ("ultimo_generado", "generado") or a.startswith("FreeVideo/") else \
                self._elegir(a, EXT_VIDEO, __files__, __messages__, __metadata__)
        except Exception as e:
            return f"ERROR: {e}"
        return await self._hacer("mejorar_video", {"archivo": ruta, "resolucion": str(resolucion)}, __event_emitter__,
                                 "Mejorando el video con SeedVR2 (varios minutos)...")

    async def convertir(self, formato: str, archivo: str = "", inicio: str = "", fin: str = "",
                        __files__=None, __messages__=None, __metadata__=None, __event_emitter__=None) -> str:
        """
        Convierte un video o audio a otro formato: mp4, webm, mkv, mov, gif (animado), mp3, wav, ogg, flac, m4a, opus,
        o png/jpg para sacar un cuadro del video (en 'inicio').
        :param formato: el formato de salida
        :param archivo: nombre del adjunto; vacio = el ultimo video o audio adjunto; 'ultimo' = el ultimo resultado
        :param inicio: opcional, desde donde (segundos o mm:ss)
        :param fin: opcional, hasta donde (segundos o mm:ss)
        """
        try:
            ruta = self._elegir(archivo, EXT_VIDEO + EXT_AUDIO, __files__, __messages__, __metadata__)
        except Exception as e:
            return f"ERROR: {e}"
        return await self._hacer("convertir", {"archivo": ruta, "formato": formato, "inicio": inicio, "fin": fin},
                                 __event_emitter__, f"Convirtiendo a {formato}...")

    async def transcribir_o_resumir(self, archivo: str = "", inicio: str = "", fin: str = "",
                                    __files__=None, __messages__=None, __metadata__=None, __event_emitter__=None) -> str:
        """
        Transcribe lo que se dice en un video o audio (Whisper, local) con marcas de tiempo, y te devuelve el texto
        para que lo resumas, respondas preguntas o saques ideas. Usala para "resume este video", "de que habla",
        "que dice en el minuto X". La transcripcion completa tambien queda para descargar. Para un resumen completo
        de un video usa tambien ver_video (lo que se ve), sobre todo si casi no hay voz.
        :param archivo: nombre del adjunto; vacio = el ultimo video o audio adjunto
        :param inicio: opcional, desde donde (segundos o mm:ss)
        :param fin: opcional, hasta donde (segundos o mm:ss)
        """
        try:
            ruta = self._elegir(archivo, EXT_VIDEO + EXT_AUDIO, __files__, __messages__, __metadata__)
        except Exception as e:
            return f"ERROR: {e}"
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": "Transcribiendo (Whisper en la CPU)...",
                                                                "done": False}})
        try:
            res = await self._trabajo("transcribir", {"archivo": ruta, "inicio": inicio, "fin": fin}, __event_emitter__)
        except Exception as e:
            return f"ERROR: {e}"
        await self._mostrar(res, __event_emitter__)
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": "Transcripcion lista", "done": True}})
        texto = res.get("texto", "")
        tope = self.valves.max_caracteres_transcripcion
        corte = ""
        if len(texto) > tope:
            corte = (f"\n[...transcripcion cortada: muestro {tope} de {len(texto)} caracteres. Para el resto, vuelve a "
                     "llamar con inicio/fin del tramo que falta.]")
            texto = texto[:tope]
        return ("TRANSCRIPCION (el archivo .txt completo ya esta en el chat para descargar). Haz con ella lo que pidio el "
                "usuario (resumen, puntos clave, respuesta); cita minutos [mm:ss] cuando ayude:\n\n" + texto + corte)

    async def ver_video(self, archivo: str = "", cantidad: int = 6, pregunta: str = "", inicio: str = "", fin: str = "",
                        __files__=None, __messages__=None, __metadata__=None, __event_emitter__=None) -> str:
        """
        Describe lo que SE VE en un video: saca cuadros repartidos y se los muestra a un modelo con vision.
        Usala para "que pasa en el video", resumenes de videos sin voz o con mucha accion, o junto con
        transcribir_o_resumir para un resumen completo (imagen + audio). Tarda: puede cargar otro modelo.
        :param archivo: nombre del video adjunto; vacio = el ultimo video adjunto
        :param cantidad: cuantos cuadros mirar (2 a 10; mas = mas detalle y mas lento)
        :param pregunta: opcional, algo especifico que buscar en las imagenes
        :param inicio: opcional, desde donde (segundos o mm:ss)
        :param fin: opcional, hasta donde (segundos o mm:ss)
        """
        try:
            ruta = self._elegir(archivo, EXT_VIDEO, __files__, __messages__, __metadata__)
        except Exception as e:
            return f"ERROR: {e}"
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": "Mirando el video...", "done": False}})
        try:
            res = await self._trabajo("ver_video", {"archivo": ruta, "cantidad": cantidad, "pregunta": pregunta,
                                                    "inicio": inicio, "fin": fin}, __event_emitter__)
        except Exception as e:
            return f"ERROR: {e}"
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": "Listo", "done": True}})
        return ("LO QUE SE VE EN EL VIDEO (descrito por el modelo con vision a partir de cuadros). Usalo para responder "
                "al usuario:\n\n" + res.get("texto", ""))

    async def clonar_voz(self, nombre: str, archivo: str = "", inicio: str = "", fin: str = "",
                         __files__=None, __messages__=None, __metadata__=None, __event_emitter__=None) -> str:
        """
        Clona la voz de una persona desde un video o audio y la guarda con un nombre, para usarla con hablar_con_voz
        (y en el Estudio). Hace todo sola: si el usuario NO dice el tramo, deja inicio y fin vacios y la herramienta
        transcribe el archivo, elige el mejor tramo de habla continua (hasta 20 s) y lo guarda con su texto exacto.
        Solo pasa inicio/fin si el usuario los pide (ej. "la voz del segundo 30 al 45").
        :param nombre: nombre para la voz (ej. "abuelo", "narrador")
        :param archivo: nombre del adjunto; vacio = el ultimo video o audio adjunto
        :param inicio: opcional, desde donde tomar la muestra (segundos o mm:ss)
        :param fin: opcional, hasta donde (maximo 30 s de muestra)
        """
        try:
            ruta = self._elegir(archivo, EXT_VIDEO + EXT_AUDIO, __files__, __messages__, __metadata__)
        except Exception as e:
            return f"ERROR: {e}"
        return await self._hacer("clonar_voz", {"archivo": ruta, "nombre": nombre, "inicio": inicio, "fin": fin},
                                 __event_emitter__, "Clonando la voz...")

    async def hablar_con_voz(self, texto: str, voz: str = "", idioma: str = "es", __event_emitter__=None) -> str:
        """
        Lee un texto en voz alta con una voz (clonada o predefinida) y entrega el audio para descargar.
        Usa listar_voces si no sabes los nombres. Mientras genera, el modelo de texto se descarga unos segundos.
        :param texto: lo que tiene que decir
        :param voz: nombre de la voz (vacio = Serena)
        :param idioma: es, en, pt, ja, ko, zh...
        """
        return await self._hacer("hablar", {"texto": texto, "voz": voz, "idioma": idioma}, __event_emitter__,
                                 "Generando la voz...")

    async def borrar_voz(self, nombre: str, __event_emitter__=None) -> str:
        """
        Borra una voz propia (clonada o disenada) cuando el usuario lo pide. No se pierde: queda en una papelera y se
        puede recuperar. Las voces predefinidas no se pueden borrar. Si no sabes el nombre exacto, usa listar_voces.
        :param nombre: nombre de la voz a borrar
        """
        return await self._hacer("borrar_voz", {"nombre": nombre}, __event_emitter__, f"Borrando la voz {nombre}...")

    async def listar_voces(self) -> str:
        """
        Lista las voces disponibles: las predefinidas y las clonadas por el usuario.
        """
        try:
            async with httpx.AsyncClient(timeout=15) as cli:
                d = (await cli.get(self.valves.orquestador_url.rstrip("/") + "/api/voz/voces")).json()
        except Exception as e:
            return f"ERROR: {e}"
        propias = ", ".join(v["nombre"] for v in d.get("propias") or []) or "ninguna"
        return f"Predefinidas: {', '.join(d.get('predefinidas') or [])}. Clonadas/propias: {propias}."

    async def poner_audio_a_video(self, audio: str = "ultimo", video: str = "", volumen_original: float = 0.0,
                                  __files__=None, __messages__=None, __metadata__=None, __event_emitter__=None) -> str:
        """
        Le pone otro audio a un video (por ejemplo una voz generada con hablar_con_voz) y entrega el video nuevo.
        :param audio: el audio a poner: 'ultimo' (el ultimo resultado, por defecto) o el nombre de un adjunto
        :param video: nombre del video adjunto (vacio = el ultimo video adjunto)
        :param volumen_original: 0 = reemplaza el sonido del video; 0.2 = deja el original bajito de fondo
        """
        try:
            ruta_v = self._elegir(video, EXT_VIDEO, __files__, __messages__, __metadata__)
            ruta_a = self._elegir(audio, EXT_AUDIO + EXT_VIDEO, __files__, __messages__, __metadata__)
        except Exception as e:
            return f"ERROR: {e}"
        return await self._hacer("poner_audio", {"video": ruta_v, "audio": ruta_a, "volumen_original": volumen_original},
                                 __event_emitter__, "Uniendo video y audio...")

    async def sacar_cuadros(self, cantidad: int = 6, archivo: str = "", inicio: str = "", fin: str = "",
                            __files__=None, __messages__=None, __metadata__=None, __event_emitter__=None) -> str:
        """
        Saca imagenes (cuadros) repartidas de un video para que el usuario las vea o descargue, o para usar una
        como base de un modelo 3D.
        :param cantidad: cuantas imagenes (1 a 12)
        :param archivo: nombre del video adjunto; vacio = el ultimo video adjunto
        :param inicio: opcional, desde donde (segundos o mm:ss)
        :param fin: opcional, hasta donde (segundos o mm:ss)
        """
        try:
            ruta = self._elegir(archivo, EXT_VIDEO, __files__, __messages__, __metadata__)
        except Exception as e:
            return f"ERROR: {e}"
        return await self._hacer("cuadros", {"archivo": ruta, "cantidad": cantidad, "inicio": inicio, "fin": fin},
                                 __event_emitter__, "Sacando cuadros...")

    async def crear_modelo_3d(self, imagen: str = "", calidad: str = "juego",
                              __files__=None, __messages__=None, __metadata__=None, __event_emitter__=None) -> str:
        """
        Crea un modelo 3D (GLB con texturas, listo para Godot, Blender o Unity) a partir de una imagen, con Trellis.2.
        Si el usuario no adjunto imagen, usa la ultima imagen generada con la herramienta de imagenes: para "hazme un
        modelo 3D de X", primero genera una imagen de X sola, centrada, de cuerpo entero y fondo liso, y luego llama
        a esta funcion sin imagen. Tarda unos minutos.
        :param imagen: nombre de la imagen adjunta; vacio = la ultima adjunta o, si no hay, la ultima generada
        :param calidad: juego (liviano, ~40 mil caras, por defecto), media o alta (pesado, para render)
        """
        ruta = ""
        try:
            ruta = self._elegir(imagen, EXT_IMAGEN, __files__, __messages__, __metadata__)
        except Exception:
            if imagen:
                return f"ERROR: no encuentro la imagen '{imagen}'"
        return await self._hacer("modelo_3d", {"imagen": ruta, "calidad": calidad}, __event_emitter__,
                                 "Preparando el modelo 3D...")
