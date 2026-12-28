"""Microfono y parlantes de Windows para oido.py (en Linux usa parecord y paplay, de PipeWire). Necesita "sounddevice".

El microfono es el predeterminado de Windows, u OIDO_MIC (parte del nombre). Uno Bluetooth en "manos libres" deja los audifonos
con sonido mono de 16 kHz: si ese es el predeterminado se usa el primer otro que haya. Windows no trae una cancelacion de eco
que se pueda pedir desde aqui: mientras Klem habla, el microfono queda sordo."""
from __future__ import annotations

import io
import os
import queue
import tempfile
import threading
import time
import wave
import winsound

MANOS_LIBRES = ("hands-free", "manos libres", "handsfree", "bluetooth")


def elegir(buscado: str) -> int | None:
    """El numero del microfono (None = el predeterminado). Solo mira los de MME: ahi Windows convierte solo a 16 kHz."""
    import sounddevice as sd
    todos = [(i, d["name"].lower()) for i, d in enumerate(sd.query_devices())
             if d["max_input_channels"] > 0 and sd.query_hostapis(d["hostapi"])["name"] == "MME"]
    if buscado:
        return next((i for i, n in todos if buscado.lower() in n), None)
    omision = sd.default.device[0]
    nombre = sd.query_devices(omision)["name"].lower() if omision is not None and omision >= 0 else ""
    if any(x in nombre for x in MANOS_LIBRES):
        return next((i for i, n in todos if i != omision and not any(x in n for x in MANOS_LIBRES)
                     and "mapper" not in n and "asignador" not in n), None)
    return None


def grabar(tasa: int, trozo: int, buscado: str):
    """Rinde trozos de `trozo` muestras (int16, mono) hasta que el microfono se corte."""
    import sounddevice as sd
    cola: queue.Queue = queue.Queue(maxsize=100)

    def llega(datos, _n, _t, _estado) -> None:
        try:
            cola.put_nowait(bytes(datos))
        except queue.Full:
            pass
    with sd.RawInputStream(samplerate=tasa, blocksize=trozo, device=elegir(buscado), channels=1, dtype="int16", callback=llega) as s:
        while s.active:
            try:
                yield cola.get(timeout=3)
            except queue.Empty:                  # lo desconectaron: Windows no avisa, solo deja de mandar
                return


class Sonido:
    """Un sonido andando, con lo que oido.py usa de un proceso: poll, wait y kill."""

    def __init__(self, wav: bytes) -> None:
        with wave.open(io.BytesIO(wav)) as w:
            self.fin = time.time() + w.getnframes() / w.getframerate()
        fd, self.archivo = tempfile.mkstemp(suffix=".wav", prefix="klem-voz-")
        with os.fdopen(fd, "wb") as f:
            f.write(wav)
        winsound.PlaySound(self.archivo, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        threading.Thread(target=self._limpiar, daemon=True).start()

    def _limpiar(self) -> None:
        self.wait()
        for _ in range(20):                      # Windows lo tiene abierto hasta que termina de sonar
            time.sleep(0.5)
            try:
                os.unlink(self.archivo)
                return
            except OSError:
                pass

    def poll(self) -> int | None:
        return 0 if time.time() >= self.fin else None

    def wait(self) -> int:
        while self.poll() is None:
            time.sleep(0.02)
        return 0

    def kill(self) -> None:
        self.fin = 0.0
        winsound.PlaySound(None, 0)
