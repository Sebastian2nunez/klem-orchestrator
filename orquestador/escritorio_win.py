"""El escritorio de Windows para Klem: programas del menu Inicio, ventanas, teclado, volumen, energia, juegos y avisos.
Lo usan las partes 12, 16 y 19 y avisos.py. Solo biblioteca estandar (ctypes): nada que instalar.

Se importa solo en Windows. Lo que falla devuelve un texto para el modelo o None: nunca tumba al orquestador."""
from __future__ import annotations

import ctypes
import os
import re
import subprocess
import uuid
from ctypes import wintypes as w
from pathlib import Path

import plataforma

_u32 = ctypes.WinDLL("user32", use_last_error=True)
_ole = ctypes.WinDLL("ole32")


# ---------------------------------------------------------------- programas y ventanas
def apps_instaladas() -> list[dict]:
    """Los accesos directos del menu Inicio: [{id (ruta del .lnk), nombre, generico, exec}]."""
    vistos, salida = set(), []
    for base in ("APPDATA", "ProgramData"):
        raiz = Path(os.environ.get(base) or "") / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        for f in sorted(raiz.rglob("*.lnk")) if os.environ.get(base) and raiz.is_dir() else []:
            clave = f.stem.lower()
            if clave in vistos or re.search(r"(?i)\b(uninstall|desinstalar|readme|help|ayuda|manual|website|sitio web)\b", f.stem):
                continue
            vistos.add(clave)
            salida.append({"id": str(f), "nombre": f.stem, "generico": "", "exec": []})
    return salida


def ventanas() -> list[tuple[int, str]]:
    """(pid, titulo) de cada ventana visible."""
    salida: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def cada(hwnd, _):
        largo = _u32.GetWindowTextLengthW(w.HWND(hwnd))
        if largo and _u32.IsWindowVisible(w.HWND(hwnd)):
            buf, pid = ctypes.create_unicode_buffer(largo + 1), w.DWORD(0)
            _u32.GetWindowTextW(w.HWND(hwnd), buf, largo + 1)
            _u32.GetWindowThreadProcessId(w.HWND(hwnd), ctypes.byref(pid))
            salida.append((pid.value, buf.value))
        return True
    _u32.EnumWindows(cada, 0)
    return salida


def principales(nombre: str) -> list[int]:
    """Los pid de un programa por el nombre de su .exe, sin sus hijos del mismo nombre (Discord o Steam abren varios)."""
    todos = plataforma.procesos()
    nombres = {pid: n.lower() for pid, _, n in todos}
    suyo = nombre.lower().removesuffix(".exe") + ".exe"
    return [pid for pid, padre, n in todos if n.lower() == suyo and nombres.get(padre) != suyo]


def cerrables(que: str, no_cerrar: re.Pattern, simple) -> list[tuple[int, str]]:
    """(pid, nombre) de los programas con ventana que calzan con 'que': por el .exe o por el final del titulo
    ("informe - Word"). simple: funcion que quita tildes y mayusculas."""
    q = re.sub(r"^(el|la|los|las|un|una|mi)\s+", "", simple(que).strip())
    nombres = {pid: Path(n).stem for pid, _, n in plataforma.procesos()}
    salida = {}
    for pid, titulo in ventanas():
        exe = nombres.get(pid, "")
        if not q or not exe or no_cerrar.match(exe):
            continue
        final = simple(re.split(r"\s[-–—]\s", titulo)[-1])
        if simple(exe).startswith(q.replace(" ", "")) or q == final or final.startswith(q + " ") or final.endswith(" " + q):
            salida[pid] = exe
    return sorted(salida.items())


def pantalla_completa() -> bool:
    """Hay un juego u otra cosa en pantalla completa (lo mismo que mira Windows para no mostrar avisos)."""
    estado = ctypes.c_int(0)
    try:
        ctypes.WinDLL("shell32").SHQueryUserNotificationState(ctypes.byref(estado))
    except OSError:
        return False
    return estado.value in (2, 3)                # ocupado (pantalla completa) | Direct3D exclusivo


def juego_de_steam() -> str:
    """AppId del juego de Steam abierto ('' si no hay): Steam lo anota en el registro."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            app = int(winreg.QueryValueEx(k, "RunningAppID")[0])
            return str(app) if app else ""
    except (OSError, ValueError, TypeError):
        return ""


# ---------------------------------------------------------------- energia
_PLANES = {"8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c": "performance", "381b4222-f694-41f0-9685-ff5bb260df2e": "balanced",
           "a1841308-3541-4fab-bc81-f71556f20b4a": "power-saver"}


def plan_energia(poner: str | None = None) -> str | None:
    """Sin argumento: el plan activo. Con argumento (performance, balanced, power-saver o el id de un plan propio): lo
    cambia. None si no se pudo: hay PC que solo traen el equilibrado."""
    def correr(*a):
        r = subprocess.run(["powercfg", *a], capture_output=True, text=True, errors="replace", timeout=10)
        return r.stdout if r.returncode == 0 else ""
    try:
        if poner:
            correr("/setactive", next((g for g, n in _PLANES.items() if n == poner), poner))
        m = re.search(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", correr("/getactivescheme").lower())
        actual = _PLANES.get(m.group(0), m.group(0)) if m else None
        return actual if not poner or actual == poner else None
    except (OSError, subprocess.SubprocessError):
        return None


def bloquear() -> bool:
    return bool(_u32.LockWorkStation())


def suspender() -> bool:
    return bool(ctypes.WinDLL("powrprof").SetSuspendState(False, False, False))


# ---------------------------------------------------------------- teclado
class _Tecla(ctypes.Structure):
    _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD), ("time", w.DWORD), ("extra", ctypes.c_size_t)]


class _Union(ctypes.Union):
    _fields_ = [("ki", _Tecla), ("relleno", ctypes.c_byte * 32)]        # el tamano del caso mas grande (raton)


class _Entrada(ctypes.Structure):
    _fields_ = [("type", w.DWORD), ("u", _Union)]


VK = {"ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "super": 0x5B, "win": 0x5B, "meta": 0x5B, "enter": 0x0D,
      "return": 0x0D, "kpenter": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "space": 0x20, "espacio": 0x20,
      "backspace": 0x08, "delete": 0x2E, "supr": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21,
      "pagedown": 0x22, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "minus": 0xBD, "plus": 0xBB, "comma": 0xBC,
      "dot": 0xBE, "period": 0xBE, "print": 0x2C, "play-pause": 0xB3, "stop": 0xB2, "next": 0xB0, "previous": 0xB1,
      **{f"f{i}": 0x6F + i for i in range(1, 25)}}
_EXTENDIDAS = {0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22, 0x25, 0x26, 0x27, 0x28, 0x5B, 0xB0, 0xB1, 0xB2, 0xB3}


def _mandar(teclas: list[_Tecla]) -> str:
    entradas = (_Entrada * len(teclas))(*[_Entrada(1, _Union(ki=t)) for t in teclas])
    if _u32.SendInput(len(teclas), entradas, ctypes.sizeof(_Entrada)) != len(teclas):
        return "Windows no dejo escribir ahi (la ventana es de un programa con permisos de administrador o la pantalla esta bloqueada)."
    return ""


def _pulsar(vk: int, soltar: bool = False) -> _Tecla:
    return _Tecla(vk, 0, (1 if vk in _EXTENDIDAS else 0) | (2 if soltar else 0), 0, 0)


def escribir(texto: str) -> str:
    """Escribe donde este el cursor, con tildes y todo (caracter por caracter, no depende del teclado). '' si salio bien."""
    for i in range(0, len(texto), 200):
        crudo = texto[i:i + 200].encode("utf-16-le")
        teclas = []
        for j in range(0, len(crudo), 2):
            u = int.from_bytes(crudo[j:j + 2], "little")
            teclas += [_Tecla(0, u, 4, 0, 0), _Tecla(0, u, 4 | 2, 0, 0)]
        if err := _mandar(teclas):
            return err
    return ""


def teclas(combos: str) -> str:
    """'ctrl+shift+t alt+tab F11'. '' si salio bien."""
    for combo in combos.split():
        codigos = []
        for nombre in re.split(r"\+(?=.)", combo.lower()):
            vk = VK.get(nombre) or (ord(nombre.upper()) if re.fullmatch(r"[a-z0-9]", nombre) else 0)
            if not vk:
                return f"No conozco la tecla '{nombre}'."
            codigos.append(vk)
        if err := _mandar([_pulsar(v) for v in codigos] + [_pulsar(v, True) for v in reversed(codigos)]):
            return err
    return ""


# ---------------------------------------------------------------- volumen (Core Audio)
class _Guid(ctypes.Structure):
    _fields_ = [("b", ctypes.c_byte * 16)]


def _guid(texto: str) -> _Guid:
    return _Guid.from_buffer_copy(uuid.UUID(texto).bytes_le)


def _metodo(obj, indice: int, *tipos):
    """El metodo numero `indice` de una interfaz COM."""
    tabla = ctypes.cast(ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    f = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *tipos)(tabla[indice])
    return lambda *a: f(obj, *a)


def volumen(nivel: int | None = None, cambio: int | None = None, silenciar: bool | None = None) -> tuple[int, bool]:
    """(porcentaje, silenciado) de la salida predeterminada, despues de cambiarlo si se pide."""
    _ole.CoInitializeEx(None, 0)
    P = ctypes.POINTER
    enum, disp, vol = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    abiertos = []
    try:
        r = _ole.CoCreateInstance(ctypes.byref(_guid("BCDE0395-E52F-467C-8E3D-C4579291692E")), None, 1,
                                  ctypes.byref(_guid("A95664D2-9614-4F35-A746-DE8DB63617E6")), ctypes.byref(enum))
        if r < 0 or not enum:
            raise OSError("Windows no da acceso al audio")
        abiertos.append(enum)
        if _metodo(enum, 4, ctypes.c_int, ctypes.c_int, P(ctypes.c_void_p))(0, 1, ctypes.byref(disp)) < 0 or not disp:
            raise OSError("no hay ninguna salida de audio")
        abiertos.append(disp)
        iid = _guid("5CDF2C82-841E-4546-9722-0CF74078229A")
        if _metodo(disp, 3, P(_Guid), w.DWORD, ctypes.c_void_p, P(ctypes.c_void_p))(ctypes.byref(iid), 23, None, ctypes.byref(vol)) < 0:
            raise OSError("no se pudo abrir el control de volumen")
        abiertos.append(vol)
        ahora, mudo = ctypes.c_float(0), w.BOOL(0)
        _metodo(vol, 9, P(ctypes.c_float))(ctypes.byref(ahora))
        if nivel is None and cambio is not None:
            nivel = round(ahora.value * 100) + cambio
        if nivel is not None:
            _metodo(vol, 7, ctypes.c_float, ctypes.c_void_p)(max(0.0, min(1.0, nivel / 100)), None)
        if silenciar is not None:
            _metodo(vol, 14, w.BOOL, ctypes.c_void_p)(bool(silenciar), None)
        _metodo(vol, 9, P(ctypes.c_float))(ctypes.byref(ahora))
        _metodo(vol, 15, P(w.BOOL))(ctypes.byref(mudo))
        return round(ahora.value * 100), bool(mudo.value)
    finally:
        for o in reversed(abiertos):
            _metodo(o, 2)()                      # Release
        _ole.CoUninitialize()


# ---------------------------------------------------------------- avisos
_GLOBO = r"""
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $x.GetElementsByTagName('text')
[void]$t.Item(0).AppendChild($x.CreateTextNode($env:KLEM_TITULO))
[void]$t.Item(1).AppendChild($x.CreateTextNode($env:KLEM_TEXTO))
$n = [Windows.UI.Notifications.ToastNotification]::new($x)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe').Show($n)
"""


def aviso(titulo: str, texto: str, sonido: bool, urgente: bool) -> None:
    """Notificacion de Windows, con sonido si se pide. No espera. El texto va por variables: no se mezcla con el guion."""
    if sonido:
        _u32.MessageBeep(0x30 if urgente else 0x40)
    # el PowerShell 5.1 que trae Windows: el 7 no sabe usar esta parte del sistema
    plataforma.popen_libre(["powershell", "-NoProfile", "-NonInteractive", "-Command", _GLOBO],
                           env=dict(os.environ, KLEM_TITULO=titulo[:120], KLEM_TEXTO=texto[:300]),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
