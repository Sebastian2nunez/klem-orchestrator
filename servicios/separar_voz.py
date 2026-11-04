"""Separa la voz del resto (musica, efectos) con Demucs (htdemucs_ft de Meta). Lo usa medios.py (doblar, separar_voz).

    python separar_voz.py ENTRADA.wav CARPETA_SALIDA [--modelo htdemucs_ft] [--cpu]

Deja en CARPETA_SALIDA voz.wav (solo voces) y fondo.wav (todo menos la voz). La entrada tiene que ser un wav (medios.py lo
convierte antes con ffmpeg). El audio se lee y escribe con soundfile: torchaudio cambio su forma de guardar en las
versiones nuevas y Demucs dejaba de funcionar. Los modelos se bajan la primera vez a TORCH_HOME (~300 MB).
"""
import argparse
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from demucs.apply import apply_model
from demucs.pretrained import get_model


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("entrada")
    p.add_argument("salida")
    p.add_argument("--modelo", default="htdemucs_ft")
    p.add_argument("--cpu", action="store_true")
    a = p.parse_args()
    t0 = time.time()
    dispositivo = "cuda" if torch.cuda.is_available() and not a.cpu else "cpu"
    modelo = get_model(a.modelo)
    modelo.eval()
    audio, sr = sf.read(a.entrada, dtype="float32", always_2d=True)
    if sr != modelo.samplerate:
        print(f"la entrada tiene que estar a {modelo.samplerate} Hz (tiene {sr})", file=sys.stderr)
        return 2
    x = torch.from_numpy(audio.T.copy())                  # (canales, muestras)
    if x.shape[0] == 1:
        x = x.repeat(2, 1)
    x = x[:2]
    media, desv = x.mean(), x.std() + 1e-8                # Demucs espera el audio normalizado
    with torch.inference_mode():
        fuentes = apply_model(modelo, ((x - media) / desv)[None], device=dispositivo, split=True, overlap=0.25,
                              progress=False)[0] * desv + media
    i = modelo.sources.index("vocals")
    voz = fuentes[i]
    fondo = fuentes.sum(0) - voz
    out = Path(a.salida)
    out.mkdir(parents=True, exist_ok=True)
    sf.write(out / "voz.wav", voz.T.cpu().numpy(), sr)
    sf.write(out / "fondo.wav", np.clip(fondo.T.cpu().numpy(), -1, 1), sr)
    print(f"separado en {time.time() - t0:.1f} s ({dispositivo}, {x.shape[1] / sr:.0f} s de audio)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
