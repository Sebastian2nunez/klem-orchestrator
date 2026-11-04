"""Control por voz (servicios/oido.py): lo que no necesita microfono ni Whisper."""
import json
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "servicios"))
import oido  # noqa: E402


def test_correcciones_y_fin_de_conversacion(monkeypatch, tmp_path):
    """28-10: "Abre Mestil" era "Abre Steam". "gracias" termina la conversacion, pero no si sigue un pedido."""
    monkeypatch.setattr(oido, "CONF", tmp_path / "oido.json")
    assert oido.corregir("Abre Mestil por favor") == "Abre Steam por favor"
    assert oido.corregir("abre estim") == "abre Steam"
    (tmp_path / "oido.json").write_text(json.dumps({"correcciones": {r"\bbonzai\b": "Bonsai"}}))
    assert oido.corregir("carga bonzai") == "carga Bonsai"
    assert oido.RX_FIN.match("Gracias.") and oido.RX_FIN.match("ok, eso es todo")
    assert not oido.RX_FIN.match("gracias, ahora abre Steam")


def test_pausa_y_vocabulario_desde_los_ajustes(monkeypatch, tmp_path):
    monkeypatch.setattr(oido, "CONF", tmp_path / "oido.json")
    assert oido.pausa_fin() == 1.2                                      # segundos sin voz (detector), antes 0,9 de "silencio"
    (tmp_path / "oido.json").write_text(json.dumps({"pausaFin": 2, "vocabulario": "Monster Hunter Wilds"}))
    assert oido.pausa_fin() == 2.0
    monkeypatch.setattr(oido, "nombres_programas", lambda: ["Steam", "Discord"])
    oido._pista["t"] = 0
    p = oido.pista()
    assert "Monster Hunter Wilds" in p and "Steam, Discord" in p and p.endswith(oido.PISTA_FIJA)


def test_habla_frase_por_frase_y_en_orden():
    """La respuesta se dice mientras llega: cada frase completa sale al tiro, en orden, y lo de antes de una herramienta
    ("voy a abrir Steam") tambien."""
    import time
    dicho = []

    class Boca:
        def qwen_disponible(self):
            return False

        def sintetizar(self, texto, guardar=False, qwen=None):
            time.sleep(0.01)
            return texto.encode()

        def tocar(self, wav, esperar=True):
            dicho.append(wav.decode())
    h = oido.Habla(Boca())
    for trozo in ("Voy a ", "abrir Steam"):
        h.agregar(trozo)
    h.soltar()                                    # llego una herramienta
    for trozo in ("Listo. Quedó ab", "ierto en tu pantalla. Ver", "sión 3.5 instalada"):
        h.agregar(trozo)
    h.esperar()
    assert dicho == ["Voy a abrir Steam", "Listo.", "Quedó abierto en tu pantalla.", "Versión 3.5 instalada"]
    assert h.hablo
    dicho.clear()
    h = oido.Habla(Boca())                        # una lista sin puntos: cada item es una frase (antes, 37 s de un tiron)
    h.agregar("Puedo:\n1. Leer texto en voz alta\n2. Recordar datos tuyos\n3. Abrir programas")
    h.esperar()
    assert dicho == ["Puedo:", "1. Leer texto en voz alta", "2. Recordar datos tuyos", "3. Abrir programas"]
    dicho.clear()
    h = oido.Habla(Boca())                        # largo: se corta y avisa que el resto quedo en el chat
    h.agregar("Esta es una frase bastante larga que sigue y sigue. " * 12)
    h.esperar()
    assert sum(len(x) for x in dicho) < 320 and dicho[-1].endswith("El resto lo dejé en el chat.")


def test_el_zumbido_del_microfono_no_es_una_frase():
    """28-10: con el volumen, el zumbido del microfono (~800 rms) dejaba frases de 30 s. El detector de voz lo ignora."""
    pytest.importorskip("faster_whisper")         # esta en el venv del oido (~/ia/venvs/oido), no en el del orquestador
    rng = np.random.default_rng(0)
    t = np.arange(16000 * 3) / 16000
    zumbido = (np.sin(2 * np.pi * 50 * t) * 900 + rng.normal(0, 300, t.size)).astype(np.int16).tobytes()
    trozos = [zumbido[i:i + oido.TROZO * 2] for i in range(0, len(zumbido), oido.TROZO * 2)]

    class Mic:
        def trozo(self, espera=1.0):
            return trozos.pop(0) if trozos else None
    assert oido.Escucha(Mic()).frase(esperar_inicio=0.5) == b""


def test_una_frase_que_falla_no_cuelga_el_oido():
    """28-10: si sintetizar lanzaba una excepcion, el hilo que reproduce esperaba para siempre y el oido quedaba pegado."""
    dicho = []

    class Boca:
        def qwen_disponible(self):
            return False

        def sintetizar(self, texto, guardar=False, qwen=None):
            if "rompe" in texto:
                raise ValueError("falla rara")
            return texto.encode()

        def tocar(self, wav, esperar=True):
            dicho.append(wav.decode())
    h = oido.Habla(Boca())
    h.agregar("Hola. Esto rompe. Chao. ")
    h.esperar()                                   # antes: no volvia nunca
    assert dicho == ["Hola.", "Chao."]


def test_interrumpirla_mientras_habla(monkeypatch):
    """28-10: con cancelacion de eco, "Klem, otra cosa" la corta (calla, detiene el chat y queda el pedido nuevo); lo que
    no empieza con "Klem" ni es "para", o es su propio eco, no la corta."""
    import threading
    import time
    monkeypatch.setattr(oido, "ajustes", lambda: {**oido.DEFECTO, "interrumpir": True})
    oidas = ["que bueno el clima", "Abro Steam y listo ahora", "Klem, mejor abre Discord"]   # usuario, eco, usuario
    detenido = threading.Event()

    class Proceso:
        matado = False

        def poll(self):
            return None

        def kill(self):
            Proceso.matado = True

    class Boca:
        proceso = Proceso()

        def qwen_disponible(self):
            return False

    class Esc:
        def reiniciar(self):
            pass

        def frase(self, alto=None):
            time.sleep(0.01)
            return b"x" if oidas else (alto.wait(5) and b"")

    class Falso:
        mic = type("M", (), {"eco": True})()
        esc = Esc()
        chat = type("C", (), {"detener": lambda self: detenido.set()})()

        def oir(self, pcm):
            return oidas.pop(0)
    h = oido.Habla.__new__(oido.Habla)
    h.boca, h.dicho, h.cortado = Boca(), " Abro Steam y listo, ahora.", False
    v = oido.Vigia(Falso(), h)
    v.iniciar()
    assert detenido.wait(5)
    v.parar()
    assert v.texto == "Klem, mejor abre Discord" and h.cortado and Proceso.matado
    v.iniciar()                                   # ya la cortaron: no vuelve a vigilar (ej. tras una confirmacion)
    assert v.hilo is None
    Falso.mic.eco = False                         # sin eco no vigila (el microfono esta sordo mientras habla)
    v2 = oido.Vigia(Falso(), h)
    v2.iniciar()
    assert v2.hilo is None


def test_cortada_no_dice_lo_que_faltaba():
    dicho = []

    class Boca:
        proceso = None

        def qwen_disponible(self):
            return False

        def sintetizar(self, texto, guardar=False, qwen=None):
            return texto.encode()

        def tocar(self, wav, esperar=True):
            dicho.append(wav.decode())
    h = oido.Habla(Boca())
    h.cortar()
    h.agregar("Hola. Esto ya no. ")
    h.esperar()                                   # y no se queda pegada
    assert dicho == []
