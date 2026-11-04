"""Voz para conversar con Open WebUI, todo en la CPU (la tarjeta queda para el modelo de texto).

- Escuchar: faster-whisper (large-v3-turbo, int8)      POST /v1/audio/transcriptions   (como OpenAI)
- Hablar:   Kokoro 82M (ONNX)                           POST /v1/audio/speech           (como OpenAI)
Voces en espanol: ef_dora (mujer), em_alex y em_santa (hombre). Tambien sirven las de otros idiomas.
"""
import io
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import uvicorn
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, Response

BASE = Path(__file__).resolve().parent
PUERTO = int(os.environ.get("HABLA_PUERTO", "8192"))
WHISPER = os.environ.get("HABLA_WHISPER", "large-v3-turbo")
HILOS = int(os.environ.get("HABLA_HILOS", "6"))
VOZ_DEFECTO = os.environ.get("HABLA_VOZ", "ef_dora")

app = FastAPI(title="Habla")
_candado_oir, _candado_hablar = threading.Lock(), threading.Lock()
_oido = None
_boca = None


def oido():
    global _oido
    if _oido is None:
        from faster_whisper import WhisperModel
        t = time.time()
        _oido = WhisperModel(WHISPER, device="cpu", compute_type="int8", cpu_threads=HILOS,
                             download_root=str(BASE / "modelos" / "whisper"))
        print(f"Whisper {WHISPER} listo en {time.time() - t:.1f} s", flush=True)
    return _oido


def boca():
    global _boca
    if _boca is None:
        from kokoro_onnx import Kokoro
        m = BASE / "modelos" / "kokoro"
        onnx = m / "kokoro-v1.0.int8.onnx"
        if not onnx.exists():
            onnx = m / "kokoro-v1.0.onnx"
        _boca = Kokoro(str(onnx), str(m / "voices-v1.0.bin"))
        print("Kokoro listo", flush=True)
    return _boca


def idioma_de(voz: str) -> str:
    # la primera letra de la voz de Kokoro es el idioma
    return {"e": "es", "a": "en-us", "b": "en-gb", "f": "fr-fr", "i": "it", "p": "pt-br",
            "h": "hi", "j": "ja", "z": "cmn"}.get((voz or "e")[0], "es")


def limpiar(texto: str) -> str:
    texto = re.sub(r"```.*?```", " ", texto, flags=re.S)          # no leer codigo
    texto = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", texto)           # imagenes
    texto = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", texto)         # enlaces: solo el texto
    texto = re.sub(r"[*_#>`|~]+", " ", texto)
    texto = re.sub(r"https?://\S+", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


@app.get("/salud")
def salud():
    return {"ok": True, "whisper": WHISPER, "oido_cargado": _oido is not None, "boca_cargada": _boca is not None}


@app.get("/v1/models")
def modelos():
    return {"object": "list", "data": [{"id": "kokoro", "object": "model"}, {"id": "whisper-1", "object": "model"}]}


@app.get("/v1/audio/voices")
def voces():
    try:
        nombres = sorted(boca().get_voices())
    except Exception:
        nombres = ["ef_dora", "em_alex", "em_santa"]
    return {"voices": [{"id": n, "name": n} for n in nombres]}


@app.post("/v1/audio/speech")
async def hablar(request: Request):
    d = await request.json()
    texto = limpiar(str(d.get("input", "")))[:4000]
    if not texto:
        return Response(b"", media_type="audio/mpeg")
    voz = str(d.get("voice") or VOZ_DEFECTO)
    try:
        lista = boca().get_voices()
        if voz not in lista:
            voz = VOZ_DEFECTO
    except Exception:
        pass
    velocidad = float(d.get("speed") or 1.0)
    with _candado_hablar:
        muestras, sr = boca().create(texto, voice=voz, speed=max(0.5, min(2.0, velocidad)), lang=idioma_de(voz))
    formato = str(d.get("response_format") or "mp3").lower()
    buf = io.BytesIO()
    if formato == "wav":
        sf.write(buf, muestras, sr, format="WAV")
        tipo = "audio/wav"
    else:
        try:
            sf.write(buf, muestras, sr, format="MP3")
            tipo = "audio/mpeg"
        except Exception:                       # libsndfile vieja sin mp3
            buf = io.BytesIO()
            sf.write(buf, muestras, sr, format="WAV")
            tipo = "audio/wav"
    return Response(buf.getvalue(), media_type=tipo)


def decodificar(ruta: str):
    """Audio -> numpy float32 mono 16 kHz con PyAV. faster_whisper 1.2.1 llama av.open(..., metadata_errors=...),
    que ya no existe en av 19: decodificando aqui no depende de esa combinacion de versiones."""
    import av
    import numpy as np
    trozos = []
    with av.open(ruta) as c:
        pista = next((x for x in c.streams if x.type == "audio"), None)
        if pista is None:
            return np.zeros(0, dtype=np.float32)
        rs = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for cuadro in c.decode(pista):
            for f in rs.resample(cuadro):
                trozos.append(f.to_ndarray().reshape(-1))
        for f in rs.resample(None):
            trozos.append(f.to_ndarray().reshape(-1))
    if not trozos:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(trozos).astype(np.float32) / 32768.0


def _idioma(language: str) -> str | None:
    """Sin idioma = espanol (el dictado de la app: con frases cortas la deteccion se equivoca); "auto" = detectarlo
    (videos y audios de Medios, que pueden estar en ingles: forzar "es" los TRADUCIA mal en vez de transcribirlos)."""
    if (language or "").lower() == "auto":
        return None
    return (language or "es")[:2]


@app.post("/v1/audio/transcriptions")
async def escuchar(file: UploadFile = File(...), model: str = Form("whisper-1"), language: str = Form(""),
                   prompt: str = Form(""), response_format: str = Form("json")):
    datos = await file.read()
    sufijo = Path(file.filename or "audio.webm").suffix or ".webm"
    with tempfile.NamedTemporaryFile(delete=False, suffix=sufijo) as tmp:
        tmp.write(datos)
        ruta = tmp.name
    try:
        t = time.time()
        with _candado_oir:
            segmentos, info = oido().transcribe(decodificar(ruta), language=_idioma(language), beam_size=1,
                                                vad_filter=True, initial_prompt=prompt or None,
                                                condition_on_previous_text=False)
            segmentos = [{"start": round(x.start, 2), "end": round(x.end, 2), "text": x.text.strip()} for x in segmentos]
            texto = " ".join(x["text"] for x in segmentos).strip()
        print(f"Escuche {info.duration:.1f} s de audio en {time.time() - t:.1f} s: {texto[:80]}", flush=True)
    finally:
        try:
            os.unlink(ruta)
        except OSError:
            pass
    if response_format == "text":
        return Response(texto, media_type="text/plain")
    if response_format == "verbose_json":          # con tiempos por frase (lo usa Medios para transcribir videos)
        return JSONResponse({"text": texto, "duration": round(info.duration, 2), "language": info.language,
                             "segments": segmentos})
    return JSONResponse({"text": texto})


def precargar():
    for f in (boca, oido):
        try:
            f()
        except Exception as e:
            print("No pude precargar:", e, flush=True)


if __name__ == "__main__":
    if "--descargar" in sys.argv:            # lo usa el instalador
        precargar()
        sys.exit(0)
    threading.Thread(target=precargar, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=PUERTO, log_level="warning")
