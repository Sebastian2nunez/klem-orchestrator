"""Servidor de voz (Qwen3-TTS) para el orquestador de Klem Orchestrator.

- Voces predefinidas (con instrucciones de tono), voces creadas a partir de una descripcion y voces clonadas
  desde un audio de muestra (voces/<nombre>.<ext> + voces/<nombre>.json con el texto que dice).
- Carga un solo modelo a la vez (1.7B, ~4-6 GB de VRAM). El orquestador llama a /liberar al terminar.
Escucha en 127.0.0.1:8191.
"""
import gc
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

_T_INICIO = time.time()
AQUI = Path(__file__).resolve().parent
os.environ.setdefault("HF_HOME", str(AQUI / "hf"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")              # los modelos ya estan descargados: no preguntar a internet (~10 s menos)
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import numpy as np                      # noqa: E402
import soundfile as sf                  # noqa: E402
import torch                            # noqa: E402
import uvicorn                          # noqa: E402
from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from qwen_tts import Qwen3TTSModel      # noqa: E402
try:                                    # version rapida (CUDA graphs, ~6-8x): la instala linux/instalar-multimedia.sh voz
    from faster_qwen3_tts import FasterQwen3TTS   # noqa: E402
except Exception:
    FasterQwen3TTS = None

VOCES = AQUI / "voces"
SALIDAS = AQUI / "salidas"
VOCES.mkdir(exist_ok=True)
SALIDAS.mkdir(exist_ok=True)
MODELOS = {"preset": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
           "diseno": "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
           "clon": "Qwen/Qwen3-TTS-12Hz-1.7B-Base"}
# "tamano": "0.6B" usa los modelos chicos (~2,5 GB de VRAM en vez de ~4,5): caben junto a Bonsai 9B (control por voz,
# servicios/oido.py). No hay VoiceDesign de 0.6B: las voces descritas siempre van con la 1.7B.
TAMANOS = ("1.7B", "0.6B")
PRESETS = ["Vivian", "Serena", "Uncle_Fu", "Dylan", "Eric", "Ryan", "Aiden", "Ono_Anna", "Sohee"]
IDIOMAS = {"es": "Spanish", "en": "English", "ja": "Japanese", "ko": "Korean", "zh": "Chinese", "de": "German",
           "fr": "French", "ru": "Russian", "pt": "Portuguese", "it": "Italian", "auto": "Auto"}
AUDIO = (".wav", ".flac", ".ogg", ".mp3")

app = FastAPI()
candado = threading.Lock()
estado = {"tipo": None, "modelo": None}
prompts: dict = {}


def liberar_modelo():
    estado.update(tipo=None, modelo=None)
    prompts.clear()
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def ruta_local(repo: str) -> str:
    """Carpeta del modelo ya descargado. Pasarle la carpeta (y no 'Qwen/...') evita que transformers 4.57 consulte
    internet al cargar el tokenizador (_patch_mistral_regex), cosa que en modo offline lo hacia caer."""
    try:
        from huggingface_hub import snapshot_download
        return snapshot_download(repo, local_files_only=True)
    except Exception:
        return repo


def repo_de(tipo, tamano="1.7B"):
    return MODELOS[tipo].replace("1.7B", tamano) if tamano in TAMANOS and tipo != "diseno" else MODELOS[tipo]


def cargar(tipo, tamano="1.7B"):
    repo = repo_de(tipo, tamano)
    if estado["tipo"] == repo:
        return estado["modelo"]
    liberar_modelo()
    t_carga = time.time()
    if FasterQwen3TTS is not None and os.environ.get("VOZ_RAPIDA", "1") != "0":
        try:
            m = FasterQwen3TTS.from_pretrained(ruta_local(repo), device="cuda", dtype=torch.bfloat16,
                                               local_files_only=True)
            m.warmup()
            estado.update(tipo=repo, modelo=m, rapida=True)
            print(f"[tiempo] modelo {repo} (rapido, CUDA graphs) cargado en {time.time() - t_carga:.1f} s", flush=True)
            return m
        except Exception as e:
            print(f"[aviso] la version rapida fallo ({e}); uso la normal", flush=True)
            liberar_modelo()
    estado["rapida"] = False
    try:
        m = Qwen3TTSModel.from_pretrained(ruta_local(repo), device_map="cuda:0", dtype=torch.bfloat16,
                                          attn_implementation="sdpa")
    except Exception:
        import huggingface_hub.constants as hfc       # sin el modelo en cache: bajarlo una vez (con internet)
        antes = hfc.HF_HUB_OFFLINE
        try:
            hfc.HF_HUB_OFFLINE = False
            os.environ["HF_HUB_OFFLINE"] = "0"
            m = Qwen3TTSModel.from_pretrained(repo, device_map="cuda:0", dtype=torch.bfloat16)
        finally:
            hfc.HF_HUB_OFFLINE = antes
            os.environ["HF_HUB_OFFLINE"] = "1"
    estado.update(tipo=repo, modelo=m)
    print(f"[tiempo] modelo {repo} cargado en {time.time() - t_carga:.1f} s", flush=True)
    return m


def idioma(v):
    v = (v or "es").strip()
    return IDIOMAS.get(v.lower(), v[:1].upper() + v[1:].lower())


def limpio(nombre):
    n = re.sub(r"[^\w\- ]", "", str(nombre or "")).strip().replace(" ", "_")[:40]
    if not n:
        raise HTTPException(400, "nombre de voz invalido")
    return n


def trozos(texto, maximo=350):
    """Corta el texto en frases para que las voces largas no se degraden."""
    partes = [p for p in re.split(r"(?<=[.!?…])\s+|\n+", (texto or "").strip()) if p.strip()]
    salida, actual = [], ""
    for p in partes:
        if actual and len(actual) + len(p) + 1 > maximo:
            salida.append(actual)
            actual = p
        else:
            actual = (actual + " " + p).strip()
    if actual:
        salida.append(actual)
    final = []
    for o in salida:
        while len(o) > maximo * 1.5:
            c = o.rfind(" ", 0, maximo)
            c = c if c > 0 else maximo
            final.append(o[:c])
            o = o[c:].strip()
        if o:
            final.append(o)
    return final


def tope_tokens(textos):
    """El codec va a 12 pasos por segundo de audio y en espanol se dicen ~14 letras por segundo: con 1,6 pasos por
    letra hay casi el doble de margen. Sin tope, si el modelo no 'termina' (muestra de voz mal transcrita) sigue
    hasta 2048 pasos: ~3 minutos de audio basura y muchos minutos de espera."""
    return min(2048, int(max(len(t) for t in textos) * 1.6) + 80)


def _duracion(ruta):
    try:
        import imageio_ffmpeg
        import subprocess
        err = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(ruta)], capture_output=True,
                             text=True, errors="replace").stderr
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0
    except Exception:
        return 0.0


def _transcribir(ruta):
    """Texto exacto de un audio corto con el Whisper de 'habla' (a traves del orquestador). '' si no se puede."""
    try:
        import requests
        with open(ruta, "rb") as fh:
            r = requests.post("http://127.0.0.1:8080/v1/audio/transcriptions", files={"file": (Path(ruta).name, fh, "audio/wav")},
                              data={"model": "whisper-1"}, timeout=180)
        return str(r.json().get("text") or "").strip() if r.status_code == 200 else ""
    except Exception:
        return ""


def referencia(archivo, info):
    """(audio, texto) para clonar. Una muestra muy larga (ej. el audio entero de un video) con un texto que solo cubre
    una parte hace que el modelo no sepa cuando parar. Si dura mas de 25 s se usan sus primeros 20 s y se transcribe
    ese recorte (texto exacto); si no se puede transcribir, se clona solo por el timbre (sin texto)."""
    ref = info.get("texto") or ""
    dur = _duracion(archivo)
    if dur <= 25:
        return str(archivo), ref
    corto = VOCES / "_ref" / f"{archivo.stem}_20s.wav"
    texto_corto = corto.with_suffix(".txt")
    if not corto.exists():
        import imageio_ffmpeg
        import subprocess
        corto.parent.mkdir(exist_ok=True)
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-hide_banner", "-i", str(archivo), "-t", "20", "-ac", "1",
                        "-ar", "24000", str(corto)], capture_output=True)
        texto_corto.write_text(_transcribir(corto), encoding="utf-8")
    if not corto.exists():
        return str(archivo), ""
    texto = texto_corto.read_text(encoding="utf-8").strip() if texto_corto.exists() else ""
    print(f"[aviso] la muestra de '{archivo.stem}' dura {dur:.0f} s: uso sus primeros 20 s "
          f"({'con su texto' if texto else 'sin texto'}).", flush=True)
    return str(corto), texto


def lotes(partes, n=4):
    """Varias frases a la vez en la tarjeta: mucho mas rapido que de a una."""
    return [partes[i:i + n] for i in range(0, len(partes), n)]


# Emociones de las voces clonadas. El modelo que clona (Base) no recibe instrucciones de tono: copia la forma de hablar
# de la muestra. Por eso cada emocion es otra muestra de la misma voz: voces/<voz>@<emocion>.wav (ej. goku_latino@grito,
# clonada de un tramo donde grita). Con 'estilo' se elige la muestra que corresponde; si no hay, se usa la normal.
EMOCIONES = {
    "grito": ("grit", "grita", "shout", "yell", "scream", "furi", "enoj", "rabia", "ira", "kamehameha", "poder",
              "fuerza", "transform", "ataque", "pelea", "batalla", "intens"),
    "triste": ("trist", "llor", "sad", "cry", "pena", "dolor", "lament", "melanc"),
    "feliz": ("feliz", "alegr", "riend", "risa", "happy", "laugh", "content", "emocion", "entusias", "excit"),
    "susurro": ("susurr", "whisper", "bajit", "secret", "suave"),
    "serio": ("serio", "calm", "tranquil", "serious", "frio", "sereno"),
    "miedo": ("miedo", "asust", "fear", "scared", "nervios", "terror", "panic"),
    "sorpresa": ("sorpre", "asombr", "surpris", "shock", "impact"),
}


def _sin_tildes(t):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", str(t or "").lower()) if unicodedata.category(c) != "Mn")


def emocion_de(estilo):
    """La emocion que pide un estilo libre ('gritando con furia' -> 'grito'). '' si no se reconoce."""
    e = _sin_tildes(estilo)
    for nombre, claves in EMOCIONES.items():
        if nombre in e or any(k in e for k in claves):
            return nombre
    return ""


def variante(voz, estilo):
    """El nombre de la muestra a usar para una voz clonada con un estilo: '<voz>@<emocion>' si existe; si no, la voz."""
    if not estilo:
        return voz
    pedido = _sin_tildes(estilo).strip().replace(" ", "_")
    for candidata in (f"{voz}@{pedido}", f"{voz}@{emocion_de(estilo)}"):
        if not candidata.endswith("@") and voz_propia(candidata)[0]:
            return candidata
    return voz


def voz_propia(nombre):
    for ext in AUDIO:
        f = VOCES / f"{nombre}{ext}"
        if f.exists():
            info = {}
            j = VOCES / f"{nombre}.json"
            if j.exists():
                info = json.loads(j.read_text(encoding="utf-8"))
            return f, info
    return None, None


def guardar_audio(partes, sr):
    pausa = np.zeros(int(sr * 0.25), dtype=np.float32)
    datos = []
    for i, w in enumerate(partes):
        datos.append(np.asarray(w, dtype=np.float32).reshape(-1))
        if i < len(partes) - 1:
            datos.append(pausa)
    audio = np.concatenate(datos) if datos else np.zeros(1, dtype=np.float32)
    nombre = f"voz_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.wav"
    sf.write(SALIDAS / nombre, audio, sr)
    return nombre, round(len(audio) / sr, 1)


@app.get("/salud")
def salud():
    return {"ok": True, "modelo": estado["tipo"]}


@app.get("/voces")
def voces():
    propias, emociones = [], {}
    for f in sorted(VOCES.iterdir()):
        if f.suffix.lower() not in AUDIO:
            continue
        if "@" in f.stem:                    # goku_latino@grito: emocion de goku_latino, no una voz aparte
            base, emo = f.stem.split("@", 1)
            emociones.setdefault(base, []).append(emo)
            continue
        j = VOCES / f"{f.stem}.json"
        info = json.loads(j.read_text(encoding="utf-8")) if j.exists() else {}
        propias.append({"nombre": f.stem, "texto": bool(info.get("texto")), "descripcion": info.get("descripcion", "")})
    for p in propias:
        p["emociones"] = sorted(emociones.get(p["nombre"], []))
    return {"predefinidas": PRESETS, "propias": propias, "emocionesConocidas": list(EMOCIONES)}


def _generar(texto, voz, lang, estilo, tamano="1.7B"):
    """Devuelve (lista de audios, sr) para un texto con una voz. Llamar con el candado tomado."""
    voz = (voz or "").strip() or ("descrita" if estilo else "Ryan")
    partes = trozos(texto)
    salida, sr = [], 24000
    if voz_propia(voz)[0]:
        voz = variante(voz, estilo)          # voz clonada: la emocion sale de la muestra (goku_latino@grito)
    archivo, info = voz_propia(voz)
    if archivo:
        m = cargar("clon", tamano)
        clave = f"{voz}:{archivo.stat().st_mtime}"
        if estado.get("rapida"):
            if clave not in prompts:
                audio_ref, ref = referencia(archivo, info)
                prompts[clave] = m.model.create_voice_clone_prompt(ref_audio=audio_ref, ref_text=ref or None,
                                                                   x_vector_only_mode=not ref)
            for t in partes:
                wavs, sr = m.generate_voice_clone(text=t, language=lang, voice_clone_prompt=prompts[clave],
                                                  max_new_tokens=tope_tokens([t]))
                salida.extend(wavs)
            return salida, sr
        if clave not in prompts:
            audio_ref, ref = referencia(archivo, info)
            prompts[clave] = m.create_voice_clone_prompt(ref_audio=audio_ref, ref_text=ref or None,
                                                         x_vector_only_mode=not ref)
        for g in lotes(partes):
            wavs, sr = m.generate_voice_clone(text=g, language=[lang] * len(g), voice_clone_prompt=prompts[clave],
                                              max_new_tokens=tope_tokens(g))
            salida.extend(wavs)
    elif voz.lower() in ("descrita", "nueva"):
        if not estilo:
            raise HTTPException(400, "para una voz descrita, escribe en 'estilo' como es la voz")
        m = cargar("diseno")
        if estado.get("rapida"):
            for t in partes:
                wavs, sr = m.generate_voice_design(text=t, instruct=estilo, language=lang,
                                                   max_new_tokens=tope_tokens([t]))
                salida.extend(wavs)
            return salida, sr
        for g in lotes(partes):
            wavs, sr = m.generate_voice_design(text=g, language=[lang] * len(g), instruct=[estilo] * len(g),
                                               max_new_tokens=tope_tokens(g))
            salida.extend(wavs)
    else:
        if voz not in PRESETS:
            raise HTTPException(404, f"no existe la voz '{voz}'. Predefinidas: {', '.join(PRESETS)}")
        m = cargar("preset", tamano)
        if estado.get("rapida"):
            for t in partes:
                try:
                    wavs, sr = m.generate_custom_voice(text=t, speaker=voz, language=lang, instruct=estilo or None,
                                                       max_new_tokens=tope_tokens([t]))
                except (KeyError, ValueError):
                    wavs, sr = m.generate_custom_voice(text=t, speaker=voz.lower(), language=lang,
                                                       instruct=estilo or None, max_new_tokens=tope_tokens([t]))
                salida.extend(wavs)
            return salida, sr
        for g in lotes(partes):
            wavs, sr = m.generate_custom_voice(text=g, language=[lang] * len(g), speaker=[voz] * len(g),
                                               instruct=[estilo] * len(g), max_new_tokens=tope_tokens(g))
            salida.extend(wavs)
    return salida, sr


@app.post("/tts")
def tts(d: dict):
    """Un texto con una voz, o 'segmentos': [{texto, voz, estilo}] para un dialogo con varias voces."""
    lang = idioma(d.get("idioma"))
    segmentos = d.get("segmentos") or [{"texto": d.get("texto"), "voz": d.get("voz"), "estilo": d.get("estilo")}]
    segmentos = [x for x in segmentos if str(x.get("texto") or "").strip()]
    if not segmentos:
        raise HTTPException(400, "falta el texto")
    todo, sr = [], 24000
    t0 = time.time()
    # agrupar por tipo de modelo evita cargar y descargar modelos entre frases
    with candado:
        resultados = {}
        orden = sorted(range(len(segmentos)), key=lambda i: 0 if voz_propia(str(segmentos[i].get("voz") or ""))[0] else 1)
        for i in orden:
            x = segmentos[i]
            resultados[i] = _generar(str(x["texto"]), str(x.get("voz") or ""), lang, str(x.get("estilo") or "").strip(),
                                     str(d.get("tamano") or "1.7B"))
    if d.get("separados"):         # un archivo por segmento (doblaje: cada frase va en su segundo del video)
        archivos = [dict(zip(("archivo", "segundos"), guardar_audio(resultados[i][0], resultados[i][1])))
                    for i in range(len(segmentos))]
        print(f"[tiempo] /tts separados: {len(archivos)} segmentos en {time.time() - t0:.1f} s", flush=True)
        return {"archivos": archivos}
    for i in range(len(segmentos)):
        audios, sr = resultados[i]
        todo.extend(audios)
    nombre, seg = guardar_audio(todo, sr)
    dt = time.time() - t0
    print(f"[tiempo] /tts: {seg} s de audio en {dt:.1f} s (x{seg / max(dt, 0.01):.2f} tiempo real), "
          f"{len(todo)} partes, {sum(len(str(x.get('texto') or '')) for x in segmentos)} letras", flush=True)
    return {"archivo": nombre, "segundos": seg, "partes": len(todo)}


@app.post("/voces/disenar")
def disenar(d: dict):
    """Crea una voz nueva a partir de una descripcion y la guarda para clonarla despues."""
    nombre = limpio(d.get("nombre"))
    desc = str(d.get("descripcion") or "").strip()
    if not desc:
        raise HTTPException(400, "falta la descripcion de la voz")
    lang = idioma(d.get("idioma"))
    muestra = str(d.get("muestra") or "").strip() or (
        "Hola, esta es mi voz. Me gusta conversar con calma, contar historias y explicar las cosas con claridad. "
        "Espero que te guste como sueno." if lang == "Spanish" else
        "Hello, this is my voice. I like to talk calmly, tell stories and explain things clearly. "
        "I hope you like how I sound.")
    with candado:
        m = cargar("diseno")
        wavs, sr = m.generate_voice_design(text=muestra, language=lang, instruct=desc, max_new_tokens=tope_tokens([muestra]))
    sf.write(VOCES / f"{nombre}.wav", np.asarray(wavs[0], dtype=np.float32).reshape(-1), sr)
    (VOCES / f"{nombre}.json").write_text(json.dumps({"texto": muestra, "descripcion": desc, "idioma": lang},
                                                     ensure_ascii=False), encoding="utf-8")
    prompts.pop(nombre, None)
    return {"ok": True, "nombre": nombre, "archivo_muestra": f"{nombre}.wav"}


@app.get("/archivo/{nombre}")
def archivo(nombre: str):
    f = (SALIDAS / Path(nombre).name)
    if not f.exists():
        f = VOCES / Path(nombre).name
    if not f.exists():
        raise HTTPException(404, "no existe")
    return FileResponse(f)


@app.post("/mezclar")
def mezclar(d: dict):
    """Pone una narracion (wav de salidas/) sobre un video: el sonido original queda de fondo mas bajo."""
    import subprocess
    try:
        import imageio_ffmpeg
    except ImportError:
        raise HTTPException(500, "falta imageio-ffmpeg: vuelve a correr 'bash linux/instalar-multimedia.sh voz'")
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    video = Path(str(d.get("video") or ""))
    voz = SALIDAS / Path(str(d.get("voz") or "")).name
    if not video.exists() or not voz.exists():
        raise HTTPException(404, "no encuentro el video o la narracion")
    fondo = max(0.0, min(1.0, float(d.get("volumen_fondo", 0.35))))
    ms = int(max(0.0, float(d.get("retraso", 0.5))) * 1000)
    salida = SALIDAS / f"narrado_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.mp4"
    con_audio = [ff, "-y", "-i", str(video), "-i", str(voz), "-filter_complex",
                 f"[0:a]volume={fondo}[a0];[1:a]adelay={ms}|{ms}[a1];[a0][a1]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]",
                 "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", str(salida)]
    sin_audio = [ff, "-y", "-i", str(video), "-i", str(voz), "-filter_complex", f"[1:a]adelay={ms}|{ms}[a]",
                 "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(salida)]
    r = subprocess.run(con_audio, capture_output=True, text=True)
    if r.returncode != 0:                      # el video no tenia audio (ej. Wan)
        r = subprocess.run(sin_audio, capture_output=True, text=True)
    if r.returncode != 0:
        raise HTTPException(500, "ffmpeg fallo: " + (r.stderr or "")[-400:])
    return {"archivo": salida.name}


@app.post("/liberar")
def liberar():
    with candado:
        liberar_modelo()
    return {"ok": True}


if __name__ == "__main__":
    print(f"[tiempo] librerias importadas en {time.time() - _T_INICIO:.1f} s", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("VOZ_PUERTO", "8191")), log_level="warning")
