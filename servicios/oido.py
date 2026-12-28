"""Control por voz de Klem Orchestrator: escucha el microfono todo el rato y, cuando oye la palabra clave ("Klem"), graba el
pedido, lo transcribe (Whisper, servicio habla :8192), se lo pasa al chat propio (chat "Voz") y lee la respuesta en voz
alta (Kokoro). Las confirmaciones (cerrar un programa, comandos que cambian el sistema) se contestan con "si" o "no".

- Las frases las corta un detector de voz (Silero VAD, viene con faster-whisper), no el volumen: el microfono del PC
  zumba (~800 rms) y con el volumen cada ruidito reiniciaba la cuenta del silencio (28-10: "Klem, me escuchas?" quedo
  grabada 30 s y el pedido salio 29 s despues). Termina con "pausaFin" s sin voz (1,2), hasta 30 s. La escribe Whisper
  small en la CPU (~1 s); si empieza con "Klem", el resto es el pedido (y si sigue hablando enseguida, tambien).
- Habla frase por frase MIENTRAS el modelo escribe (antes esperaba la respuesta entera y despues la voz entera).
- Conversaciones cortas: si la ultima fue hace mas de "sesionMinutos" (10), el chat de voz empieza de nuevo (el viejo
  queda archivado): antes arrastraba todo y respondia sobre cosas de hace horas.
- Palabras en ingles (28-10): Whisper forzado a espanol las "espanolizaba" ("Abre Mestil" = Steam, "un haber clock").
  Ahora la pista de Whisper trae palabras en ingles comunes, los programas instalados (.desktop) y el "vocabulario" del
  usuario; medido con grabaciones reales: "Un haber clock" -> "Un overclock" en el mismo 1,1 s (el turbo del servicio
  habla tambien acertaba, pero en 4,5 s). "correcciones" (regex -> texto) arregla lo que se siga equivocando.
- Conversacion (28-10): despues de responder sigue escuchando "seguirEscuchando" s (8) sin pedir "Klem" otra vez;
  termina con silencio o con "gracias" / "eso es todo". Antes vigilaba Vosk (modelo chico en
  espanol): con el microfono real escribia "pues", "cuyas", "que bueno"... en vez de "Klem" (0 de 6); Whisper small
  acerto 6 de 6 y ya deja el pedido escrito (el large-v3-turbo del servicio habla tardaba 4,3 s por frase).
- Microfono y parlantes por PipeWire (parecord/paplay): el predeterminado del sistema, u OIDO_MIC (en
  ~/.config/klem/entorno). Nunca usa un microfono Bluetooth: abrirlo pasa los audifonos a "manos libres" (sonido
  mono de 16 kHz) y el de los A200 se escucha mal. Sin OIDO_MIC usa el primer microfono del PC (alsa_input).
- Se la puede interrumpir (28-10): con la cancelacion de eco de PipeWire (solo para Klem) el microfono sigue abierto
  mientras habla; "para" / "callate" la corta y "Klem, <otra cosa>" la corta y pasa a eso. Sin eco (o con
  "interrumpir" apagado en la app) el microfono queda sordo mientras suena la voz, como antes.
- Corre en ~/ia/venvs/oido (faster-whisper, numpy, httpx) como servicio de usuario (linux/klem-oido.service).

Uso:  python oido.py            (servicio)
      python oido.py --probar   (solo muestra lo que oye, sin hacer nada)
      python oido.py --texto "abre firefox"   (salta el microfono: prueba el chat y la voz)"""
from __future__ import annotations

import io
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import wave
from contextlib import closing
from pathlib import Path

import httpx
import numpy as np

WINDOWS = os.name == "nt"
if WINDOWS:
    import audio_win
TASA = 16000
TROZO = 1600                                    # 0,1 s de audio (muestras)
ORQ = os.environ.get("KLEM_URL", "http://127.0.0.1:8080").rstrip("/")
HABLA = os.environ.get("HABLA_URL", "http://127.0.0.1:8192").rstrip("/")
# Voz: la eligen la app (/api/oido -> ~/.config/klem/oido.json, se relee en cada respuesta) o estas variables.
# motor "qwen" = Qwen3-TTS 0.6B (voces predefinidas o clonadas, servidor de voz :8191) junto al modelo rapido; "kokoro" = CPU
DEFECTO = {"motor": os.environ.get("OIDO_MOTOR", "qwen").lower(), "vozQwen": os.environ.get("OIDO_VOZ_QWEN", "Serena"),
           "vozKokoro": os.environ.get("OIDO_VOZ", "ef_dora"),
           "pausaFin": 1.2,             # segundos SIN VOZ (detector de voz) para dar por terminada una frase
           "sesionMinutos": 10,         # despues de esto sin hablarle, el chat de voz empieza de nuevo
           "seguirEscuchando": 8,       # despues de responder, segundos para seguir hablando sin decir "Klem" (0 = no)
           "interrumpir": True,         # con cancelacion de eco: "para" o "Klem, ..." la cortan mientras habla
           "vocabulario": "",           # palabras que el usuario usa (separadas por coma): ayudan a Whisper a escribirlas
           "correcciones": {r"\b(mestil|m?est[ií]m|est[ií]n)\b": "Steam"}}   # regex -> lo correcto, despues de transcribir
VOZ_URL = os.environ.get("VOZ_URL", "http://127.0.0.1:8191").rstrip("/")
MIC = os.environ.get("OIDO_MIC", "")             # vacio = el microfono del PC (pactl list sources short)


RUTA_CONFIG = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming") / "Klem" if WINDOWS else Path.home() / ".config" / "klem"


def elegir_mic() -> str:
    """OIDO_MIC, o el microfono del PC: nunca uno Bluetooth (abrirlo deja los audifonos en manos libres, sonido mono y
    malo; el de los A200 ademas se escucha mal)."""
    if MIC:
        return MIC
    try:
        out = subprocess.run(["pactl", "list", "sources", "short"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    nombres = [l.split("\t")[1] for l in out.splitlines() if "\t" in l]
    return next((n for n in nombres if n.startswith("alsa_input.")), "")


ECO_MIC, ECO_VOZ = "klem_eco_mic", "klem_eco_voz"


def preparar_eco(mic: str) -> bool:
    """Cancelacion de eco de PipeWire SOLO para Klem: un parlante virtual (klem_eco_voz, sale por el predeterminado) y
    un microfono virtual (klem_eco_mic) al que se le resta lo que suena por ese parlante. Asi el microfono sigue abierto
    mientras habla y se la puede cortar. No cambia los predeterminados del sistema (los juegos y la musica no pasan por
    aca). Se carga con pactl y dura hasta que se reinicie pipewire-pulse. False = sin eco (sordo mientras habla)."""
    if not mic or not ajustes().get("interrumpir", True):
        return False
    try:
        fuentes = subprocess.run(["pactl", "list", "sources", "short"], capture_output=True, text=True, timeout=5).stdout
        if ECO_MIC in fuentes.split():
            return True
        r = subprocess.run(["pactl", "load-module", "module-echo-cancel", "aec_method=webrtc", f"source_name={ECO_MIC}",
                            f"sink_name={ECO_VOZ}", f"source_master={mic}"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        log("Sin cancelacion de eco:", e)
        return False
    if r.returncode:
        log("Sin cancelacion de eco:", (r.stderr or r.stdout).strip())
        return False
    log("Cancelacion de eco lista: se me puede interrumpir mientras hablo")
    return True
DATOS = Path(os.environ.get("OIDO_DATOS") or ("" if WINDOWS else "/mnt/d/IA/oido") or Path.home() / "ia" / "oido")
VOZ_SALIDAS = Path(os.environ.get("OIDO_VOZ_SALIDAS", str(DATOS.parent / "voz" / "salidas")))
WHISPER = os.environ.get("OIDO_WHISPER", "small")            # tiny y base fallaron "Klem" 4 de 6 veces
HILOS = int(os.environ.get("OIDO_HILOS", "4"))
CONF = RUTA_CONFIG / "oido.json"
# como escribe Whisper "Klem" (el pedido tiene que empezar con esto, despues de un "oye" opcional)
CLAVES = os.environ.get("OIDO_CLAVES", "klem|clem|klém|clém|klen|clen")
# La pista va al final de lo que Whisper "ya leyo" (si es larga se queda con el FINAL): lo importante va ultimo.
PISTA_FIJA = "Klem, abre Steam. Klem, ¿qué hora es? Klem, sube el volumen. Hazme un overclock a la GPU. Tradúceme esto al inglés."
INGLES = ("overclock, OC, GPU, CPU, RAM, VRAM, driver, update, download, streaming, gameplay, mod, mods, launcher, "
          "Steam, Discord, Spotify, YouTube, Twitch, Netflix, Chrome, Firefox, Godot, Unity, Minecraft, Skyrim, prompt, "
          "script, bug, commit, push, setup, playlist, play, pause, skip, upload, link, password, login")
RX_PREFIJO = re.compile(rf"^\W*((oye|hola|ey|hey)\W+)?({CLAVES})\b\W*", re.I)
RX_SI = re.compile(r"\b(s[ií]|dale|hazlo|ok(ey)?|bueno|ya|claro|confirmo|adelante|perfecto|de una)\b", re.I)
RX_NO = re.compile(r"\b(no|nada|cancela\w*|para|det[eé]n\w*|olv[ií]dalo|mejor no)\b", re.I)
RX_APAGAR = re.compile(r"\b(deja de escuchar|no escuches|ap[aá]gate|desact[ií]vate|duerme|a dormir)\b", re.I)
RX_DETENER = re.compile(r"^\W*(para|det[eé]nte|c[aá]llate|silencio|basta|cancela)\W*$", re.I)
RX_FIN = re.compile(r"^\W*((ok|ya|bueno|listo)\W+)?(gracias|muchas gracias|eso es todo|eso ser[ií]a|nada m[aá]s|chao|"
                    r"ya est[aá]|est[aá] bien|listo)\W*$", re.I)        # termina la conversacion (la frase entera)
MAX_PEDIDO = 300                                # 30 s
MAX_HABLAR = 200                                # caracteres que se dicen (~20 s con Qwen, que habla a ~10 letras/s); el resto queda en el chat
SISTEMA_VOZ = (
    "Te estan hablando por voz y tu respuesta se lee en voz alta: contesta corto (1 a 3 frases), en espanol hablado, "
    "sin markdown, listas, tablas, codigo, emojis ni enlaces. Si hiciste algo, di que lo hiciste en pocas palabras. "
    "Para controlar el PC usa la herramienta escritorio (abrir/cerrar programas, volumen, musica, bloquear); para "
    "comandos usa la terminal. Si algo se ve mejor en pantalla, dilo y deja el detalle en el chat. Al final de cada "
    "pedido va entre corchetes la fecha y hora del PC: usala si te preguntan la hora o el dia. No escribas ni aprietes "
    "teclas salvo que te lo pidan; si no sabes algo, dilo.")
DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]


def con_hora(texto: str) -> str:
    """La hora va al final del mensaje (no en el sistema): asi el inicio del contexto queda igual y el modelo no tiene
    que releerlo entero en cada pedido."""
    t = time.localtime()
    # el recordatorio va al final: a un modelo chico le pesa lo ultimo que leyo (28-10: "dime dos cosas" -> lista de 4)
    return f"{texto} [{DIAS[t.tm_wday]} {time.strftime('%d-%m-%Y %H:%M', t)} · respuesta hablada: 1 o 2 frases, sin listas]"


def ajustes() -> dict:
    try:
        return {**DEFECTO, **json.loads(CONF.read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        return dict(DEFECTO)


def pausa_fin() -> float:
    """Segundos sin voz para dar por terminada una frase."""
    try:
        return max(0.5, min(3.0, float(ajustes()["pausaFin"])))
    except (TypeError, ValueError):
        return 1.2


_pista = {"t": 0.0, "texto": ""}


def nombres_programas() -> list[str]:
    """Nombres de los programas instalados (Steam, Discord...): son palabras que Whisper no adivina en espanol."""
    nombres = []
    if WINDOWS:                                  # los accesos directos del menu Inicio
        for base in ("APPDATA", "ProgramData"):
            menu = Path(os.environ.get(base) or "") / "Microsoft/Windows/Start Menu/Programs"
            nombres += [f.stem for f in menu.rglob("*.lnk") if len(f.stem) <= 24 and not RX_SISTEMA.search(f.stem)] if menu.is_dir() else []
        return sorted(set(nombres), key=str.lower)
    for d in ("/usr/share/applications", str(Path.home() / ".local/share/applications"),
              "/var/lib/flatpak/exports/share/applications", str(Path.home() / ".local/share/flatpak/exports/share/applications")):
        for f in Path(d).glob("*.desktop") if Path(d).is_dir() else []:
            try:
                txt = f.read_text(encoding="utf-8", errors="replace")
                txt = txt[txt.find("[Desktop Entry]"):].split("\n[", 1)[0]       # solo esa seccion (no las acciones)
            except OSError:
                continue
            m = re.search(r"^Name=(.+)$", txt, re.M)
            if m and not re.search(r"^NoDisplay=true", txt, re.M) and len(m.group(1)) <= 24 and not RX_SISTEMA.search(m.group(1)):
                nombres.append(m.group(1).strip())
    return sorted(set(nombres), key=str.lower)


# herramientas del sistema que nadie nombra por voz: solo meten ruido en la pista
RX_SISTEMA = re.compile(r"(?i)^(cosmic|gnome|ibus|qt\d|nvidia|nsight)\b|settings|preferences|support|viewer|monitor|statistics|"
                        r"profiler|server|method|scanner|analyzer|roller|flasher|printers|fonts|disks|passwords|help|repoman|"
                        r"texinfo|uninstall|manager|editor|terminal|store")


def pista() -> str:
    """Pista para Whisper: programas instalados, palabras en ingles comunes, el vocabulario del usuario y frases con Klem.
    Se rearma cada minuto (por si instala algo o cambia el vocabulario en la app)."""
    if time.time() - _pista["t"] > 60:
        try:
            programas = ", ".join(nombres_programas()[-40:])
            programas = programas[-400:].split(", ", 1)[-1] if len(programas) > 400 else programas    # sin cortar palabras
        except Exception:
            programas = ""
        propio = str(ajustes().get("vocabulario") or "").strip()
        _pista.update(t=time.time(), texto=" ".join(x for x in (programas + ".", INGLES + ".", propio and propio + ".", PISTA_FIJA) if x))
    return _pista["texto"]


def corregir(texto: str) -> str:
    for patron, bien in (ajustes().get("correcciones") or {}).items():
        try:
            texto = re.sub(patron, bien, texto, flags=re.I)
        except re.error:
            pass
    return texto


def log(*a) -> None:
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---------------------------------------------------------------- audio
class Microfono:
    """parecord en un hilo: deja trozos de 0,1 s (int16) en una cola. Sin cancelacion de eco, mientras habla Klem se
    descartan (para que no se escuche a si mismo)."""

    def __init__(self) -> None:
        self.cola: queue.Queue = queue.Queue(maxsize=600)
        self.sordo_hasta = 0.0
        self.eco = False                                # leyendo el microfono con cancelacion de eco (klem_eco_mic)
        threading.Thread(target=self._leer, daemon=True).start()

    def _leer_windows(self) -> None:
        while True:
            try:
                for datos in audio_win.grabar(TASA, TROZO, MIC):
                    self._guardar(datos)
            except Exception as e:
                log("Microfono:", e)
            log("El microfono se corto; lo vuelvo a abrir en 2 s")
            time.sleep(2)

    def _guardar(self, datos: bytes) -> None:
        if time.time() < self.sordo_hasta:
            return
        try:
            self.cola.put_nowait(datos)
        except queue.Full:                              # nadie lee (esperando una respuesta larga): se pierde lo viejo
            with_suppress(self.cola.get_nowait)
            with_suppress(self.cola.put_nowait, datos)

    def _leer(self) -> None:
        if WINDOWS:
            return self._leer_windows()
        while True:
            mic = elegir_mic()
            self.eco = preparar_eco(mic)
            mic = ECO_MIC if self.eco else mic
            p = subprocess.Popen(["parecord", "--raw", f"--rate={TASA}", "--channels=1", "--format=s16le",
                                  "--latency-msec=50", *([f"--device={mic}"] if mic else [])], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            while True:
                datos = p.stdout.read(TROZO * 2)
                if not datos or len(datos) < TROZO * 2:
                    break
                self._guardar(datos)
            p.kill()
            log("El microfono se corto; lo vuelvo a abrir en 2 s")
            time.sleep(2)

    def vaciar(self) -> None:
        while not self.cola.empty():
            with_suppress(self.cola.get_nowait)

    def trozo(self, espera: float = 1.0) -> bytes | None:
        try:
            return self.cola.get(timeout=espera)
        except queue.Empty:
            return None


def with_suppress(f, *a):
    try:
        return f(*a)
    except Exception:
        return None


def puerto_vivo(url: str) -> bool:
    try:
        return httpx.get(url, timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


def limpiar(texto: str) -> str:
    """Lo mismo que hace servidor_habla.py antes de Kokoro: sin codigo, enlaces ni simbolos de markdown."""
    texto = re.sub(r"```.*?```", " ", texto, flags=re.S)
    texto = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", texto)
    texto = re.sub(r"https?://\S+", " ", texto)
    texto = re.sub(r"[*_#>`|~]+", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def energia(datos: bytes) -> float:
    x = np.frombuffer(datos, dtype=np.int16).astype(np.float32)
    return float(np.sqrt(np.mean(x * x))) if x.size else 0.0


def a_wav(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TASA)
        w.writeframes(pcm)
    return buf.getvalue()


def tono(frecs: tuple, ms: int = 130) -> bytes:
    """Pitido corto (WAV): (880, 1320) = te escucho, (660, 440) = no entendi / cancelado."""
    partes = []
    for f in frecs:
        t = np.arange(int(TASA * ms / 1000)) / TASA
        env = np.minimum(1, np.minimum(t, t[::-1]) * 60)              # sin chasquidos
        partes.append((np.sin(2 * np.pi * f * t) * env * 0.25 * 32767).astype(np.int16))
    return a_wav(np.concatenate(partes).tobytes())


def con_silencio_inicial(wav: bytes, segundos: float = 0.7) -> bytes:
    """Los audifonos Bluetooth se duermen sin sonido y se comen el primer ~0,5 s al despertar: un pitido de 0,1 s no se
    escuchaba nunca (27-10, A200). Se antepone silencio solo si la salida es Bluetooth."""
    try:
        sink = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True, timeout=3).stdout
        if not sink.startswith("bluez_output"):
            return wav
        with wave.open(io.BytesIO(wav)) as w:
            params, datos = w.getparams(), w.readframes(w.getnframes())
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setparams(params)
            w.writeframes(b"\0" * int(params.framerate * segundos) * params.sampwidth * params.nchannels + datos)
        return buf.getvalue()
    except Exception:
        return wav


class Parlante:
    def __init__(self, mic: Microfono) -> None:
        self.mic = mic
        self.proceso: subprocess.Popen | None = None
        self._cache: dict[str, bytes] = {}

    def tocar(self, wav: bytes, esperar: bool = True) -> None:
        if WINDOWS:
            self.proceso = audio_win.Sonido(wav)
            self.mic.sordo_hasta = self.proceso.fin + 0.4
            if esperar:
                self.proceso.wait()
                self.mic.sordo_hasta = time.time() + 0.3
                self.mic.vaciar()
            return
        wav = con_silencio_inicial(wav)
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            f.write(wav)
        try:
            with wave.open(io.BytesIO(wav)) as w:
                dur = w.getnframes() / w.getframerate()
        except Exception:
            dur = 5
        eco = self.mic.eco                                     # con eco el microfono sigue abierto (para interrumpirla)
        if not eco:
            self.mic.sordo_hasta = time.time() + dur + 0.4
        self.proceso = subprocess.Popen(["paplay", *([f"--device={ECO_VOZ}"] if eco else []), f.name],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if esperar:
            self.proceso.wait()
            os.unlink(f.name)
            if not eco:
                self.mic.sordo_hasta = time.time() + 0.3
                self.mic.vaciar()

    def qwen_disponible(self) -> bool:
        """Qwen3-TTS 0.6B (~2,5 GB) solo cabe en la tarjeta junto al modelo rapido (Bonsai 9B, ~2,5 GB): con otro
        modelo cargado o en modo juego se habla con Kokoro (CPU)."""
        if ajustes()["motor"] != "qwen":
            return False
        try:
            est = httpx.get(f"{ORQ}/api/estado", timeout=5).json()
            if est.get("modo") == "juego":
                return False
            rapido = httpx.get(f"{ORQ}/api/config", timeout=5).json().get("roles", {}).get("rapido")
            return (est.get("modelo") or {}).get("id") in (None, rapido)
        except (httpx.HTTPError, ValueError):
            return False

    def qwen(self, texto: str) -> bytes | None:
        try:
            if not puerto_vivo(f"{VOZ_URL}/salud"):
                httpx.post(f"{ORQ}/api/servicio", json={"nombre": "voz", "accion": "iniciar", "abrir": False}, timeout=30)
                for _ in range(60):
                    if puerto_vivo(f"{VOZ_URL}/salud"):
                        break
                    time.sleep(1)
            t = time.time()
            r = httpx.post(f"{VOZ_URL}/tts", json={"texto": limpiar(texto), "voz": ajustes()["vozQwen"], "idioma": "es",
                                                   "tamano": "0.6B"}, timeout=180)
            r.raise_for_status()
            nombre = r.json()["archivo"]
            wav = httpx.get(f"{VOZ_URL}/archivo/{nombre}", timeout=30).content
            with_suppress((VOZ_SALIDAS / nombre).unlink)            # no llenar la galeria con cada respuesta
            log(f"Qwen3-TTS: {r.json().get('segundos')} s de audio en {time.time() - t:.1f} s")
            return wav
        except (httpx.HTTPError, KeyError, ValueError) as e:
            log("Qwen3-TTS fallo, hablo con Kokoro:", e)
            return None

    def sintetizar(self, texto: str, guardar: bool = False, qwen: bool | None = None) -> bytes | None:
        """El wav de un texto (Qwen3-TTS si cabe, si no Kokoro). guardar: frases fijas, se recuerdan y van con Kokoro."""
        texto = limpiar(texto).strip()
        if not texto:
            return None
        wav = self._cache.get(texto)
        if wav is not None:
            return wav
        if not guardar and (self.qwen_disponible() if qwen is None else qwen):
            wav = self.qwen(texto)
        if wav is None:
            try:
                r = httpx.post(f"{HABLA}/v1/audio/speech", json={"input": texto, "voice": ajustes()["vozKokoro"], "response_format": "wav"},
                               timeout=120)
                r.raise_for_status()
                wav = r.content
            except httpx.HTTPError as e:
                log("Kokoro no respondio:", e)
                return None
            if guardar:
                self._cache[texto] = wav
        return wav

    def decir(self, texto: str, guardar: bool = False) -> None:
        if not texto.strip():
            return
        wav = self.sintetizar(texto, guardar)
        self.tocar(wav if wav else tono((660, 440)))

    def calentar(self) -> None:
        """Si Klem va a hablar con Qwen y el servidor de voz esta apagado, lo prende YA (en paralelo con Whisper y el
        modelo): arrancar en frio eran ~10 s antes de la primera palabra."""
        def prender():
            try:
                if self.qwen_disponible() and not puerto_vivo(f"{VOZ_URL}/salud"):
                    log("Prendo el servidor de voz mientras piensa")
                    httpx.post(f"{ORQ}/api/servicio", json={"nombre": "voz", "accion": "iniciar", "abrir": False}, timeout=30)
            except httpx.HTTPError:
                pass
        threading.Thread(target=prender, daemon=True).start()


class Habla:
    """Dice la respuesta frase por frase mientras el modelo la sigue escribiendo: un hilo sintetiza (la frase siguiente
    mientras suena la anterior) y otro reproduce, en orden."""
    # fin de frase: punto, signo... o un salto de linea (las listas no traen punto: "1. Leer texto\n2. Recordar...")
    FIN_FRASE = re.compile(r"^(.+?(?:[!?…:;](?=\s)|(?<!\d)\.(?=\s)|(?=\n)))(\s+)", re.S)   # "1." de una lista no corta

    def __init__(self, boca: Parlante) -> None:
        self.boca = boca
        self.qwen = boca.qwen_disponible()          # una vez por respuesta, no por frase
        self.pendiente = ""
        self.dichos = 0                             # caracteres mandados a decir
        self.dicho = ""                             # y el texto (para no confundir su propio eco con un pedido)
        self.cortado = False                        # la interrumpieron: no dice nada mas
        self.textos: queue.Queue = queue.Queue()
        self.audios: queue.Queue = queue.Queue()
        self.hilos = [threading.Thread(target=self._sintetizar, daemon=True), threading.Thread(target=self._tocar, daemon=True)]
        for h in self.hilos:
            h.start()

    def agregar(self, trozo: str) -> None:
        """Texto que va llegando: cada frase completa se manda a decir de inmediato."""
        self.pendiente += trozo
        while True:
            m = self.FIN_FRASE.match(self.pendiente)
            largo = len(self.pendiente) > 220 and self.pendiente.rfind(", ", 0, 220)
            if m and len(m.group(1).strip()) >= 3:
                frase, self.pendiente = m.group(1), self.pendiente[m.end():]
            elif largo and largo > 40:                 # frase muy larga sin punto: se corta en una coma
                frase, self.pendiente = self.pendiente[:largo + 1], self.pendiente[largo + 2:]
            else:
                return
            self._decir(frase)

    def soltar(self) -> None:
        """Lo que quedo sin punto final (al terminar, o antes de usar una herramienta: "voy a abrir Steam")."""
        if self.pendiente.strip():
            self._decir(self.pendiente)
        self.pendiente = ""

    def _decir(self, frase: str) -> None:
        frase = re.sub(r"<think>.*?</think>", "", frase, flags=re.S).strip()
        if not frase or self.dichos > MAX_HABLAR or self.cortado:
            return
        self.dichos += len(frase)
        self.dicho += " " + frase
        self.textos.put(frase if self.dichos <= MAX_HABLAR else frase + " El resto lo dejé en el chat.")

    def _sintetizar(self) -> None:
        try:
            while (frase := self.textos.get()) is not None:
                if self.cortado:
                    continue
                try:
                    self.audios.put(self.boca.sintetizar(frase, qwen=self.qwen))
                except Exception as e:                     # una frase que falla no deja mudo (ni colgado) al resto
                    log("No pude sintetizar:", type(e).__name__, e)
        finally:
            self.audios.put(None)                          # sin esto, _tocar esperaba para siempre y el oido quedaba pegado

    def _tocar(self) -> None:
        while (wav := self.audios.get()) is not None:
            if wav and not self.cortado:
                try:
                    self.boca.tocar(wav)
                except Exception as e:
                    log("No pude reproducir:", type(e).__name__, e)

    def esperar(self) -> None:
        """Termina: dice lo que falta y espera a que suene todo."""
        self.soltar()
        self.textos.put(None)
        for h in self.hilos:
            h.join()

    def cortar(self) -> None:
        """La interrumpieron: calla ya y bota lo que faltaba decir."""
        self.cortado = True
        p = self.boca.proceso
        if p is not None and p.poll() is None:
            p.kill()

    def reanudar(self) -> None:
        """Despues de esperar() (ej. para preguntar si/no), sigue diciendo lo que llegue."""
        self.textos, self.audios = queue.Queue(), queue.Queue()
        self.hilos = [threading.Thread(target=self._sintetizar, daemon=True), threading.Thread(target=self._tocar, daemon=True)]
        for h in self.hilos:
            h.start()

    @property
    def hablo(self) -> bool:
        return self.dichos > 0


# ---------------------------------------------------------------- escuchar
class Escucha:
    """Corta el microfono en frases con Silero VAD (ventanas de 32 ms, ~0,1 ms cada una en la CPU). Una frase empieza
    con ~0,1 s seguido de voz (se le pegan los 0,4 s de antes: el comienzo de "Klem") y termina con pausaFin s sin voz."""
    VENTANA = 512
    INICIO = 3                    # ventanas seguidas con voz para empezar
    PREVIO = 12                   # ventanas de antes que se pegan al principio
    VOZ, SIN_VOZ = 0.5, 0.35      # probabilidad para "hay voz" y para "ya no hay" (histeresis)

    def __init__(self, mic: Microfono) -> None:
        from faster_whisper.vad import get_vad_model
        self.mic = mic
        self.vad = get_vad_model()
        self.reiniciar()

    def reiniciar(self) -> None:
        self.h = np.zeros((1, 1, 128), np.float32)
        self.c = np.zeros((1, 1, 128), np.float32)
        self.ctx = np.zeros(64, np.float32)
        self.resto = np.zeros(0, np.float32)

    def ventanas(self, espera: float = 1.0) -> list[tuple[np.ndarray, float]]:
        """Las ventanas que trae el proximo trozo del microfono, con la probabilidad de voz de cada una."""
        t = self.mic.trozo(espera)
        if t is None:
            return []
        x = np.concatenate([self.resto, np.frombuffer(t, np.int16).astype(np.float32) / 32768])
        n = len(x) // self.VENTANA * self.VENTANA
        salida = []
        for i in range(0, n, self.VENTANA):
            v = x[i:i + self.VENTANA]
            p, self.h, self.c = self.vad.session.run(None, {"input": np.concatenate([self.ctx, v])[None, :],
                                                            "h": self.h, "c": self.c})
            self.ctx = v[-64:]
            salida.append((v, float(np.asarray(p).reshape(-1)[0])))
        self.resto = x[n:]
        return salida

    def frase(self, esperar_inicio: float | None = None, pausa: float | None = None,
              alto: threading.Event | None = None) -> bytes:
        """La proxima frase (pcm int16). Con esperar_inicio: b"" si nadie habla en ese tiempo; con alto: b"" al marcarlo."""
        fin = round((pausa or pausa_fin()) * TASA / self.VENTANA)
        maximo = MAX_PEDIDO * TROZO // self.VENTANA
        previo: list[np.ndarray] = []
        voz: list[np.ndarray] = []
        seguidas = silencio = 0
        inicio = time.time()
        while not (alto and alto.is_set()):
            for v, p in self.ventanas():
                if not voz:
                    previo = (previo + [v])[-self.PREVIO:]
                    seguidas = seguidas + 1 if p > self.VOZ else 0
                    if seguidas >= self.INICIO:
                        voz = list(previo)
                    continue
                voz.append(v)
                silencio = 0 if p > self.SIN_VOZ else silencio + 1
                if silencio >= fin or len(voz) >= maximo:
                    voz = voz[:len(voz) - max(0, silencio - 6)]        # sin el silencio del final (deja ~0,2 s)
                    return (np.concatenate(voz) * 32767).astype(np.int16).tobytes()
            if not voz and esperar_inicio is not None and time.time() - inicio > esperar_inicio:
                return b""
        return b""


def guardar_frase(pcm: bytes) -> None:
    """Las ultimas 10 frases que oyo, en DATOS/ultimas (para revisar el microfono si no despierta)."""
    d = DATOS / "ultimas"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{time.strftime('%H%M%S')}.wav").write_bytes(a_wav(pcm))
    for viejo in sorted(d.glob("*.wav"))[:-10]:
        with_suppress(viejo.unlink)


class Oreja:
    """Whisper small en la CPU (int8): ~1 s por frase de 5 s con 4 hilos."""

    def __init__(self) -> None:
        from faster_whisper import WhisperModel
        t = time.time()
        self.m = WhisperModel(WHISPER, device="cpu", compute_type="int8", cpu_threads=HILOS,
                              download_root=str(DATOS / "modelos" / "whisper"))
        log(f"Whisper {WHISPER} listo en {time.time() - t:.1f} s")

    def __call__(self, pcm: bytes) -> str:
        if len(pcm) < TASA * 2 * 0.3:
            return ""
        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768
        segs, _ = self.m.transcribe(x, language="es", beam_size=1, initial_prompt=pista(), vad_filter=True,
                                    without_timestamps=True, condition_on_previous_text=False)
        texto = corregir(" ".join(s.text for s in segs).strip())
        return "" if re.fullmatch(r"\W*(suscr[ií]bete|gracias por ver\w*|subt[ií]tulos\b.*)\W*", texto, re.I) else texto


def sin_clave(texto: str) -> str:
    return RX_PREFIJO.sub("", texto).strip()


def es_eco(texto: str, dicho: str) -> bool:
    """Lo que oyo es Klem misma (lo que la cancelacion de eco no alcanzo a borrar): casi todas las palabras (sin la
    clave) estan en lo que va diciendo. Con menos de 3 palabras no se sabe: cuenta como del usuario."""
    palabras = re.findall(r"\w+", sin_clave(texto).lower())
    suyas = set(re.findall(r"\w+", dicho.lower()))
    return len(palabras) >= 3 and sum(p in suyas for p in palabras) >= 0.8 * len(palabras)


class Vigia:
    """Con cancelacion de eco, mientras Klem piensa o habla sigue escuchando: "para" / "callate" la corta, y "Klem, <otra
    cosa>" la corta y pasa a eso. Sin eco no corre (el microfono esta sordo mientras suena la voz)."""

    def __init__(self, oido: "Oido", habla: Habla) -> None:
        self.oido, self.habla = oido, habla
        self.texto = ""                          # lo que dijo al interrumpirla ("" = no la interrumpieron)
        self.alto = threading.Event()
        self.hilo: threading.Thread | None = None

    def iniciar(self) -> None:
        if self.texto or not (self.oido.mic.eco and ajustes().get("interrumpir", True)):
            return
        self.alto.clear()
        self.oido.esc.reiniciar()
        self.hilo = threading.Thread(target=self._vigilar, daemon=True)
        self.hilo.start()

    def parar(self) -> None:
        self.alto.set()
        if self.hilo is not None:
            self.hilo.join()
            self.hilo = None

    def _vigilar(self) -> None:
        while not self.alto.is_set():
            pcm = self.oido.esc.frase(alto=self.alto)
            texto = self.oido.oir(pcm) if pcm else ""
            if not texto or self.alto.is_set():
                continue
            if not (RX_DETENER.match(texto) or RX_DETENER.match(sin_clave(texto)) or RX_PREFIJO.match(texto)) \
                    or es_eco(texto, self.habla.dicho):
                log("Oi mientras hablaba (no la corto):", texto)
                continue
            log("Interrumpida:", texto)
            self.texto = texto
            self.habla.cortar()
            self.oido.chat.detener()
            return


# ---------------------------------------------------------------- chat
class Chat:
    def __init__(self) -> None:
        self.http = httpx.Client(base_url=ORQ, headers={"User-Agent": "klem-oido"}, timeout=httpx.Timeout(30, read=None))
        self.cid = ""

    def asegurar(self) -> str:
        conf = json.loads(CONF.read_text()) if CONF.exists() else {}
        cid = conf.get("chat", "")
        r = self.http.get(f"/api/chats/{cid}") if cid else None
        viejo = r is not None and r.status_code == 200 and \
            time.time() - float(r.json().get("actualizado") or 0) > float(ajustes().get("sesionMinutos") or 10) * 60
        modelo = (r.json().get("modelo") if r is not None and r.status_code == 200 else "") or "rapido"   # el que eligio en la app
        if viejo:                    # conversacion nueva: el chat anterior queda archivado (se ve en la app)
            with_suppress(lambda: self.http.post(f"/api/chats/{cid}", json={"archivado": True}))
            log("Conversacion nueva (la anterior quedo archivada)")
        elif r is not None and r.status_code == 200:
            if r.json().get("sistema") != SISTEMA_VOZ:                # instrucciones nuevas tras actualizar oido.py
                self.http.post(f"/api/chats/{cid}", json={"sistema": SISTEMA_VOZ})
            self.cid = cid
            return cid
        d = self.http.post("/api/chats", json={"titulo": "🎙 Voz", "herramientas": ["auto", "escritorio"], "modelo": modelo,
                                               "sistema": SISTEMA_VOZ, "pensar": False}).json()
        self.cid = d["id"]
        CONF.parent.mkdir(parents=True, exist_ok=True)
        CONF.write_text(json.dumps({**conf, "chat": self.cid}, indent=2))
        log("Chat de voz nuevo:", self.cid)
        return self.cid

    def detener(self) -> None:
        with_suppress(lambda: self.http.post(f"/api/chats/{self.asegurar()}/detener"))

    def _abrir(self, cid: str, texto: str) -> httpx.Response:
        """El stream de la respuesta. Recien cortada ("Klem, otra cosa"), lo anterior tarda un momento en soltar el chat
        (409): se reintenta unos segundos."""
        for _ in range(10):
            r = self.http.send(self.http.build_request("POST", f"/api/chats/{cid}/enviar", json={"texto": con_hora(texto)}),
                               stream=True)
            if r.status_code != 409:
                return r
            r.close()
            time.sleep(0.3)
        return r

    def enviar(self, texto: str, aprobar, habla: "Habla | None" = None) -> str:
        """Manda el pedido y devuelve la respuesta final. aprobar(titulo, mensaje) -> bool contesta las confirmaciones.
        habla: recibe el texto a medida que llega (se dice frase por frase)."""
        cid = self.asegurar()
        partes: list[str] = []
        with closing(self._abrir(cid, texto)) as r:
            if r.status_code == 409:
                return "Todavia estoy respondiendo lo anterior. Di: Klem, para, si quieres cortarlo."
            if r.status_code >= 400:
                return "El orquestador no me contesto bien."
            for linea in r.iter_lines():
                if not linea.startswith("data: ") or linea == "data: [DONE]":
                    continue
                ev = json.loads(linea[6:])
                t = ev.get("t")
                if t == "texto":
                    partes.append(ev.get("texto", ""))
                    if habla:
                        habla.agregar(ev.get("texto", ""))
                elif t == "herramienta":
                    partes.clear()                                  # lo de antes de la herramienta era "voy a..."
                    if habla:
                        habla.soltar()                              # ...y se dice ya: avisa que esta haciendo algo
                    log("Herramienta:", ev.get("nombre"), json.dumps(ev.get("args"), ensure_ascii=False)[:120])
                elif t == "aprobacion":
                    if habla:
                        habla.esperar()                             # que termine de hablar antes de preguntar
                    si = aprobar(ev.get("titulo", ""), ev.get("mensaje", ""))
                    if habla:
                        habla.reanudar()
                    with_suppress(lambda: self.http.post(f"/api/aprobaciones/{ev['id']}/{'si' if si else 'no'}"))
                elif t == "error":
                    return "Hubo un error: " + str(ev.get("texto", ""))[:150]
        texto = "".join(partes)
        return re.sub(r"<think>.*?</think>", "", texto, flags=re.S).strip()


# ---------------------------------------------------------------- bucle
class Oido:
    def __init__(self) -> None:
        self.oir = Oreja()
        self.mic = Microfono()
        self.boca = Parlante(self.mic)
        self.chat = Chat()
        self.esc = Escucha(self.mic)

    def aprobar(self, titulo: str, mensaje: str) -> bool:
        detalle = mensaje.split("\n")[-1][:160]
        for _ in range(2):
            self.boca.decir(f"{titulo}: {detalle}. ¿Lo hago? Di sí o no.")
            self.boca.tocar(tono((880, 1320)))
            resp = self.oir(self.esc.frase(esperar_inicio=8))
            log("Confirmacion:", resp)
            if RX_NO.search(resp):
                self.boca.decir("Ok, no lo hago.")
                return False
            if RX_SI.search(resp):
                return True
        self.boca.decir("No te entendí, así que no lo hago.")
        return False

    def atender(self, texto: str) -> None:
        texto = sin_clave(texto)
        log("Pedido:", texto or "(solo la palabra clave)")
        self.boca.calentar()
        if not texto:                                              # dijo solo "Klem": ahora el pedido
            self.boca.tocar(tono((880, 1320)))
            texto = sin_clave(self.oir(self.esc.frase(esperar_inicio=6)))
            log("Pedido:", texto or "(nada)")
            if not texto:
                self.boca.tocar(tono((660, 440)))
                return
        if self.responder(texto):
            self.conversar()

    def conversar(self) -> None:
        """Despues de responder sigue escuchando unos segundos: la conversacion sigue sin decir "Klem" cada vez. Termina
        con silencio o con "gracias" / "eso es todo"."""
        while True:
            ventana = float(ajustes().get("seguirEscuchando") or 0)
            if ventana <= 0:
                return
            self.boca.tocar(tono((990,), 50))                       # "te sigo escuchando"
            self.mic.vaciar()
            self.esc.reiniciar()
            pcm = self.esc.frase(esperar_inicio=ventana)
            texto = sin_clave(self.oir(pcm)) if pcm else ""
            log("Sigue:", texto or "(nada: fin de la conversacion)")
            if not texto or RX_FIN.match(texto):
                self.boca.tocar(tono((660, 440)))
                return
            if not self.responder(texto):
                return

    def responder(self, texto: str) -> bool:
        """Atiende un pedido ya escrito. True si respondio (la conversacion puede seguir)."""
        if RX_APAGAR.search(texto) and len(texto) < 40:
            self.boca.decir("Dejo de escuchar. Para despertarme, enciéndeme desde la app." if WINDOWS else
                            "Dejo de escuchar. Para despertarme, aprieta Super, Shift y V.", guardar=True)
            self.boca.tocar(tono((660, 440)))
            if WINDOWS:                          # lo cierra el orquestador, que es quien lo abrio
                with_suppress(lambda: httpx.post(f"{ORQ}/api/servicio", json={"nombre": "oido", "accion": "detener", "abrir": False}, timeout=10))
                return False
            subprocess.run(["systemctl", "--user", "disable", "--now", "klem-oido"])   # se apaga a si mismo
            return False
        if RX_DETENER.match(texto):
            self.chat.detener()
            self.boca.tocar(tono((660, 440)))
            return False
        self.boca.tocar(tono((1320,), 60), esperar=False)           # "entendido, pensando"
        habla = Habla(self.boca)
        vigia = Vigia(self, habla)

        def aprobar(titulo: str, mensaje: str) -> bool:            # el si/no lo escucha aprobar(), no el vigia
            vigia.parar()
            try:
                return self.aprobar(titulo, mensaje)
            finally:
                vigia.iniciar()
        t0 = time.time()
        vigia.iniciar()
        try:
            resp = self.chat.enviar(texto, aprobar, habla)
        except httpx.HTTPError as e:
            log("Orquestador:", e)
            resp = "No me pude conectar con Klem. ¿Está corriendo el orquestador?"
            habla.agregar(resp + " ")
        habla.esperar()
        vigia.parar()
        if vigia.texto:
            return self.interrumpida(vigia.texto)
        log(f"Respuesta ({time.time() - t0:.1f} s hasta terminar de hablar):", resp[:200])
        if not habla.hablo:                                         # 409, error, o una respuesta vacia
            self.boca.decir(resp or "Listo.")
        return True

    def interrumpida(self, texto: str) -> bool:
        """La cortaron mientras pensaba o hablaba: "para" = se calla; "Klem" solo = espera el pedido nuevo; "Klem, otra
        cosa" = responde eso."""
        pedido = sin_clave(texto)
        if RX_DETENER.match(pedido or texto):
            self.boca.tocar(tono((660, 440)))
            return False
        if not pedido:
            self.boca.tocar(tono((880, 1320)))
            self.mic.vaciar()
            self.esc.reiniciar()
            pedido = sin_clave(self.oir(self.esc.frase(esperar_inicio=6)))
            log("Pedido:", pedido or "(nada)")
            if not pedido:
                self.boca.tocar(tono((660, 440)))
                return False
        return self.responder(pedido)

    def correr(self, probar: bool = False) -> None:
        """Escucha frase por frase (detector de voz) y revisa cada una con Whisper: si empieza con "Klem", la atiende."""
        log(f"Escuchando. Palabra clave: {CLAVES}")
        while True:
            pcm = self.esc.frase()
            if len(pcm) < TASA * 2 * 0.3:            # menos de 0,3 s: un golpe, no una frase
                continue
            t0 = time.time()
            texto = self.oir(pcm)
            if not texto:
                continue
            log(f"Oi: {texto}  ({time.time() - t0:.1f} s para {len(pcm) / TASA / 2:.1f} s de voz)")
            guardar_frase(pcm)
            if RX_PREFIJO.match(texto) and not probar:
                if sin_clave(texto):          # "Klem, me podrias hacer..." y una pausa: si sigue hablando, es el mismo pedido
                    resto = self.esc.frase(esperar_inicio=1.0)
                    if resto:
                        texto += " " + self.oir(resto)
                self.atender(texto)
                self.mic.vaciar()
                self.esc.reiniciar()


def main() -> None:
    if "--texto" in sys.argv:
        o = Oido.__new__(Oido)
        o.mic = Microfono()
        o.boca, o.chat, o.oir = Parlante(o.mic), Chat(), Oreja()
        o.esc = Escucha(o.mic)
        o.responder(sys.argv[sys.argv.index("--texto") + 1])
        return
    Oido().correr(probar="--probar" in sys.argv)


if __name__ == "__main__":
    main()
