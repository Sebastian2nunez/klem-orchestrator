"""Medios para el chat: convertir, recortar, sacar audio, transcribir/resumir videos, clonar voces y crear modelos 3D.

Lo usa la herramienta "Medios" de Open WebUI (herramientas-openwebui/herramienta-medios.py) a traves de la API:
  POST /api/medios/{accion}        -> {"trabajo": id}      (corre en segundo plano)
  GET  /api/medios/trabajo/{id}    -> {"estado": trabajando|listo|error, "aviso", "resultado"|"error"}
  GET  /medios/archivo/{nombre}    -> el archivo (con ?descargar=1 se baja con su nombre)
Los resultados quedan en mediosDir (orquestador.json, por defecto /mnt/d/IA/medios) y en la galeria.
El orquestador lo engancha con instalar(app, dependencias); este archivo no importa orquestador.py.
"""
from __future__ import annotations

import asyncio
import json
import sys
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import httpx
from fastapi import Request
from fastapi.responses import FileResponse, JSONResponse

EXT_VIDEO = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".flv", ".wmv", ".3gp", ".ts", ".mpeg", ".mpg"}
EXT_AUDIO = {".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".opus", ".wma"}
EXT_IMAGEN = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
EXT_3D = {".glb", ".gltf", ".obj", ".fbx", ".stl"}
TROZO_TRANSCRIPCION = 300           # segundos por pedazo al transcribir (Whisper en la CPU)

# globals().get: al recargar este archivo en caliente (ver _recargar_si_cambio) se conserva el estado
D: dict = globals().get("D", {})                    # dependencias que entrega el orquestador (ver instalar)
TRABAJOS: dict[str, dict] = globals().get("TRABAJOS", {})
_ultimo: dict = globals().get("_ultimo", {"archivo": None})
_RECARGA: dict = globals().get("_RECARGA", {"mtime": Path(__file__).stat().st_mtime})   # la fecha del archivo que se cargo
_EN_CURSO: dict = globals().get("_EN_CURSO", {"proc": None, "cancelado": False})   # proceso pesado actual (SeedVR2)


def _recargar_si_cambio() -> None:
    """Si medios.py cambio en disco, lo vuelve a cargar (sin reiniciar el orquestador)."""
    import importlib
    import sys
    try:
        mt = Path(__file__).stat().st_mtime
        if _RECARGA["mtime"] is None:
            _RECARGA["mtime"] = mt
        elif mt != _RECARGA["mtime"]:
            _RECARGA["mtime"] = mt
            importlib.reload(sys.modules[__name__])
    except Exception as e:
        print("No pude recargar medios.py:", e)


# ---------------------------------------------------------------- utilidades
def carpeta() -> Path:
    p = D["carpeta_ia"]("mediosDir", "medios")
    p.mkdir(parents=True, exist_ok=True)
    return p


def segundos(v) -> float | None:
    """75, "75", "1:15", "01:01:15.5", "1m15s" -> segundos. Vacio -> None."""
    if v is None or str(v).strip() == "":
        return None
    t = str(v).strip().lower().replace(",", ".")
    m = re.fullmatch(r"(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:(\d+(?:\.\d+)?)s)?", t)
    if m and any(m.groups()):
        h, mi, s = m.groups()
        return int(h or 0) * 3600 + int(mi or 0) * 60 + float(s or 0)
    partes = t.split(":")
    try:
        total = 0.0
        for p in partes:
            total = total * 60 + float(p)
        return total
    except ValueError:
        raise RuntimeError(f"no entiendo el tiempo '{v}' (usa segundos o mm:ss)")


def hms(s: float) -> str:
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"


def ffmpeg(*args, timeout: int = 3600) -> str:
    exe = D["ffmpeg"]()
    if not exe:
        raise RuntimeError("No encuentro ffmpeg. Instalalo con:  sudo apt install ffmpeg  y reinicia el orquestador.")
    r = subprocess.run([exe, "-hide_banner", "-y", *[str(a) for a in args]], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg fallo: " + " | ".join(r.stderr.strip().splitlines()[-3:])[:600])
    return r.stderr


def info(f: Path) -> dict:
    exe = D["ffmpeg"]()
    if not exe:
        raise RuntimeError("No encuentro ffmpeg. Instalalo con:  sudo apt install ffmpeg  y reinicia el orquestador.")
    err = subprocess.run([exe, "-hide_banner", "-i", str(f)], capture_output=True, text=True, encoding="utf-8",
                         errors="replace").stderr
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
    dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0
    res = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", err)
    return {"duracion": round(dur, 2), "video": bool(re.search(r"Stream.*Video:", err)) and f.suffix.lower() not in EXT_AUDIO,
            "audio": bool(re.search(r"Stream.*Audio:", err)), "resolucion": f"{res.group(1)}x{res.group(2)}" if res else "",
            "mb": round(f.stat().st_size / 2**20, 1)}


def salida(origen: Path, sufijo: str, ext: str) -> Path:
    base = re.sub(r"[^\w\-]+", "_", origen.stem)[:60].strip("_") or "archivo"
    sufijo = re.sub(r"[^\w\-]+", "_", sufijo).strip("_")
    f = carpeta() / f"{base}_{sufijo}{ext}"
    n = 2
    while f.exists():
        f = carpeta() / f"{base}_{sufijo}_{n}{ext}"
        n += 1
    return f


def resolver(archivo: str) -> Path:
    """Ruta del PC, 'ultimo' o un enlace del orquestador (/medios/archivo/x, /voz/archivo/x)."""
    a = str(archivo or "").strip().strip('"')
    if a in ("", "ultimo", "último", "anterior") and _ultimo["archivo"]:
        return Path(_ultimo["archivo"])
    m = re.search(r"/(medios|voz)/archivo/([^?#]+)", a)
    if m:
        from urllib.parse import unquote
        nombre = Path(unquote(m.group(2))).name
        candidatos = [carpeta() / nombre] if m.group(1) == "medios" else \
            [D["voz_dir"]() / "salidas" / nombre, D["voz_dir"]() / "voces" / nombre]
        for c in candidatos:
            if c.is_file():
                return c
        raise RuntimeError(f"no encuentro {nombre}")
    p = Path(a)
    if not p.is_file():
        raise RuntimeError(f"no encuentro el archivo '{a}'")
    return p


def entregar(f: Path, tipo: str = "") -> dict:
    _ultimo["archivo"] = str(f)
    ext = f.suffix.lower()
    tipo = tipo or ("video" if ext in EXT_VIDEO else "audio" if ext in EXT_AUDIO else "imagen" if ext in EXT_IMAGEN
                    else "3d" if ext in EXT_3D else "archivo")
    return {"nombre": f.name, "url": f"/medios/archivo/{f.name}", "tipo": tipo, "mb": round(f.stat().st_size / 2**20, 2)}


def tramo(inicio, fin, dur: float) -> tuple[float, float | None]:
    a = segundos(inicio) or 0.0
    b = segundos(fin)
    if dur and a >= dur:
        raise RuntimeError(f"el inicio ({hms(a)}) esta despues del final del archivo ({hms(dur)})")
    if b is not None and b <= a:
        raise RuntimeError("el fin tiene que ser despues del inicio")
    return a, (min(b, dur) if (b is not None and dur) else b)


def args_tramo(a: float, b: float | None) -> tuple[list, list]:
    antes = ["-ss", f"{a:.3f}"] if a else []
    despues = ["-t", f"{b - a:.3f}"] if b is not None else []
    return antes, despues


CODEC_AUDIO = {".mp3": ["-c:a", "libmp3lame", "-q:a", "2"], ".wav": ["-c:a", "pcm_s16le"],
               ".ogg": ["-c:a", "libvorbis", "-q:a", "5"], ".flac": ["-c:a", "flac"], ".m4a": ["-c:a", "aac", "-b:a", "192k"],
               ".opus": ["-c:a", "libopus", "-b:a", "128k"]}


# ---------------------------------------------------------------- acciones
def a_info(d: dict, aviso) -> dict:
    f = resolver(d.get("archivo"))
    return {"texto": json.dumps(dict(info(f), nombre=f.name), ensure_ascii=False)}


def a_audio(d: dict, aviso) -> dict:
    f = resolver(d.get("archivo"))
    ext = "." + str(d.get("formato") or "mp3").lower().lstrip(".")
    if ext not in CODEC_AUDIO:
        raise RuntimeError(f"formato de audio no soportado: {ext} (usa mp3, wav, ogg, flac, m4a u opus)")
    i = info(f)
    if not i["audio"]:
        raise RuntimeError("ese archivo no tiene sonido")
    a, b = tramo(d.get("inicio"), d.get("fin"), i["duracion"])
    antes, despues = args_tramo(a, b)
    out = salida(f, "audio" + (f"_{int(a)}-{int(b)}s" if (a or b) else ""), ext)
    aviso("Sacando el audio...")
    ffmpeg(*antes, "-i", f, *despues, "-vn", *CODEC_AUDIO[ext], out)
    return {"archivos": [entregar(out)], "texto": f"Audio de {hms((b or i['duracion']) - a)}"}


def a_recortar(d: dict, aviso) -> dict:
    f = resolver(d.get("archivo"))
    i = info(f)
    a, b = tramo(d.get("inicio"), d.get("fin"), i["duracion"])
    if not a and b is None:
        raise RuntimeError("dime desde que segundo (inicio) y/o hasta cual (fin)")
    antes, despues = args_tramo(a, b)
    ext = f.suffix.lower()
    aviso(f"Recortando {hms(a)} a {hms(b) if b is not None else 'el final'}...")
    if i["video"]:
        out = salida(f, f"recorte_{int(a)}-{int(b if b is not None else i['duracion'])}s", ".mp4")
        ffmpeg(*antes, "-i", f, *despues, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out)
    else:
        ext = ext if ext in CODEC_AUDIO else ".mp3"
        out = salida(f, f"recorte_{int(a)}-{int(b if b is not None else i['duracion'])}s", ext)
        ffmpeg(*antes, "-i", f, *despues, "-vn", *CODEC_AUDIO[ext], out)
    return {"archivos": [entregar(out)], "texto": f"Recorte de {hms((b if b is not None else i['duracion']) - a)}"}


def a_convertir(d: dict, aviso) -> dict:
    f = resolver(d.get("archivo"))
    ext = "." + str(d.get("formato") or "").lower().lstrip(".")
    i = info(f)
    a, b = tramo(d.get("inicio"), d.get("fin"), i["duracion"])
    antes, despues = args_tramo(a, b)
    out = salida(f, "convertido", ext)
    aviso(f"Convirtiendo a {ext[1:]}...")
    if ext in CODEC_AUDIO:
        ffmpeg(*antes, "-i", f, *despues, "-vn", *CODEC_AUDIO[ext], out)
    elif ext == ".gif":
        ancho = int(d.get("ancho") or 480)
        ffmpeg(*antes, "-i", f, *despues, "-vf", f"fps=12,scale={ancho}:-1:flags=lanczos,split[s0][s1];[s0]palettegen[p];"
               "[s1][p]paletteuse", out)
    elif ext == ".mp4":
        ffmpeg(*antes, "-i", f, *despues, "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out)
    elif ext == ".webm":
        ffmpeg(*antes, "-i", f, *despues, "-c:v", "libvpx-vp9", "-crf", "33", "-b:v", "0", "-c:a", "libopus", out)
    elif ext in (".mkv", ".mov"):
        ffmpeg(*antes, "-i", f, *despues, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", out)
    elif ext in EXT_IMAGEN and i["video"]:
        out = salida(f, f"cuadro_{int(a)}s", ext)
        ffmpeg("-ss", f"{a:.3f}", "-i", f, "-frames:v", "1", out)
    else:
        raise RuntimeError(f"no se convertir a '{ext}' (audio: mp3 wav ogg flac m4a opus; video: mp4 webm mkv mov gif; "
                           "un cuadro: png/jpg)")
    return {"archivos": [entregar(out)], "texto": f"Convertido a {ext[1:]}"}


def a_poner_audio(d: dict, aviso) -> dict:
    """Le pone a un video otro audio (reemplaza o mezcla con el original)."""
    v = resolver(d.get("video") or d.get("archivo"))
    au = resolver(d.get("audio"))
    vol = float(d.get("volumen_original") if d.get("volumen_original") not in (None, "") else 0)
    out = salida(v, "con_audio", ".mp4")
    aviso("Uniendo video y audio...")
    if vol > 0 and info(v)["audio"]:
        ffmpeg("-i", v, "-i", au, "-filter_complex", f"[0:a]volume={vol}[a0];[a0][1:a]amix=inputs=2:duration=first[a]",
               "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", out)
    else:
        ffmpeg("-i", v, "-i", au, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
               "-shortest", out)
    return {"archivos": [entregar(out)], "texto": "Video con el audio nuevo"}


def a_cuadros(d: dict, aviso) -> dict:
    """Saca N cuadros repartidos del video (para ver de que trata o usar uno como imagen)."""
    f = resolver(d.get("archivo"))
    i = info(f)
    if not i["video"]:
        raise RuntimeError("ese archivo no tiene video")
    n = max(1, min(12, int(d.get("cantidad") or 6)))
    a, b = tramo(d.get("inicio"), d.get("fin"), i["duracion"])
    b = b if b is not None else i["duracion"]
    arch = []
    for k in range(n):
        t = a + (b - a) * (k + 0.5) / n
        out = salida(f, f"cuadro_{int(t)}s", ".jpg")
        ffmpeg("-ss", f"{t:.2f}", "-i", f, "-frames:v", "1", "-q:v", "3", "-vf", "scale='min(1280,iw)':-2", out)
        arch.append(entregar(out))
    return {"archivos": arch, "texto": f"{n} cuadros entre {hms(a)} y {hms(b)}"}


async def a_ver_video(d: dict, aviso) -> dict:
    """Describe lo que SE VE en un video: saca cuadros repartidos y se los muestra al modelo con vision
    ("modeloVision" en orquestador.json; por defecto bonsai2-27b-abliterated, que tiene mmproj)."""
    import base64
    f = resolver(d.get("archivo"))
    i = await asyncio.to_thread(info, f)
    if not i["video"]:
        raise RuntimeError("ese archivo no tiene video")
    n = max(2, min(10, int(d.get("cantidad") or 6)))
    a, b = tramo(d.get("inicio"), d.get("fin"), i["duracion"])
    b = b if b is not None else i["duracion"]
    tmp = carpeta() / "_tmp"
    tmp.mkdir(exist_ok=True)
    partes = [{"type": "text", "text": (
        f"Estos son {n} cuadros de un video de {hms(i['duracion'])}, en orden (el tiempo va antes de cada imagen). "
        "Describe en espanol que se ve y que pasa a lo largo del video: escenario, personas o personajes, acciones, "
        "texto en pantalla y cambios entre cuadros. Se concreto. " + str(d.get("pregunta") or ""))}]
    for k in range(n):
        t = a + (b - a) * (k + 0.5) / n
        aviso(f"Sacando cuadro {k + 1}/{n}...")
        jpg = tmp / f"v_{uuid.uuid4().hex[:8]}.jpg"
        await asyncio.to_thread(ffmpeg, "-ss", f"{t:.2f}", "-i", f, "-frames:v", "1", "-q:v", "4", "-vf",
                                "scale='min(640,iw)':-2", jpg)
        partes.append({"type": "text", "text": f"[{hms(t)}]"})
        partes.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," +
                                                          base64.b64encode(jpg.read_bytes()).decode()}})
        try:
            jpg.unlink()
        except OSError:
            pass
    modelo = str(D["leer_config"]().get("modeloVision") or "bonsai2-27b-abliterated")
    aviso("El modelo con vision esta mirando el video (puede cargar el modelo)...")
    async with httpx.AsyncClient(timeout=httpx.Timeout(900, connect=10)) as cli:
        r = await cli.post(D["url_chat"], json={"model": modelo, "messages": [{"role": "user", "content": partes}],
                                                "max_tokens": 1200, "temperature": 0.3,
                                                "chat_template_kwargs": {"enable_thinking": False}})
    if r.status_code != 200:
        raise RuntimeError(f"el modelo con vision fallo ({r.status_code}): {r.text[:300]}")
    msg = (r.json().get("choices") or [{}])[0].get("message") or {}
    texto = str(msg.get("content") or "").strip()
    if not texto:
        raise RuntimeError("el modelo con vision no respondio nada (revisa que tenga la vision activada en el panel)")
    return {"texto": texto}


async def transcribir_archivo(f: Path, a: float, b: float | None, aviso, idioma: str = "") -> str:
    segs = await segmentos_habla(f, a, b, aviso, idioma)
    return "\n".join(f"[{hms(x[0])}] {x[2]}" for x in segs)


async def segmentos_habla(f: Path, a: float, b: float | None, aviso, idioma: str = "") -> list[tuple[float, float, str]]:
    """[(inicio, fin, texto)] en segundos absolutos del archivo (Whisper de 'habla', por trozos de 5 min). Sin idioma lo
    detecta en el primer trozo y usa ese en los demas (que un trozo con musica no cambie de idioma a la mitad)."""
    idioma = (idioma or "auto").lower()[:4]
    dur = info(f)["duracion"]
    b = b if b is not None else dur
    trozos = []
    t = a
    while t < b - 0.5:
        trozos.append((t, min(b, t + TROZO_TRANSCRIPCION)))
        t += TROZO_TRANSCRIPCION
    segs_out: list[tuple[float, float, str]] = []
    tmp = carpeta() / "_tmp"
    tmp.mkdir(exist_ok=True)
    async with httpx.AsyncClient(timeout=httpx.Timeout(1800, connect=10)) as cli:
        for k, (ini, fin) in enumerate(trozos, 1):
            aviso(f"Transcribiendo {k}/{len(trozos)} ({hms(ini)} - {hms(fin)})...")
            wav = tmp / f"t_{uuid.uuid4().hex[:8]}.wav"
            await asyncio.to_thread(ffmpeg, "-ss", f"{ini:.3f}", "-i", f, "-t", f"{fin - ini:.3f}", "-vn", "-ac", "1",
                                    "-ar", "16000", "-c:a", "pcm_s16le", wav)
            try:
                r = await cli.post(D["url_transcribir"], files={"file": (wav.name, wav.read_bytes(), "audio/wav")},
                                   data={"model": "whisper-1", "response_format": "verbose_json", "language": idioma})
            finally:
                try:
                    wav.unlink()
                except OSError:
                    pass
            if r.status_code != 200:
                raise RuntimeError(f"la transcripcion fallo ({r.status_code}): {r.text[:300]}")
            try:
                j = r.json()
            except Exception:
                j = {"text": r.text}
            segs = j.get("segments") or []
            if idioma == "auto" and segs and j.get("language"):
                idioma = str(j["language"])
            if segs:
                for s in segs:
                    txt = str(s.get("text", "")).strip()
                    if txt:
                        segs_out.append((ini + float(s.get("start", 0)), ini + float(s.get("end", 0)), txt))
            elif str(j.get("text", "")).strip():
                segs_out.append((ini, fin, str(j["text"]).strip()))
    return segs_out


def mejor_tramo(segs: list, maximo: float = 20.0, pausa: float = 1.2) -> tuple[float, float, str] | None:
    """Tramo de habla continua (pausas cortas entre frases) mas largo, hasta 'maximo' segundos."""
    mejor = None
    for i in range(len(segs)):
        ini, fin, textos = segs[i][0], segs[i][1], [segs[i][2]]
        for j in range(i + 1, len(segs)):
            if segs[j][0] - segs[j - 1][1] > pausa or segs[j][1] - ini > maximo:
                break
            fin = segs[j][1]
            textos.append(segs[j][2])
        if fin - ini > maximo:                       # una sola frase muy larga: se usa entera hasta el maximo
            fin = ini + maximo
        if mejor is None or (fin - ini) > (mejor[1] - mejor[0]):
            mejor = (ini, fin, " ".join(textos))
    return mejor


async def a_transcribir(d: dict, aviso) -> dict:
    f = resolver(d.get("archivo"))
    i = await asyncio.to_thread(info, f)
    if not i["audio"]:
        raise RuntimeError("ese archivo no tiene sonido: no hay nada que transcribir")
    a, b = tramo(d.get("inicio"), d.get("fin"), i["duracion"])
    texto = await transcribir_archivo(f, a, b, aviso, str(d.get("idioma") or ""))
    if not texto.strip() and separador_instalado():
        # 02-11: con una cancion Whisper no oye nada; el modelo probo 8 veces antes de pensar en separar la voz
        aviso("No se oye habla: separo la musica y vuelvo a escuchar...")
        voz, _ = await _separar(f, aviso)
        try:
            texto = await transcribir_archivo(voz, a, b, aviso, str(d.get("idioma") or ""))
        finally:
            shutil.rmtree(voz.parent, ignore_errors=True)
    if not texto.strip():
        raise RuntimeError("no se entendio nada de habla en ese audio, ni separando la musica si habia"
                           if separador_instalado() else "no se entendio nada de habla en ese audio")
    out = salida(f, "transcripcion", ".txt")
    out.write_text(texto, encoding="utf-8")
    return {"archivos": [entregar(out, "texto")], "texto": texto, "duracion": i["duracion"]}


async def a_clonar_voz(d: dict, aviso) -> dict:
    temporales: list[Path] = []
    try:
        return await _clonar_voz(d, aviso, temporales)
    finally:
        for t in temporales:
            shutil.rmtree(t, ignore_errors=True)


async def _clonar_voz(d: dict, aviso, temporales: list) -> dict:
    f = resolver(d.get("archivo"))
    nombre = re.sub(r"[^\w\-@ ]", "", str(d.get("nombre") or "")).strip().replace(" ", "_")[:40]
    if not nombre:
        raise RuntimeError("dale un nombre a la voz")
    emocion = re.sub(r"[^\w\-]", "", str(d.get("emocion") or "").strip().lower().replace(" ", "_"))[:20]
    if emocion and "@" not in nombre:
        # otra muestra de una voz que ya existe, con otra emocion (el servidor de voz la usa con estilo=<emocion>)
        nombre = f"{nombre}@{emocion}"
    if nombre in D["voces_predefinidas"]:
        raise RuntimeError("ese nombre es de una voz predefinida; elige otro")
    i = await asyncio.to_thread(info, f)
    if not i["audio"]:
        raise RuntimeError("ese archivo no tiene sonido")
    a = segundos(d.get("inicio"))
    b = segundos(d.get("fin"))
    texto_auto = ""
    fuente = f                               # de donde sale la muestra: el archivo, o su voz sola si traia musica
    if a is None and b is None:              # sin tramo: escucha todo y elige el mejor tramo de habla continua
        aviso("Buscando el mejor tramo de voz...")
        segs = await segmentos_habla(f, 0.0, min(i["duracion"], 600.0), aviso)
        tramo_ok = mejor_tramo(segs, float(d.get("maximo") or 20))
        if (not tramo_ok or tramo_ok[1] - tramo_ok[0] < 3) and separador_instalado():
            aviso("No se oye habla clara: separo la musica y vuelvo a buscar...")
            fuente, _ = await _separar(f, aviso)
            temporales.append(fuente.parent)
            segs = await segmentos_habla(fuente, 0.0, min(i["duracion"], 600.0), aviso)
            tramo_ok = mejor_tramo(segs, float(d.get("maximo") or 20))
        if not tramo_ok or tramo_ok[1] - tramo_ok[0] < 3:
            raise RuntimeError("no encontre un tramo de al menos 3 s de habla clara, ni separando la musica si habia"
                               if separador_instalado() else "no encontre un tramo de al menos 3 s de habla clara")
        a, b, texto_auto = max(0.0, tramo_ok[0] - 0.1), min(i["duracion"], tramo_ok[1] + 0.25), tramo_ok[2]
    a = a or 0.0
    if b is None:
        b = min(i["duracion"], a + 20)
    if b - a < 3:
        raise RuntimeError("necesito al menos 3 segundos de voz (lo ideal: 10 a 20 s de una sola persona, sin musica)")
    b = min(b, a + 30)
    voces = D["voz_dir"]() / "voces"
    voces.mkdir(parents=True, exist_ok=True)
    if any(x.suffix.lower() in EXT_AUDIO for x in voces.glob(f"{nombre}.*")) and not d.get("reemplazar"):
        raise RuntimeError(f"ya existe una voz '{nombre}'; usa otro nombre o reemplazar=true")
    out = voces / f"{nombre}.wav"
    aviso("Recortando la muestra de voz...")
    await asyncio.to_thread(ffmpeg, "-ss", f"{a:.3f}", "-i", fuente, "-t", f"{b - a:.3f}", "-vn", "-ac", "1", "-ar", "24000",
                            "-af", "highpass=f=70,loudnorm=I=-18:TP=-2", "-c:a", "pcm_s16le", out)
    aviso("Escuchando lo que dice (para clonar mejor)...")
    try:                                     # se transcribe el recorte final: el texto calza exacto con el audio
        texto = " ".join(x[2] for x in await segmentos_habla(out, 0, None, aviso)).strip()
    except Exception:
        texto = texto_auto
    (voces / f"{nombre}.json").write_text(json.dumps({"texto": texto, "descripcion": f"clonada de {f.name}"},
                                                     ensure_ascii=False), encoding="utf-8")
    D["evento"](f"Voz clonada desde {f.name}: {nombre}")
    copia = salida(f, f"muestra_voz_{nombre}", ".wav")
    shutil.copy2(out, copia)
    return {"archivos": [entregar(copia, "audio")],
            "texto": f"Voz '{nombre}' guardada ({b - a:.0f} s de muestra, tramo {hms(a)}-{hms(b)}"
                     f"{', con la musica separada: si era canto o rap puede sonar menos natural' if fuente != f else ''}). "
                     f"Lo que dice: {texto[:300] or '(no se entendio)'}"}


def a_borrar_voz(d: dict, aviso) -> dict:
    """Mueve una voz propia a voces\\_papelera (se puede recuperar moviendola de vuelta)."""
    nombre = str(d.get("nombre") or "").strip()
    voces = D["voz_dir"]() / "voces"
    archivos = [x for x in voces.glob("*") if x.is_file() and x.stem.lower() == nombre.lower()]
    if not archivos:
        existentes = sorted({x.stem for x in voces.glob("*") if x.suffix.lower() in EXT_AUDIO})
        raise RuntimeError(f"no existe la voz '{nombre}'. Voces propias: {', '.join(existentes) or 'ninguna'}")
    papelera = voces / "_papelera"
    papelera.mkdir(exist_ok=True)
    marca = time.strftime("%Y%m%d_%H%M%S")
    for x in archivos:
        shutil.move(str(x), str(papelera / f"{x.stem}_{marca}{x.suffix}"))
    for x in (voces / "_ref").glob(f"{archivos[0].stem}_*"):
        shutil.move(str(x), str(papelera / f"{x.stem}_{marca}{x.suffix}"))
    D["evento"](f"Voz movida a la papelera: {archivos[0].stem}")
    return {"texto": f"Voz '{archivos[0].stem}' borrada (quedo en voz/voces/_papelera por si la quieres "
                     "recuperar)."}


async def a_hablar(d: dict, aviso) -> dict:
    texto = str(d.get("texto") or "").strip()
    if not texto:
        raise RuntimeError("falta el texto que hay que decir")
    voz = str(d.get("voz") or "").strip() or "Serena"
    res = await D["pedir_voz"]("/tts", {"segmentos": [{"texto": texto, "voz": voz}], "idioma": d.get("idioma") or "es"},
                               aviso)
    archivo = res.get("archivo")
    if not archivo:
        raise RuntimeError("el servidor de voz no devolvio audio")
    origen = D["voz_dir"]() / "salidas" / Path(archivo).name
    if not origen.is_file():
        raise RuntimeError(f"no encuentro el audio generado ({origen})")
    copia = salida(Path(f"voz_{voz}"), "habla", origen.suffix.lower() or ".wav")
    shutil.copy2(origen, copia)
    return {"archivos": [entregar(copia, "audio")],
            "texto": f"Audio con la voz '{voz}' ({res.get('segundos', '?')} s)"}


# ---------------------------------------------------------------- audio en su lugar y doblaje
async def _voces_separadas(segmentos: list[dict], idioma: str, aviso) -> list[tuple[Path, float]]:
    """Un audio por segmento ({texto, voz, estilo}), en una sola pasada del servidor de voz: [(archivo, segundos)]."""
    res = await D["pedir_voz"]("/tts", {"segmentos": segmentos, "idioma": idioma or "es", "separados": True}, aviso)
    lista = res.get("archivos")
    if not lista or len(lista) != len(segmentos):
        raise RuntimeError("el servidor de voz no devolvio un audio por frase (reinicia la voz: 'klem reiniciar')")
    return [(D["voz_dir"]() / "salidas" / Path(x["archivo"]).name, float(x["segundos"])) for x in lista]


def _separar_dir() -> Path:
    return D["carpeta_ia"]("separarDir", "separar")


def separador_instalado() -> bool:
    b = _separar_dir()
    return D["python_servicio"]("separar", b).is_file() and (b / "separar_voz.py").is_file()


async def _separar(f: Path, aviso) -> tuple[Path, Path]:
    """(voz.wav, fondo.wav) de un audio o video, con Demucs en la tarjeta (40 s de audio en ~7 s)."""
    if not separador_instalado():
        raise RuntimeError("falta el separador de voz: bash linux/instalar-multimedia.sh separar")
    b = _separar_dir()
    nuevo = D["klem"] / "servicios" / "separar_voz.py"           # que la copia del disco de datos no quede vieja
    if nuevo.is_file() and nuevo.read_bytes() != (b / "separar_voz.py").read_bytes():
        shutil.copy2(nuevo, b / "separar_voz.py")
    tmp = carpeta() / "_tmp" / f"sep_{uuid.uuid4().hex[:8]}"
    tmp.mkdir(parents=True)
    wav = tmp / "entrada.wav"
    await asyncio.to_thread(ffmpeg, "-i", f, "-vn", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", wav)
    async with D["tarjeta_libre"]("separar voz"):
        aviso("Separando la voz de la musica y los efectos (Demucs)...")
        r = await asyncio.to_thread(subprocess.run, [str(D["python_servicio"]("separar", b)), str(b / "separar_voz.py"),
                                                     str(wav), str(tmp)],
                                    capture_output=True, text=True, errors="replace", env=dict(os.environ, TORCH_HOME=str(b / "torch")))
    wav.unlink(missing_ok=True)
    if r.returncode != 0 or not (tmp / "fondo.wav").is_file():
        raise RuntimeError("el separador fallo: " + (r.stderr or r.stdout or "")[-400:])
    return tmp / "voz.wav", tmp / "fondo.wav"


async def a_separar_voz(d: dict, aviso) -> dict:
    """Separa la voz del resto. Entrega la voz sola, el fondo sin voces y, si era un video, el video sin voces."""
    f = resolver(d.get("archivo"))
    if not (await asyncio.to_thread(info, f))["audio"]:
        raise RuntimeError("ese archivo no tiene sonido")
    voz, fondo = await _separar(f, aviso)
    salidas = []
    for origen, sufijo in ((voz, "solo_voz"), (fondo, "sin_voz")):
        out = salida(f, sufijo, ".mp3")
        await asyncio.to_thread(ffmpeg, "-i", origen, "-c:a", "libmp3lame", "-q:a", "2", out)
        salidas.append(entregar(out, "audio"))
    if (await asyncio.to_thread(info, f))["video"]:
        out = salida(f, "sin_voz", ".mp4")
        await asyncio.to_thread(ffmpeg, "-i", f, "-i", fondo, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac",
                                "-b:a", "192k", "-shortest", out)
        salidas.append(entregar(out))
    shutil.rmtree(voz.parent, ignore_errors=True)
    return {"archivos": salidas, "texto": "Separado: la voz sola, el fondo sin voces" + (" y el video sin voces" if len(salidas) > 2 else "")}


# ---------------------------------------------------------------- cantar con otra voz (RVC, con Applio: linux/instalar-multimedia.sh rvc)
# clonar_voz + leer_en_voz_alta leen texto. Esto toma una voz que ya canta y la convierte: conserva melodia y ritmo.
RVC_EPOCAS = 200                                 # 02-11, 5:50 min de audio, RTX 5060: 200 epocas = 18 min


def _rvc_base() -> Path:
    return D["carpeta_ia"]("rvcDir", "rvc")


def voces_rvc() -> dict:
    """{nombre: (modelo.pth, indice)} de las voces ya entrenadas, con su ultimo modelo guardado."""
    salida_v = {}
    logs = _rvc_base() / "Applio" / "logs"
    for carpeta_v in sorted(logs.glob("*")) if logs.is_dir() else []:
        indices = sorted(carpeta_v.glob("*.index"))
        modelos = sorted(carpeta_v.glob(f"{carpeta_v.name}_*e_*s.pth"), key=lambda x: x.stat().st_mtime)
        if indices and modelos:
            salida_v[carpeta_v.name] = (modelos[-1], indices[-1])
    return salida_v


async def _rvc(aviso_txt: str, aviso, *args) -> None:
    b = _rvc_base()
    python = D["python_servicio"]("rvc", b)
    if not python.is_file() or not (b / "Applio" / "core.py").is_file():
        raise RuntimeError("falta RVC: bash linux/instalar-multimedia.sh rvc")
    aviso(aviso_txt)
    r = await asyncio.to_thread(subprocess.run, [str(python), "core.py", *map(str, args)], cwd=str(b / "Applio"),
                                capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"RVC fallo en {args[0]}: " + (r.stderr or r.stdout or "")[-400:])


async def a_cambiar_voz(d: dict, aviso) -> dict:
    """Pone otra voz en una cancion: separa la voz, la convierte con el modelo entrenado y la vuelve a unir con la musica."""
    f = resolver(d.get("archivo"))
    if not (await asyncio.to_thread(info, f))["audio"]:
        raise RuntimeError("ese archivo no tiene sonido")
    voces = voces_rvc()
    nombre = str(d.get("voz") or d.get("nombre") or "").strip().lower()
    if not nombre and len(voces) == 1:
        nombre = next(iter(voces))
    if nombre not in voces:
        raise RuntimeError(f"no hay una voz entrenada llamada '{nombre}'. Entrenadas: {', '.join(voces) or 'ninguna'}. "
                           "Se crea con entrenar_voz (clonar_voz no sirve para cantar)")
    tono = max(-24, min(24, int(float(d.get("tono") or 0))))
    pth, indice = voces[nombre]
    voz, fondo = await _separar(f, aviso)
    try:
        convertida = voz.parent / "convertida.wav"
        async with D["tarjeta_libre"]("cambiar voz"):
            await _rvc(f"Cantando con la voz de {nombre}...", aviso, "infer", "--input-path", voz, "--output-path", convertida,
                       "--pth-path", pth, "--index-path", indice, "--pitch", tono, "--f0-method", "rmvpe", "--index-rate", "0.5",
                       "--protect", "0.33", "--export-format", "WAV")
        if not convertida.is_file():
            raise RuntimeError("RVC no dejo el audio convertido")
        aviso("Uniendo la voz con la musica...")
        cancion = salida(f, f"voz_{nombre}", ".mp3")
        await asyncio.to_thread(ffmpeg, "-i", convertida, "-i", fondo, "-filter_complex",
                                "amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.95", "-c:a", "libmp3lame", "-q:a", "2", cancion)
        solo = salida(f, f"solo_voz_{nombre}", ".mp3")
        await asyncio.to_thread(ffmpeg, "-i", convertida, "-c:a", "libmp3lame", "-q:a", "2", solo)
        salidas = [entregar(cancion, "audio"), entregar(solo, "audio")]
        if (await asyncio.to_thread(info, f))["video"]:
            video = salida(f, f"voz_{nombre}", ".mp4")
            await asyncio.to_thread(ffmpeg, "-i", f, "-i", cancion, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac",
                                    "-b:a", "192k", "-shortest", video)
            salidas.append(entregar(video))
    finally:
        shutil.rmtree(voz.parent, ignore_errors=True)
    return {"archivos": salidas, "texto": f"Listo: la cancion con la voz de {nombre} y esa voz sola (tono {tono:+d}). Si suena muy aguda o "
                                          "muy grave, repite con tono=-12 o tono=12; cuentale al usuario que el parecido depende del entrenamiento."}


async def a_entrenar_voz(d: dict, aviso) -> dict:
    """Entrena una voz para cambiar_voz con uno o varios audios o videos de esa persona, en un solo entrenamiento.
    Ocupa la tarjeta: unos 18 min con 6 min de audio."""
    nombre = re.sub(r"[^\w\-]", "", str(d.get("nombre") or d.get("voz") or "").strip().lower().replace(" ", "_"))[:40]
    if not nombre:
        raise RuntimeError("dale un nombre a la voz")
    pedidos = d.get("archivos") or [d.get("archivo")]
    pedidos = pedidos if isinstance(pedidos, list) else [pedidos]
    archivos = [resolver(x) for x in pedidos]
    total = 0.0
    for f in archivos:
        i = await asyncio.to_thread(info, f)
        if not i["audio"]:
            raise RuntimeError(f"{f.name} no tiene sonido")
        total += i["duracion"]
    if total < 60:
        raise RuntimeError(f"con {total:.0f} s no alcanza: hace falta al menos 1 minuto, ideal 10, de una sola persona")
    b = _rvc_base()
    previa = b / "Applio" / "logs" / nombre
    if previa.exists() and not d.get("reemplazar"):
        raise RuntimeError(f"ya existe la voz '{nombre}'; usa otro nombre o reemplazar=true")
    datos = b / "datos" / nombre
    datos.mkdir(parents=True, exist_ok=True)
    for k, f in enumerate(archivos, 1):
        wav = datos / f"{f.stem[:50]}_{uuid.uuid4().hex[:6]}.wav"
        if d.get("separar", True) in (False, "false"):
            await asyncio.to_thread(ffmpeg, "-i", f, "-vn", "-ac", "1", "-ar", "44100", wav)
        else:
            aviso(f"Sacando la voz del archivo {k} de {len(archivos)}...")
            voz, _ = await _separar(f, aviso)
            try:
                await asyncio.to_thread(ffmpeg, "-i", voz, "-ac", "1", "-ar", "44100", wav)
            finally:
                shutil.rmtree(voz.parent, ignore_errors=True)
    if previa.exists():                          # no se borra: el modelo anterior queda aparte
        papelera = b / "_papelera"
        papelera.mkdir(exist_ok=True)
        shutil.move(str(previa), str(papelera / f"{nombre}_{time.strftime('%Y%m%d_%H%M%S')}"))
    epocas = max(50, min(int(d.get("epocas") or RVC_EPOCAS), 500))
    async with D["tarjeta_libre"]("entrenar voz"):
        await _rvc("Preparando el audio...", aviso, "preprocess", "--model-name", nombre, "--dataset-path", datos, "--sample-rate", 40000,
                   "--cpu-cores", 8, "--cut-preprocess", "Automatic")
        await _rvc("Sacando las caracteristicas de la voz...", aviso, "extract", "--model-name", nombre, "--sample-rate", 40000,
                   "--f0-method", "rmvpe", "--cpu-cores", 8, "--gpu", 0, "--embedder-model", "contentvec")
        await _rvc(f"Entrenando {epocas} epocas (con 6 min de audio, 200 epocas tardan unos 18 min)...", aviso, "train", "--model-name", nombre,
                   "--sample-rate", 40000, "--total-epoch", epocas, "--save-every-epoch", 50, "--save-only-latest",
                   "--save-every-weights", "--batch-size", 8, "--gpu", 0)
    if nombre not in voces_rvc():
        raise RuntimeError("el entrenamiento termino sin dejar un modelo")
    return {"archivos": [], "texto": f"Voz '{nombre}' entrenada con {len(archivos)} archivo(s), {total / 60:.1f} min, {epocas} epocas. Ya se puede usar con cambiar_voz."}


def _montar(video: Path, pistas: list[dict], volumen_original: float, atenuar: bool, out: Path,
            fondo: Path | None = None) -> None:
    """pistas: [{archivo, inicio (s), volumen, tempo}]. Pone cada audio en su segundo del video. Con 'atenuar', el
    sonido original baja solo mientras suenan las voces (sidechain) y vuelve despues. 'fondo': otro audio en vez del
    sonido del video (el doblaje usa el fondo sin la voz original)."""
    i = info(video)
    args, filtros, voces = ["-i", video], [], []
    original = "0:a"
    if fondo:
        args += ["-i", fondo]
        original, i = "1:a", dict(i, audio=True)
    base = len(args) // 2 - 1                  # indice de la primera pista (despues del video y del fondo)
    for k, p in enumerate(pistas, base + 1):
        args += ["-i", p["archivo"]]
        ms = max(0, int(float(p.get("inicio") or 0) * 1000))
        tempo = min(2.0, max(0.5, float(p.get("tempo") or 1.0)))
        filtros.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo"
                       + (f",atempo={tempo:.3f}" if abs(tempo - 1) > 0.01 else "")
                       + f",adelay={ms}|{ms},volume={float(p.get('volumen', 1.0)):.2f}[v{k}]")
        voces.append(f"[v{k}]")
    filtros.append("".join(voces) + f"amix=inputs={len(voces)}:duration=longest:dropout_transition=0:normalize=0[voz]")
    if i["audio"] and volumen_original > 0:
        filtros.append(f"[{original}]aresample=48000,aformat=channel_layouts=stereo,volume={volumen_original:.2f}[orig]")
        if atenuar:
            filtros += ["[voz]asplit=2[voz1][voz2]",
                        "[orig][voz2]sidechaincompress=threshold=0.03:ratio=10:attack=15:release=350[fondo]",
                        "[fondo][voz1]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]"]
        else:
            filtros.append("[orig][voz]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]")
    else:
        filtros.append("[voz]apad[a]")
    ffmpeg(*args, "-filter_complex", ";".join(filtros), "-map", "0:v", "-map", "[a]", "-t", f"{i['duracion']:.3f}",
           "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", out)


async def a_montar_audio(d: dict, aviso) -> dict:
    """Pone voces y audios en el segundo que se pida. pistas: [{inicio, texto + voz (+ estilo) | audio, volumen}]."""
    v = resolver(d.get("video") or d.get("archivo"))
    pistas_in = d.get("pistas") or []
    if isinstance(pistas_in, str):
        pistas_in = json.loads(pistas_in)
    if not pistas_in:
        raise RuntimeError("faltan las pistas: [{inicio, texto, voz} o {inicio, audio}]")
    con_texto = [p for p in pistas_in if str(p.get("texto") or "").strip()]
    if con_texto:
        aviso(f"Generando {len(con_texto)} voces...")
        hechas = await _voces_separadas([{"texto": str(p["texto"]), "voz": str(p.get("voz") or d.get("voz") or ""),
                                          "estilo": str(p.get("estilo") or "")} for p in con_texto], d.get("idioma"), aviso)
        for p, (f, _) in zip(con_texto, hechas):
            p["audio_generado"] = f
    pistas = []
    for p in pistas_in:
        f = p.get("audio_generado") or (resolver(p["audio"]) if p.get("audio") else None)
        if f:
            pistas.append({"archivo": f, "inicio": segundos(p.get("inicio")) or 0.0, "volumen": p.get("volumen", 1.0)})
    vol = float(d.get("volumen_original") if d.get("volumen_original") not in (None, "") else 1.0)
    out = salida(v, "montado", ".mp4")
    aviso("Mezclando...")
    await asyncio.to_thread(_montar, v, pistas, vol, bool(d.get("atenuar", True)), out)
    return {"archivos": [entregar(out)], "texto": f"Video con {len(pistas)} audios en su lugar"
            + (" (el sonido original baja mientras hablan)" if d.get("atenuar", True) and vol > 0 else "")}


async def _traducir(textos: list[str], idioma: str, aviso) -> list[str]:
    """Traduce las frases con el modelo cargado (o el de chat), corto y natural para que entren en el mismo tiempo."""
    aviso(f"Traduciendo {len(textos)} frases...")
    salida_t: list[str] = []
    for k in range(0, len(textos), 40):              # de a 40: que la respuesta no se corte
        lote = textos[k:k + 40]
        pedido = (f"Traduce cada frase al idioma '{idioma}' para un doblaje: natural, hablado y de largo parecido "
                  "al original (tiene que decirse en el mismo tiempo). Responde SOLO un arreglo JSON de strings, uno "
                  "por frase y en el mismo orden.\n" + json.dumps(lote, ensure_ascii=False))
        cfg = D["leer_config"]()
        async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=10)) as cli:
            # tool_choice none: sin herramientas ni consultas a otros modelos (26-10 Bonsai le pidio al revisor que
            # revisara la traduccion y una tarea de segundos se fue a minutos)
            r = await cli.post(D["url_chat"], json={"model": cfg.get("modeloTraduccion", ""), "temperature": 0.3,
                                                     "max_tokens": 6000, "messages": [{"role": "user", "content": pedido}],
                                                     "tool_choice": "none", "chat_template_kwargs": {"enable_thinking": False}})
        txt = r.json()["choices"][0]["message"]["content"] if r.status_code == 200 else ""
        m = re.search(r"\[.*\]", txt, re.S)
        try:
            trad = [str(x) for x in json.loads(m.group(0))] if m else []
        except ValueError:
            trad = []
        if len(trad) != len(lote):
            raise RuntimeError(f"la traduccion no devolvio {len(lote)} frases (devolvio {len(trad)}); prueba de nuevo")
        salida_t += trad
    return salida_t


def _srt(frases: list[tuple[float, float, str]]) -> str:
    def t(s: float) -> str:
        ms = int(round(s * 1000))
        return f"{ms // 3600000:02d}:{ms % 3600000 // 60000:02d}:{ms % 60000 // 1000:02d},{ms % 1000:03d}"
    return "\n".join(f"{n}\n{t(a)} --> {t(b)}\n{x}\n" for n, (a, b, x) in enumerate(frases, 1))


async def a_doblar(d: dict, aviso) -> dict:
    """Dobla un video con otra voz (y otro idioma si se pide), cada frase en su segundo. Whisper da los tiempos de cada
    frase; si la voz nueva tarda mas que el hueco hasta la siguiente, se acelera un poco (hasta velocidad_maxima)."""
    v = resolver(d.get("video") or d.get("archivo"))
    voz = str(d.get("voz") or "").strip()
    if not voz:
        raise RuntimeError("falta la voz (una guardada, ej. goku_latino, o una predefinida, ej. Serena)")
    i = await asyncio.to_thread(info, v)
    if not i["audio"]:
        raise RuntimeError("ese video no tiene sonido: no hay nada que doblar (para poner voces usa montar_audio)")
    # 1. separar la voz original de la musica y los efectos: el doblaje va sobre el fondo limpio (sin la voz de antes) y
    #    Whisper transcribe la voz sola (mas preciso). Sin el separador instalado: la voz original queda de fondo bajita.
    voz_sola = fondo = None
    if d.get("separar", True) and separador_instalado():
        try:
            voz_sola, fondo = await _separar(v, aviso)
        except Exception as e:
            aviso(f"No pude separar la voz ({e}); sigo con el audio original de fondo")
    segs = await segmentos_habla(voz_sola or v, 0.0, None, aviso, str(d.get("idioma_origen") or ""))
    if not segs:
        raise RuntimeError("no encontre habla en el video")
    textos = [s[2] for s in segs]
    if d.get("idioma"):
        textos = await _traducir(textos, str(d["idioma"]), aviso)
    estilo = str(d.get("estilo") or "")
    aviso(f"Generando {len(textos)} frases con la voz {voz}...")
    hechas = await _voces_separadas([{"texto": t, "voz": voz, "estilo": estilo} for t in textos],
                                    str(d.get("idioma") or d.get("idioma_origen") or "es"), aviso)
    # sin silencios al principio y al final de cada frase: alargaban la frase y la empujaban contra la siguiente
    aviso("Ajustando los tiempos...")
    recortadas = []
    for f, _ in hechas:
        r = f.with_name(f.stem + "_rec.wav")
        await asyncio.to_thread(ffmpeg, "-i", f, "-af", "silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
                                "silenceremove=start_periods=1:start_threshold=-45dB,areverse", r)
        recortadas.append((r, (await asyncio.to_thread(info, r))["duracion"]))
    maxv = min(2.0, max(1.0, float(d.get("velocidad_maxima") or 1.35)))
    pausa = 0.2                     # minimo entre dos frases: nunca se pisan, aunque haya que correr una un poco
    pistas, frases, aceleradas, corridas = [], [], 0, 0
    fin_anterior = 0.0
    for k, ((a, b, _), (f, dur)) in enumerate(zip(segs, recortadas)):
        inicio = max(a, fin_anterior + pausa if k else a)    # si la anterior se alargo, esta espera a que termine
        corridas += inicio > a + 0.05
        hasta = segs[k + 1][0] if k + 1 < len(segs) else i["duracion"]
        hueco = max(0.3, hasta - inicio - pausa)
        tempo = 1.0
        if dur > hueco:
            tempo = min(maxv, dur / hueco)
            aceleradas += 1
        fin_anterior = inicio + dur / tempo
        pistas.append({"archivo": f, "inicio": inicio, "tempo": tempo})
        frases.append((inicio, fin_anterior, textos[k]))
    # con el fondo separado no hay voz original que tapar: musica y efectos a volumen normal
    vol = float(d.get("volumen_original") if d.get("volumen_original") not in (None, "") else (1.0 if fondo else 0.25))
    out = salida(v, "doblado", ".mp4")
    aviso("Mezclando el doblaje...")
    await asyncio.to_thread(_montar, v, pistas, vol, True, out, fondo)
    if fondo:
        shutil.rmtree(fondo.parent, ignore_errors=True)
    subs = out.with_suffix(".srt")
    subs.write_text(_srt(frases), encoding="utf-8")
    nota = f"{len(pistas)} frases con la voz {voz}" + (f", traducidas a {d['idioma']}" if d.get("idioma") else "")
    nota += ", sobre la musica y efectos sin la voz original" if fondo else ", con la voz original de fondo bajita"
    if aceleradas:
        nota += f"; {aceleradas} se aceleraron para entrar en su tiempo"
    if corridas:
        nota += (f"; {corridas} empiezan un poco despues que en el original para no pisar a la anterior (sube "
                 "velocidad_maxima o pide una traduccion mas corta si se nota)")
    D["evento"](f"Doblaje listo: {out.name} ({nota})")
    return {"archivos": [entregar(out), entregar(subs, "archivo")], "texto": f"Video doblado: {nota}. Con subtitulos .srt."}


# ---------------------------------------------------------------- 3D (Trellis.2 en ComfyUI)
# caras de la malla final, textura, mapa normal, oclusion y "forma": resolucion a la que se decodifica la forma (nodo 94).
# La forma iba fija en 1536: en Linux no cabe en 8 GB (el driver de Windows usaba RAM cuando se llenaba la tarjeta y
# aqui se cae con "out of memory" en decode_shape_slat). Si una calidad alta no cabe, se reintenta sola con 1024.
CALIDAD_3D = {
    "juego": {"caras": 40000, "textura": 2048, "normal": 1024, "ao": 1024, "forma": 1024},
    "media": {"caras": 150000, "textura": 2048, "normal": 2048, "ao": 1024, "forma": 1280},
    "alta": {"caras": 700000, "textura": 4096, "normal": 2048, "ao": 1024, "forma": 1536},
}


async def a_modelo_3d(d: dict, aviso) -> dict:
    wf_ruta = D["klem"] / "workflows-3d" / "trellis2.json"
    if not wf_ruta.exists():
        raise RuntimeError("falta workflows-3d/trellis2.json")
    img = resolver(d.get("imagen") or d.get("archivo")) if (d.get("imagen") or d.get("archivo")) else \
        D["klem"] / "comfy-workflows" / "_ultima_imagen.png"
    if not img.is_file() or img.suffix.lower() not in EXT_IMAGEN:
        raise RuntimeError("necesito una imagen (adjunta una o genera una primero con la herramienta de imagenes)")
    cal = CALIDAD_3D.get(str(d.get("calidad") or "juego").lower(), CALIDAD_3D["juego"])
    wf = json.loads(wf_ruta.read_text(encoding="utf-8"))
    wf["186"]["inputs"]["target_face_count"] = cal["caras"]
    wf["288"]["inputs"]["value"] = cal["textura"]
    wf["224"]["inputs"]["resolution"] = cal["normal"]
    wf["233"]["inputs"]["resolution"] = cal["ao"]
    semilla = int(d.get("semilla") or int(time.time()) % 100000)
    for k in ("3", "12", "18", "23"):
        wf[k]["inputs"]["seed"] = semilla + int(k)
    base = D["comfy_url"]
    t0 = time.monotonic()
    async with D["tarjeta_libre"]("modelo 3D"):
        aviso("Abriendo ComfyUI...")
        await D["asegurar_comfy"]()
        async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=10)) as cli:
            r = await cli.post(f"{base}/upload/image", data={"overwrite": "true", "type": "input"},
                               files={"image": (f"klem3d_{uuid.uuid4().hex[:8]}{img.suffix.lower()}", img.read_bytes(),
                                                "application/octet-stream")})
            r.raise_for_status()
            sub = r.json()
            wf["122"]["inputs"]["image"] = (sub["subfolder"] + "/" if sub.get("subfolder") else "") + sub["name"]
            formas = [cal["forma"]] + ([1024] if cal["forma"] > 1024 else [])
            for n_forma, forma in enumerate(formas):
                wf["94"]["inputs"]["target_resolution"] = forma
                r = await cli.post(f"{base}/prompt", json={"prompt": wf, "client_id": "orquestador-3d"})
                if r.status_code != 200:
                    texto = r.text
                    if "not in" in texto and ("trellis" in texto or "dino" in texto or "birefnet" in texto):
                        raise RuntimeError("faltan los modelos de Trellis.2: corre: bash linux/instalar-extras.sh modelo-3d y reinicia ComfyUI")
                    raise RuntimeError("ComfyUI rechazo el trabajo: " + texto[:500])
                pid = r.json()["prompt_id"]
                fin = time.monotonic() + 40 * 60
                h = None
                while time.monotonic() < fin:
                    await asyncio.sleep(3)
                    try:
                        h = (await cli.get(f"{base}/history/{pid}")).json().get(pid)
                    except Exception:
                        continue
                    st = (h or {}).get("status") or {}
                    if h and (st.get("completed") or st.get("status_str") in ("success", "error")):
                        break
                    aviso(f"Creando el modelo 3D... {int(time.monotonic() - t0)} s")
                st = (h or {}).get("status") or {}
                if h and st.get("status_str") != "error":
                    break
                msgs = [m[1].get("exception_message", "") for m in st.get("messages", []) if m and m[0] == "execution_error"]
                if msgs and "out of memory" in msgs[0] and n_forma + 1 < len(formas):
                    aviso(f"No cupo la forma a {forma}: reintento a {formas[n_forma + 1]}...")
                    try:
                        await cli.post(f"{base}/free", json={"unload_models": True, "free_memory": True})
                    except Exception:
                        pass
                    continue
                raise RuntimeError("ComfyUI fallo: " + (msgs[0][:400] if msgs else "se acabo el tiempo"))
            archivos = []
            for sal in (h.get("outputs") or {}).values():
                for lista in sal.values():
                    if isinstance(lista, list):
                        archivos += [x for x in lista if isinstance(x, dict) and
                                     str(x.get("filename", "")).lower().endswith(tuple(EXT_3D))]
            if not archivos:
                raise RuntimeError("ComfyUI termino pero no encontre el .glb")
            x = archivos[0]
            from urllib.parse import urlencode
            q = urlencode({"filename": x["filename"], "subfolder": x.get("subfolder", ""), "type": x.get("type", "output")})
            datos = (await cli.get(f"{base}/view?{q}")).content
            try:
                await cli.post(f"{base}/free", json={"unload_models": True, "free_memory": True})
            except Exception:
                pass
    out = salida(img, "3d", ".glb")
    out.write_bytes(datos)
    seg = int(time.monotonic() - t0)
    D["evento"](f"Modelo 3D listo en {seg} s ({out.name})")
    return {"archivos": [entregar(out, "3d")],
            "texto": f"Modelo 3D GLB con textura PBR ({cal['caras']} caras max, textura {cal['textura']}px) en {seg} s. "
                     "Se importa directo en Godot, Blender o Unity."}


# ---------------------------------------------------------------- mejorar video (SeedVR2, escalador con IA)
CALIDAD_ESCALAR = {"720": 720, "1080": 1080, "1440": 1440}


def _seedvr2_dir() -> Path:
    return D["carpeta_ia"]("seedvr2Dir", "seedvr2")


def _py_seedvr2(base: Path) -> Path:
    return D["python_servicio"]("seedvr2", base)


def seedvr2_instalado() -> bool:
    b = _seedvr2_dir()
    return _py_seedvr2(b).is_file() and (b / "app" / "inference_cli.py").is_file()


def _ultimo_video_generado() -> Path | None:
    base = D["carpeta_ia"]("freevideoDir", "FreeVideo") / "ComfyUI" / "output" / "FreeVideo"
    vids = [f for f in base.rglob("*.mp4") if "_papelera" not in f.parts] if base.is_dir() else []
    return max(vids, key=lambda f: f.stat().st_mtime) if vids else None


def _video_para_mejorar(d: dict) -> Path:
    if d.get("raiz") and d.get("ruta") and D.get("archivo_galeria"):
        f = D["archivo_galeria"](str(d["raiz"]), str(d["ruta"]))
        if not f:
            raise RuntimeError("no encuentro ese video en la galeria")
        return f
    a = str(d.get("archivo") or "").strip().replace("\\", "/")
    if a in ("ultimo_generado", "ultimo generado", "generado"):
        f = _ultimo_video_generado()
        if not f:
            raise RuntimeError("no hay videos generados con H3 todavia")
        return f
    if a.startswith("FreeVideo/"):
        f = D["carpeta_ia"]("freevideoDir", "FreeVideo") / "ComfyUI" / "output" / a
        if ".." in a or not f.is_file():
            raise RuntimeError("no encuentro ese video de FreeVideo")
        return f
    return resolver(a)


_FASES_SEEDVR2 = (("Encoding batch", "leyendo el video", 0, 15), ("Upscaling batch", "mejorando", 15, 85),
                  ("Decoding batch", "armando los cuadros", 85, 97))


def _progreso_seedvr2(log: Path, seg: float) -> str:
    """'mejorando 3/12 (40%) · 5 min · faltan ~7 min' a partir del registro de SeedVR2."""
    try:
        with open(log, "rb") as fh:
            fh.seek(max(0, log.stat().st_size - 20000))
            txt = fh.read().decode("utf-8", "replace")
    except OSError:
        return ""
    mejor = None
    for clave, nombre, a, b in _FASES_SEEDVR2:
        for m in re.finditer(clave + r" (\d+)/(\d+)", txt):
            mejor = (m.start(), nombre, a, b, int(m.group(1)), int(m.group(2)))
    if not mejor:
        return "cargando el modelo" if "Phase" in txt or "model" in txt.lower() else ""
    _, nombre, a, b, i, n = max([mejor], key=lambda x: x[0])
    pct = a + (b - a) * (i - 1) / max(1, n)
    if "Phase 4" in txt[txt.rfind("Decoding batch") if "Decoding batch" in txt else 0:]:
        nombre, pct = "terminando", 97
    linea = f"{nombre} {i}/{n} ({int(pct)}%) · {int(seg // 60)} min"
    if pct >= 20:
        linea += f" · faltan ~{max(1, round(seg * (100 - pct) / pct / 60))} min"
    return linea


async def a_mejorar_video(d: dict, aviso) -> dict:
    """Mejora un video (generado o real) con SeedVR2 3B: mas nitidez y detalle, y lo agranda (720/1080/1440 de lado corto)."""
    if not seedvr2_instalado():
        raise RuntimeError("el escalador de video no esta instalado: corre: bash linux/instalar-extras.sh escalador")
    f = _video_para_mejorar(d)
    if f.suffix.lower() not in EXT_VIDEO:
        raise RuntimeError("eso no es un video")
    inf = info(f)
    if not inf["video"]:
        raise RuntimeError("ese archivo no tiene imagen")
    res = CALIDAD_ESCALAR.get(str(d.get("resolucion") or "1080"), 1080)
    if inf["duracion"] > 60 and not d.get("largo"):
        raise RuntimeError(f"el video dura {inf['duracion']:.0f} s; con esta tarjeta tarda mucho (varios minutos por "
                           "cada 5 s). Recortalo primero o pide 'largo' para hacerlo igual")
    base = _seedvr2_dir()
    tmp = carpeta() / "_escalando"
    tmp.mkdir(exist_ok=True)
    crudo = tmp / f"{uuid.uuid4().hex[:8]}.mp4"
    args = [str(_py_seedvr2(base)), str(base / "app" / "inference_cli.py"), str(f),
            "--output", str(crudo), "--model_dir", str(base / "modelos"),
            "--dit_model", str(d.get("modelo") or "seedvr2_ema_3b-Q8_0.gguf"),
            "--resolution", str(res), "--batch_size", "5", "--color_correction", "lab",
            "--dit_offload_device", "cpu", "--vae_offload_device", "cpu", "--blocks_to_swap", "32",
            "--swap_io_components", "--vae_encode_tiled", "--vae_decode_tiled"]
    t0 = time.monotonic()
    log = tmp / "seedvr2.log"
    async with D["tarjeta_libre"]("mejorar video"):
        async with httpx.AsyncClient(timeout=10) as cli:          # que ComfyUI y FreeVideo suelten la tarjeta
            for url in (D.get("comfy_url"), "http://127.0.0.1:8189"):
                try:
                    await cli.post(f"{url}/free", json={"unload_models": True, "free_memory": True})
                except Exception:
                    pass
        aviso(f"Mejorando el video con SeedVR2 a {res}p (la primera vez carga el modelo)...")
        with open(log, "w", encoding="utf-8", errors="replace") as fl:
            entorno = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")   # SeedVR2 imprime emojis
            proc = subprocess.Popen(args, cwd=str(base / "app"), stdout=fl, stderr=subprocess.STDOUT, env=entorno,
                                    start_new_session=True)      # grupo propio: Detener cierra tambien a sus hijos
            _EN_CURSO.update(proc=proc, cancelado=False)
            while proc.poll() is None:
                await asyncio.sleep(5)
                prog = await asyncio.to_thread(_progreso_seedvr2, log, time.monotonic() - t0)
                aviso(f"Mejorando a {res}p: {prog}" if prog else
                      f"Mejorando a {res}p: preparando... {int(time.monotonic() - t0)} s")
    _EN_CURSO["proc"] = None
    if _EN_CURSO.get("cancelado"):
        _EN_CURSO["cancelado"] = False
        try:
            crudo.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError("detenido: lo cancelaste")
    if proc.returncode != 0 or not crudo.is_file():
        cola = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-6:]
        txt = " | ".join(cola)
        if "out of memory" in txt.lower():
            txt = "se quedo sin memoria de video; prueba con resolucion 720. " + txt
        raise RuntimeError("SeedVR2 fallo: " + txt[:700])
    aviso("Uniendo con el sonido original...")
    out = salida(f, f"mejorado_{res}p", ".mp4")
    await asyncio.to_thread(ffmpeg, "-i", crudo, "-i", f, "-map", "0:v:0", "-map", "1:a?", "-c:v", "libx264", "-crf",
                            "17", "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "copy", "-shortest",
                            "-movflags", "+faststart", out)
    try:
        crudo.unlink()
    except OSError:
        pass
    seg = int(time.monotonic() - t0)
    D["evento"](f"Video mejorado con SeedVR2 en {seg} s ({out.name})")
    nuevo = info(out)
    return {"archivos": [entregar(out, "video")],
            "texto": f"Video mejorado con SeedVR2 ({inf['resolucion']} -> {nuevo['resolucion']}) en {seg} s"}


def a_cancelar(d: dict, aviso) -> dict:
    """Detiene el proceso pesado que este corriendo (mejorar video)."""
    proc = _EN_CURSO.get("proc")
    if not proc or proc.poll() is not None:
        return {"texto": "no habia nada corriendo"}
    _EN_CURSO["cancelado"] = True
    import signal
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        proc.kill()
    D["evento"]("Mejorar video: detenido por el usuario")
    return {"texto": "detenido"}


def a_descargar(d: dict, aviso) -> dict:
    """Baja un video o audio de YouTube y otros sitios (yt-dlp) para transcribirlo, recortarlo, clonar una voz..."""
    url = str(d.get("url") or d.get("archivo") or "").strip()
    if not re.match(r"https?://", url):
        raise RuntimeError("necesito el enlace (https://...) del video o audio")
    try:
        import yt_dlp
    except ImportError:
        raise RuntimeError("falta yt-dlp: .venv/bin/pip install yt-dlp (en la carpeta del proyecto) y reinicia") from None
    solo_audio = str(d.get("formato") or "").lower() in ("audio", "mp3", "m4a")
    a, b = segundos(d.get("inicio")), segundos(d.get("fin"))
    base = f"web_{time.strftime('%Y%m%d-%H%M%S')}_{uuid.uuid4().hex[:4]}"
    opciones = {"outtmpl": str(carpeta() / f"{base}.%(ext)s"), "quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True,
                "restrictfilenames": True, "ffmpeg_location": D["ffmpeg"](), "max_filesize": 4 * 2**30,
                "format": "ba/b" if solo_audio else "bv*[height<=1080]+ba/b[height<=1080]/b",
                "merge_output_format": None if solo_audio else "mp4"}
    if a is not None or b is not None:
        opciones["download_ranges"] = yt_dlp.utils.download_range_func(None, [(a or 0, b if b is not None else float("inf"))])
        opciones["force_keyframes_at_cuts"] = True

    def progreso(h: dict) -> None:
        if h.get("status") == "downloading":
            aviso(f"Descargando... {str(h.get('_percent_str') or '').strip()}")
    opciones["progress_hooks"] = [progreso]
    aviso("Buscando el video...")
    with yt_dlp.YoutubeDL(opciones) as y:
        meta = y.extract_info(url, download=True)
    archivos = sorted(carpeta().glob(f"{base}.*"))
    if not archivos:
        raise RuntimeError("yt-dlp no dejo ningun archivo (el sitio puede pedir cuenta o no estar soportado)")
    f = archivos[-1]
    return {"archivos": [entregar(f)], "texto": f"Descargado: {meta.get('title', '?')} ({hms(float(meta.get('duration') or 0))}, "
                                              f"{meta.get('uploader', '')}). Archivo: {f}"}


ACCIONES = {"info": a_info, "audio": a_audio, "recortar": a_recortar, "convertir": a_convertir,
            "poner_audio": a_poner_audio, "cuadros": a_cuadros, "transcribir": a_transcribir,
            "clonar_voz": a_clonar_voz, "ver_video": a_ver_video, "borrar_voz": a_borrar_voz, "hablar": a_hablar, "modelo_3d": a_modelo_3d,
            "mejorar_video": a_mejorar_video, "descargar": a_descargar, "cancelar": a_cancelar,
            "montar_audio": a_montar_audio, "doblar": a_doblar, "separar_voz": a_separar_voz,
            "cambiar_voz": a_cambiar_voz, "entrenar_voz": a_entrenar_voz}


# ---------------------------------------------------------------- API
def instalar(app, **dependencias) -> None:
    D.update(dependencias)

    # va ANTES de /api/medios/{accion}: si no, FastAPI le mandaba "subir" a esa ruta (accion desconocida) y la
    # seccion Medios de la app nunca podia subir archivos
    @app.post("/api/medios/subir")
    async def api_medios_subir(request: Request, nombre: str = "archivo"):
        """La app sube un archivo (cuerpo crudo) para trabajarlo; devuelve su ruta para las demas acciones."""
        sub = carpeta() / "_subidos"
        sub.mkdir(exist_ok=True)
        limpio = re.sub(r"[^\w.\-]+", "_", Path(nombre).name)[-80:] or "archivo"
        f = sub / f"{uuid.uuid4().hex[:6]}_{limpio}"
        with open(f, "wb") as fh:
            async for trozo in request.stream():
                fh.write(trozo)
        _ultimo["archivo"] = str(f)
        return {"ruta": str(f), "mb": round(f.stat().st_size / 2**20, 1)}

    @app.post("/api/medios/{accion}")
    async def api_medios(accion: str, request: Request):
        _recargar_si_cambio()
        fn = sys.modules[__name__].ACCIONES.get(accion)
        if not fn:
            return JSONResponse({"error": f"accion desconocida: {accion}. Hay: {', '.join(ACCIONES)}"}, status_code=404)
        try:
            datos = await request.json()
        except Exception:
            datos = {}
        for k in [k for k, t in TRABAJOS.items() if time.time() - t["t0"] > 6 * 3600]:
            TRABAJOS.pop(k, None)
        tid = uuid.uuid4().hex[:12]
        t = TRABAJOS[tid] = {"estado": "trabajando", "aviso": "Empezando...", "t0": time.time(), "accion": accion}

        def aviso(s: str) -> None:
            t["aviso"] = s

        async def correr():
            try:
                if asyncio.iscoroutinefunction(fn):
                    t["resultado"] = await fn(datos, aviso)
                else:
                    t["resultado"] = await asyncio.to_thread(fn, datos, aviso)
                t["estado"] = "listo"
            except Exception as e:
                t["estado"], t["error"] = "error", str(e)[:1500]
            t["segundos"] = round(time.time() - t["t0"], 1)
        asyncio.create_task(correr())
        return {"trabajo": tid}

    @app.get("/api/medios/trabajo/{tid}")
    async def api_medios_trabajo(tid: str):
        t = TRABAJOS.get(tid)
        if not t:
            return JSONResponse({"error": "no existe ese trabajo"}, status_code=404)
        return {k: v for k, v in t.items() if k != "t0"}

    @app.get("/medios/archivo/{nombre}")
    async def medios_archivo(nombre: str, descargar: int = 0):
        f = carpeta() / Path(nombre).name
        if not f.is_file():                              # lo que se sube al chat queda en _subidos
            f = carpeta() / "_subidos" / Path(nombre).name
        if not f.is_file():
            return JSONResponse({"error": "no existe"}, status_code=404)
        # CORS abierto solo para leer estos archivos: el visor 3D y los reproductores del chat (puerto 3000) los cargan
        return FileResponse(f, filename=f.name if descargar else None,
                            content_disposition_type="attachment" if descargar else "inline",
                            headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "max-age=3600"})
