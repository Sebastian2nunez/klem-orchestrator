"""Todo lo que cambia entre Linux y Windows, en un solo lugar: rutas, procesos hijos, puertos, memoria, cache de disco,
terminal y escritorio. El resto del codigo pregunta aqui y queda igual en los dos sistemas.

Lo usan el orquestador (partes/01_base.py en adelante), herramientas_codigo, medios, avisos, motor/, terminal/ y
servicios/. Solo biblioteca estandar; en Windows se llama a la API del sistema con ctypes, sin programas externos.

Por que no alcanzaba con traducir comando por comando (Windows):
- Cada hijo va en un "job": si el orquestador se cierra de golpe, Windows cierra tambien llama-server, ComfyUI y la voz.
  Sin eso quedaban vivos ocupando la tarjeta (en Linux lo hacia systemd).
- Preguntar si un puerto cerrado esta abierto conectandose tarda el tiempo limite entero (Linux contesta al instante):
  aqui se lee la tabla de puertos del sistema.
- No hay mincore: cuanto de un modelo esta en la RAM se ESTIMA midiendo lo que tardan lecturas chicas al azar.
- No hay Landlock ni bwrap: los comandos no se pueden encerrar. Por eso siempre preguntan (herramientas_codigo.py)."""
from __future__ import annotations

import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

WINDOWS = os.name == "nt"
HOME = Path.home()


# ---------------------------------------------------------------- configuracion y rutas
def carpeta_config() -> Path:
    """Donde viven "entorno" (variables de Klem) y oido.json."""
    if WINDOWS:
        return Path(os.environ.get("APPDATA") or HOME / "AppData" / "Roaming") / "Klem"
    return HOME / ".config" / "klem"


def leer_entorno() -> dict:
    """Las lineas VARIABLE=valor del archivo "entorno"."""
    try:
        lineas = (carpeta_config() / "entorno").read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError):
        return {}
    salida = {}
    for linea in lineas:
        k, igual, v = linea.strip().partition("=")
        if igual and re.fullmatch(r"[A-Za-z_]\w*", k.strip()):
            salida[k.strip()] = v.strip().strip('"')
    return salida


if WINDOWS:                                    # en Linux las pone systemd (EnvironmentFile)
    for _k, _v in leer_entorno().items():
        os.environ.setdefault(_k, _v)
    os.environ.setdefault("PYTHONUTF8", "1")            # los hijos en Python escriben UTF-8, no la pagina de codigos vieja
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")


def _leer_discos() -> dict:
    texto = os.environ.get("KLEM_DISCOS", "" if WINDOWS else "D=/mnt/d")
    return {k.strip().upper(): v.strip() for k, _, v in (x.partition("=") for x in texto.split(";") if "=" in x)}


# Letras de disco de las configuraciones. Linux: "D=/mnt/d" (ahi esta montado). Windows: solo si cambiaron de lugar, ej.
# "D=C:\\Datos" cuando los modelos vivian en un disco que ya no esta.
DISCOS = _leer_discos()
# Programas y modelos: KLEM_IA (o el nombre viejo, KLEM_IA_LINUX) o la carpeta "ia" del usuario
IA_BASE = Path(os.environ.get("KLEM_IA") or os.environ.get("KLEM_IA_LINUX") or str(HOME / "ia"))


def ruta_os(p):
    """Deja una ruta de las configuraciones como la entiende este sistema.
    Linux: 'D:\\IA\\x' -> '/mnt/d/IA/x'. Windows: '/mnt/d/IA/x' -> 'D:\\IA\\x', y cambia la letra si KLEM_DISCOS lo dice.
    Asi el mismo modelos.json sirve en los dos. Lo que no calza queda igual."""
    if not isinstance(p, str):
        return p
    limpio = p.strip().strip('"')
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", limpio)
    if WINDOWS and not m:
        m = re.match(r"^/mnt/([A-Za-z])/(.*)$", limpio)
        if m and m.group(1).upper() not in DISCOS:
            return m.group(1).upper() + ":\\" + m.group(2).replace("/", "\\")
    if not m or m.group(1).upper() not in DISCOS:
        return p
    return str(Path(DISCOS[m.group(1).upper()]) / m.group(2).replace("\\", "/"))


SECCION = "windows" if WINDOWS else "linux"      # seccion propia de este sistema en orquestador.json y modelos.json
# Lo que se afina midiendo depende del sistema (Windows deja menos VRAM libre): en Windows va aparte, en "windows"
CLAVES_AFINADO = ("cpuMoe", "otCpu", "hilos", "ngl", "ubatch", "ctxMax", "ctxMaxQ4", "sinMmap", "checkpoints", "specNgram",
                  "moeCacheMib", "dflash", "dflashN", "binario", "strataArgs", "optimizado", "laboratorio")


def con_afinado(m: dict) -> dict:
    """El modelo con lo medido en ESTE sistema encima (None = quitar esa opcion)."""
    propio = m.get(SECCION)
    if WINDOWS and m.get("optimizado") and not (propio or {}).get("optimizado"):
        m = {**m, "optimizado": "Sin medir en Windows (usa Optimizar). En Linux: " + str(m["optimizado"])}
    if not isinstance(propio, dict):
        return m
    salida = {k: v for k, v in m.items() if k != SECCION}
    for k, v in propio.items():
        if v is None:
            salida.pop(k, None)
        else:
            salida[k] = v
    return salida


def separar_afinado(original: dict, cambiado: dict) -> None:
    """Guarda en `original` lo que cambio en `cambiado` (la vista de con_afinado). En Linux arriba, como siempre; en
    Windows en su seccion, para no pisar lo que se midio en Linux."""
    destino = original.setdefault(SECCION, {}) if WINDOWS else original
    previo = con_afinado(original)
    for k in CLAVES_AFINADO:
        if cambiado.get(k) == previo.get(k):
            continue
        if cambiado.get(k) is not None:
            destino[k] = cambiado[k]
        elif WINDOWS:
            destino[k] = None
        else:
            destino.pop(k, None)


PUERTO = int(os.environ.get("ORQ_PUERTO", "8080"))


def ip_local() -> str:
    """La IP de este PC en la red de la casa ("" si no hay red). No manda nada: solo pregunta por donde saldria."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
            sk.connect(("192.168.1.1", 80))
            return sk.getsockname()[0]
    except OSError:
        return ""


def respaldos() -> Path:
    if os.environ.get("KLEM_RESPALDOS"):
        return Path(os.environ["KLEM_RESPALDOS"])
    return IA_BASE / "respaldos-klem" if WINDOWS else Path("/mnt/d/IA/respaldos-klem")


def reemplazar(tmp: Path, destino: Path) -> None:
    """tmp -> destino de una vez. En Windows falla si otro tiene el destino abierto (la app lo esta leyendo): se insiste."""
    fin = time.time() + 3
    while True:
        try:
            os.replace(tmp, destino)
            return
        except PermissionError:
            if not WINDOWS or time.time() > fin:
                raise
            time.sleep(0.02)


# ---------------------------------------------------------------- programas
def python_de(venv) -> Path:
    """El python de un entorno virtual."""
    return Path(venv) / "Scripts" / "python.exe" if WINDOWS else Path(venv) / "bin" / "python"


def programa_de(venv, nombre: str) -> Path:
    return Path(venv) / "Scripts" / f"{nombre}.exe" if WINDOWS else Path(venv) / "bin" / nombre


def python_actual() -> str:
    """El python con el que abrir otros scripts (con pythonw no habria donde escribir)."""
    exe = Path(sys.executable)
    consola = exe.with_name("python.exe")
    return str(consola) if exe.name.lower() == "pythonw.exe" and consola.exists() else str(exe)


def binario_llama(*carpetas, nombre: str = "llama-server") -> str:
    """llama-server dentro de la primera carpeta que lo tenga. Linux: build/bin. Windows: compilado con Visual Studio
    queda en build/bin/Release; el zip oficial lo trae suelto. Si no esta en ninguna devuelve donde deberia quedar."""
    archivo = nombre + (".exe" if WINDOWS else "")
    lugares = ("build/bin/Release", "build/bin", "", "bin") if WINDOWS else ("build/bin",)
    for c in carpetas:
        for sub in lugares:
            if (Path(c) / sub / archivo).is_file():
                return str(Path(c) / sub / archivo)
    return str(Path(carpetas[0]) / lugares[0] / archivo)


def buscar_programa(nombre: str) -> str:
    """Como shutil.which; en Windows mira tambien donde quedan los programas que no se agregan al PATH."""
    exe = shutil.which(nombre)
    if exe or not WINDOWS:
        return exe or ""
    lugares = {"firefox": ("Mozilla Firefox/firefox.exe",), "ffmpeg": (),
               "brave": ("BraveSoftware/Brave-Browser/Application/brave.exe",),
               "chrome": ("Google/Chrome/Application/chrome.exe",), "msedge": ("Microsoft/Edge/Application/msedge.exe",)}
    for base in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        for rel in lugares.get(nombre, ()):
            f = Path(os.environ.get(base) or "") / rel
            if os.environ.get(base) and f.is_file():
                return str(f)
    f = IA_BASE / nombre / "bin" / f"{nombre}.exe"
    return str(f) if f.is_file() else ""


def _version_windows() -> str:
    return "Windows 11" if sys.getwindowsversion().build >= 22000 else "Windows 10"


def powershell() -> str:
    return shutil.which("pwsh") or shutil.which("powershell") or "powershell"


def _moderno() -> bool:
    return Path(powershell()).stem.lower() == "pwsh"


if WINDOWS:
    SISTEMA = f"{_version_windows()} (nativo, sin WSL)"
    TERMINAL = ("PowerShell 7" if _moderno() else "PowerShell 5.1 (encadena con ; porque no entiende &&)") + \
        "; el comando es python (no python3) y las rutas llevan \\"
else:
    SISTEMA = "Pop!_OS 24.04 (base Ubuntu, escritorio COSMIC)"
    TERMINAL = "terminal bash; el comando es python3 (no python)"

# lo que se le cuenta al modelo en Windows (en Linux: parte 03, bloque_sistema)
COMO_INSTALAR = (f"- Terminal: {TERMINAL}.\n- Instalar programas: winget install --id ID -e (busca antes el id con winget search). "
                 "Cada comando le pide permiso al usuario. Lo que necesita administrador: Start-Process programa -Verb RunAs, se le "
                 "abre una ventana para revisarlo.")

QUE_ES_LA_TERMINAL = (
    f"Ejecuta un comando en la terminal de {SISTEMA}: {TERMINAL}. Sirve para compilar, probar y git. Cada comando le pide permiso "
    "al usuario: junta en uno lo que va junto y para leer, buscar o listar archivos usa las otras herramientas. Nunca borra "
    "archivos. Nada interactivo ni que no termine.")

_ANTES = ("$ProgressPreference='SilentlyContinue'; $OutputEncoding=[Console]::OutputEncoding="
          "[Text.UTF8Encoding]::new($false)\n")
# PowerShell 5.1 da por fallido un programa que termino bien si escribio en stderr y el comando trae 2>&1 (pytest, git, npm)
_DESPUES = ("\n$__ok = $?; if ($LASTEXITCODE) { exit $LASTEXITCODE }; if (-not $__ok -and -not ($LASTEXITCODE -eq 0 -and "
            "$Error.Count -and $Error[0].FullyQualifiedErrorId -like 'NativeCommandError*')) { exit 1 }")


def linea_de_comando(comando: str) -> list[str]:
    """Los argumentos para correr un comando escrito por una persona o un modelo en la terminal del sistema."""
    if not WINDOWS:
        return ["bash", "-lc", comando]
    return [powershell(), "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
            _ANTES + comando + _DESPUES]


# ---------------------------------------------------------------- API de Windows
if WINDOWS:
    import ctypes
    import msvcrt
    from ctypes import wintypes as w

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _ntdll = ctypes.WinDLL("ntdll")
    _iphlp = ctypes.WinDLL("iphlpapi")

    def _api(dll, nombre, res, *args):
        f = getattr(dll, nombre)
        f.restype, f.argtypes = res, args
        return f

    _CrearJob = _api(_k32, "CreateJobObjectW", w.HANDLE, ctypes.c_void_p, w.LPCWSTR)
    _AjustarJob = _api(_k32, "SetInformationJobObject", w.BOOL, w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD)
    _MeterEnJob = _api(_k32, "AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE)
    _CerrarJob = _api(_k32, "TerminateJobObject", w.BOOL, w.HANDLE, w.UINT)
    _CloseHandle = _api(_k32, "CloseHandle", w.BOOL, w.HANDLE)
    _OpenProcess = _api(_k32, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
    _RutaProceso = _api(_k32, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD))
    _Reanudar = _api(_ntdll, "NtResumeProcess", ctypes.c_long, w.HANDLE)
    _Foto = _api(_k32, "CreateToolhelp32Snapshot", w.HANDLE, w.DWORD, w.DWORD)
    _TablaTcp = _api(_iphlp, "GetExtendedTcpTable", w.DWORD, ctypes.c_void_p, ctypes.POINTER(w.DWORD), w.BOOL,
                     ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)

    class _JobBasico(ctypes.Structure):
        _fields_ = [("t1", ctypes.c_int64), ("t2", ctypes.c_int64), ("LimitFlags", w.DWORD), ("ws1", ctypes.c_size_t),
                    ("ws2", ctypes.c_size_t), ("activos", w.DWORD), ("afinidad", ctypes.c_size_t), ("prio", w.DWORD),
                    ("clase", w.DWORD)]

    class _JobExtendido(ctypes.Structure):
        _fields_ = [("basico", _JobBasico), ("io", ctypes.c_uint64 * 6), ("m1", ctypes.c_size_t), ("m2", ctypes.c_size_t),
                    ("m3", ctypes.c_size_t), ("m4", ctypes.c_size_t)]

    class _Proceso32(ctypes.Structure):
        _fields_ = [("dwSize", w.DWORD), ("uso", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t), ("modulo", w.DWORD),
                    ("hilos", w.DWORD), ("padre", w.DWORD), ("prio", ctypes.c_long), ("flags", w.DWORD),
                    ("nombre", ctypes.c_wchar * 260)]

    _Primero = _api(_k32, "Process32FirstW", w.BOOL, w.HANDLE, ctypes.POINTER(_Proceso32))
    _Siguiente = _api(_k32, "Process32NextW", w.BOOL, w.HANDLE, ctypes.POINTER(_Proceso32))

    class _Memoria(ctypes.Structure):
        _fields_ = [("dwLength", w.DWORD), ("carga", w.DWORD), ("total", ctypes.c_uint64), ("libre", ctypes.c_uint64),
                    ("pag1", ctypes.c_uint64), ("pag2", ctypes.c_uint64), ("v1", ctypes.c_uint64), ("v2", ctypes.c_uint64),
                    ("v3", ctypes.c_uint64)]

    _LeerMemoria = _api(_k32, "GlobalMemoryStatusEx", w.BOOL, ctypes.POINTER(_Memoria))

    class _Job:
        """Grupo de procesos que se cierra entero: a pedido (cerrar) o solo, cuando se pierde este objeto o el orquestador."""

        def __init__(self, soltar: bool) -> None:
            self.h = _CrearJob(None, None)
            if not self.h:
                raise ctypes.WinError(ctypes.get_last_error())
            info = _JobExtendido()
            info.basico.LimitFlags = 0x2000 | (0x800 if soltar else 0)      # cerrar todo al soltar el job | dejar salir
            if not _AjustarJob(self.h, 9, ctypes.byref(info), ctypes.sizeof(info)):
                raise ctypes.WinError(ctypes.get_last_error())

        def meter(self, proceso: int) -> bool:
            return bool(_MeterEnJob(self.h, proceso))

        def cerrar(self) -> None:
            if self.h:
                _CerrarJob(self.h, 1)

        def __del__(self) -> None:
            h, self.h = getattr(self, "h", None), None
            if h:
                _CloseHandle(h)

    GRUPO_NUEVO, SIN_VENTANA, SUSPENDIDO, OTRA_CONSOLA, SALIR_DEL_JOB = 0x200, 0x08000000, 0x4, 0x10, 0x01000000


# ---------------------------------------------------------------- abrir y cerrar procesos
# Compatibilidad: opciones de Popen para un hijo en su propio grupo (lo normal es usar popen_hijo)
FLAGS_HIJO = {"creationflags": 0x200 | 0x08000000} if WINDOWS else {"start_new_session": True}


def popen_hijo(args, soltar: bool = False, **kw) -> subprocess.Popen:
    """Abre algo que tiene que morir con el orquestador (llama-server, ComfyUI, un comando...), en su propio grupo:
    matar_arbol cierra tambien a los nietos. soltar=True (Windows): lo que el hijo abra "aparte" puede sobrevivirlo."""
    if not WINDOWS:
        kw.setdefault("start_new_session", True)
        return subprocess.Popen(args, **kw)
    kw.pop("start_new_session", None)
    # nace detenido: se mete al job ANTES de que alcance a abrir hijos (el python de un venv abre otro al tiro)
    kw["creationflags"] = kw.get("creationflags", 0) | GRUPO_NUEVO | SIN_VENTANA | SUSPENDIDO
    job = _Job(soltar)
    pr = subprocess.Popen(args, **kw)
    if job.meter(int(pr._handle)):
        pr.klem_job = job
    if _Reanudar(int(pr._handle)) < 0:
        pr.kill()
        raise OSError(f"no pude arrancar {args[0]}")
    return pr


def _con_permiso_de_salir(args, flags: int, kw: dict) -> subprocess.Popen:
    kw.pop("start_new_session", None)
    try:
        return subprocess.Popen(args, creationflags=flags | SALIR_DEL_JOB, **kw)
    except OSError:                              # el job de quien nos abrio no deja salir
        return subprocess.Popen(args, creationflags=flags, **kw)


def popen_libre(args, **kw) -> subprocess.Popen:
    """Abre algo aparte (navegador, carpeta, el juego de un proyecto): sigue vivo aunque se cierre el orquestador."""
    kw.setdefault("stdin", subprocess.DEVNULL)
    if WINDOWS:
        return _con_permiso_de_salir(args, GRUPO_NUEVO | SIN_VENTANA, kw)
    kw.setdefault("start_new_session", True)
    return subprocess.Popen(args, **kw)


def popen_consola(args, **kw) -> subprocess.Popen:
    """Windows: abre un programa en una ventana de consola nueva, a la vista."""
    return _con_permiso_de_salir(args, GRUPO_NUEVO | OTRA_CONSOLA, kw)


def matar_arbol(proc, amable: float = 8, final: float = 15) -> None:
    """Cierra un proceso de popen_hijo y todo lo que abrio. En Linux primero con educacion (SIGTERM)."""
    if proc is None:
        return
    if WINDOWS:
        job = getattr(proc, "klem_job", None)
        try:
            if job:
                job.cerrar()                     # aunque el principal ya haya terminado: puede haber dejado nietos
            elif proc.poll() is None:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=15,
                               creationflags=SIN_VENTANA)
            proc.wait(timeout=final)
        except Exception:
            pass
        return
    if proc.poll() is not None:
        return
    try:
        try:
            grupo = os.getpgid(proc.pid)
        except OSError:
            grupo = None
        if grupo == proc.pid:                    # tiene su propio grupo: se cierra entero
            os.killpg(grupo, signal.SIGTERM)
            try:
                proc.wait(timeout=amable)
            except subprocess.TimeoutExpired:
                os.killpg(grupo, signal.SIGKILL)
        else:
            proc.kill()
        proc.wait(timeout=final)
    except Exception:
        pass


def matar_grupo(proc) -> None:
    """Al tiro y sin educacion: el comando y lo que haya dejado en segundo plano, aunque el principal ya terminara."""
    if WINDOWS:
        matar_arbol(proc)
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass


# ---------------------------------------------------------------- que esta corriendo
def carpetas_conocidas() -> list[str]:
    """Windows: donde estan de verdad Descargas, Documentos, Escritorio, Imagenes, Musica y Videos (OneDrive o el usuario
    las mueven, y su nombre en disco esta en ingles aunque el Explorador las muestre traducidas)."""
    import ctypes
    import uuid as _uuid
    ids = ("374DE290-123F-4565-9164-39C4925E467B", "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
           "B4BFCC3A-DB2C-424C-B029-7FE99A87C641", "33E28130-4E1E-4676-835A-98395C3BC3BB",
           "4BD8D571-6D19-48D3-BE97-422220080E43", "18989B1D-99B5-455B-841C-AB7C74E4DDFC")
    shell, ole = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
    shell.SHGetKnownFolderPath.argtypes = [ctypes.c_char_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    salida = []
    for i in ids:
        p = ctypes.c_void_p()
        if shell.SHGetKnownFolderPath(_uuid.UUID(i).bytes_le, 0, None, ctypes.byref(p)) == 0 and p.value:
            salida.append(ctypes.wstring_at(p.value))
        ole.CoTaskMemFree(p)
    return salida


def procesos() -> list[tuple[int, int, str]]:
    """Windows: (pid, pid del padre, nombre del .exe) de todo lo que corre."""
    foto = _Foto(2, 0)
    e, salida = _Proceso32(), []
    e.dwSize = ctypes.sizeof(e)
    try:
        sigue = _Primero(foto, ctypes.byref(e))
        while sigue:
            salida.append((e.pid, e.padre, e.nombre))
            sigue = _Siguiente(foto, ctypes.byref(e))
    finally:
        _CloseHandle(foto)
    return salida


def ruta_proceso(pid: int) -> str:
    """Windows: la ruta completa del programa de un proceso ('' si es de otro usuario o ya termino)."""
    h = _OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    try:
        buf, tam = ctypes.create_unicode_buffer(32768), w.DWORD(32768)
        return buf.value if _RutaProceso(h, 0, buf, ctypes.byref(tam)) else ""
    finally:
        _CloseHandle(h)


def _tabla_escuchas() -> list[tuple[int, int]]:
    """Windows: (puerto, pid) de todo lo que escucha por TCP (IPv4 e IPv6). Tarda menos de 1 ms."""
    salida = []
    for familia, tam_fila, pos_puerto, pos_pid in ((2, 24, 8, 20), (23, 56, 20, 52)):
        tam = w.DWORD(0)
        _TablaTcp(None, ctypes.byref(tam), False, familia, 3, 0)
        for _ in range(4):                       # entre pedir el tamano y leer pueden aparecer mas filas
            buf = ctypes.create_string_buffer(tam.value + 1024)
            tam = w.DWORD(len(buf))
            if _TablaTcp(buf, ctypes.byref(tam), False, familia, 3, 0) == 0:
                crudo = buf.raw
                for i in range(int.from_bytes(crudo[:4], "little")):
                    f = 4 + i * tam_fila
                    salida.append((int.from_bytes(crudo[f + pos_puerto:f + pos_puerto + 2], "big"),
                                   int.from_bytes(crudo[f + pos_pid:f + pos_pid + 4], "little")))
                break
    return salida


def puerto_abierto(puerto: int) -> bool:
    """Si algo atiende ese puerto en este PC."""
    if WINDOWS:
        try:
            return any(p == puerto for p, _ in _tabla_escuchas())
        except Exception:
            pass
    try:
        with socket.create_connection(("127.0.0.1", puerto), timeout=0.4):
            return True
    except OSError:
        return False


def quien_escucha(puerto: int) -> list[tuple[str, int]]:
    """(nombre, pid) de lo que escucha en un puerto."""
    try:
        if WINDOWS:
            nombres = {pid: n for pid, _, n in procesos()}
            return sorted({(nombres.get(pid, "?"), pid) for p, pid in _tabla_escuchas() if p == puerto})
        out = subprocess.run(["ss", "-ltnpH", f"sport = :{puerto}"], capture_output=True, text=True, timeout=10).stdout
        return [(n, int(p)) for n, p in re.findall(r'\("([^"]+)",pid=(\d+)', out)]
    except Exception:
        return []


def matar_por_puerto(puerto: int, nombres: tuple[str, ...]) -> bool:
    """Cierra el proceso que escucha en un puerto, solo si su nombre es uno de los esperados."""
    hecho = False
    for nombre, pid in quien_escucha(puerto):
        if any(nombre.lower().startswith(n.lower()) for n in nombres):
            try:
                os.kill(pid, 9)                  # en Windows es TerminateProcess
                hecho = True
            except OSError:
                pass
    return hecho


# ---------------------------------------------------------------- memoria y cache de disco
def memoria() -> tuple[int, int]:
    """(total, disponible) en bytes. Disponible cuenta la cache de archivos, que el sistema suelta si hace falta."""
    if WINDOWS:
        m = _Memoria()
        m.dwLength = ctypes.sizeof(m)
        if not _LeerMemoria(ctypes.byref(m)):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(m.total), int(m.libre)
    info = dict(l.split(":", 1) for l in Path("/proc/meminfo").read_text().splitlines() if ":" in l)
    return int(info["MemTotal"].split()[0]) * 1024, int(info["MemAvailable"].split()[0]) * 1024


LIMITE_CACHE_US = 40          # una lectura de 4 KB: ~2-15 us si esta en la RAM, 60 o mas desde un NVMe, miles en un disco duro


def estimar_en_ram(ruta, muestras: int = 96) -> tuple[int, int]:
    """(bytes en la cache, tamano) de un archivo, ESTIMADO: cuantas de unas lecturas chicas al azar llegan a velocidad de
    RAM. Windows no tiene como preguntarlo. Son ~400 KB leidos y pocos ms; corta a los 0,4 s si es un disco lento."""
    import random
    tam = os.path.getsize(ruta)
    if tam == 0:
        return 0, 0
    fd = os.open(ruta, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_RANDOM", 0))
    try:
        rapidas = hechas = 0
        fin = time.perf_counter() + 0.4
        for _ in range(muestras):
            os.lseek(fd, random.randrange(max(1, tam // 4096)) * 4096, os.SEEK_SET)
            t = time.perf_counter()
            os.read(fd, 4096)
            dt = time.perf_counter() - t
            hechas += 1
            rapidas += dt * 1e6 < LIMITE_CACHE_US
            if t > fin:
                break
    finally:
        os.close(fd)
    parte = rapidas / hechas
    return (tam if parte >= 0.96 else int(tam * parte)), tam      # 0,96: una interrupcion no cuenta como "falta"


def lectura_sin_apuro(archivo) -> None:
    """Windows: las lecturas de ESTE archivo ceden el disco a cualquier otra. No se baja la prioridad del hilo entero
    porque eso tambien marca lo leido como lo primero que se bota de la RAM, justo lo contrario de lo que se busca."""
    pista = ctypes.c_uint64(0)                   # IoPriorityHintVeryLow
    _api(_k32, "SetFileInformationByHandle", w.BOOL, w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD)(
        msvcrt.get_osfhandle(archivo.fileno()), 12, ctypes.byref(pista), 4)


def vram_compartida(pid: int) -> int | None:
    """Windows: MiB de RAM que el driver le presta a un proceso como si fuera VRAM. Cuando la tarjeta se llena no hay error,
    solo se pone lento. Incluye la memoria fijada de los expertos en RAM: sirve para comparar, no como numero solo."""
    if not WINDOWS:
        return None

    class Item(ctypes.Structure):
        _fields_ = [("nombre", w.LPWSTR), ("estado", w.DWORD), ("valor", ctypes.c_int64)]
    try:
        pdh = ctypes.WinDLL("pdh")
        q, cont = w.HANDLE(), w.HANDLE()
        if pdh.PdhOpenQueryW(None, 0, ctypes.byref(q)):
            return None
        try:
            ruta = f"\\GPU Process Memory(pid_{pid}_*)\\Shared Usage"          # nombre en ingles: vale en cualquier idioma
            if pdh.PdhAddEnglishCounterW(q, w.LPCWSTR(ruta), 0, ctypes.byref(cont)) or pdh.PdhCollectQueryData(q):
                return None
            tam, n = w.DWORD(0), w.DWORD(0)
            pdh.PdhGetFormattedCounterArrayW(cont, 0x400, ctypes.byref(tam), ctypes.byref(n), None)
            buf = ctypes.create_string_buffer(tam.value or 1)
            if pdh.PdhGetFormattedCounterArrayW(cont, 0x400, ctypes.byref(tam), ctypes.byref(n), buf):
                return None
            items = ctypes.cast(buf, ctypes.POINTER(Item))
            return sum(items[i].valor for i in range(n.value)) // 2**20
        finally:
            pdh.PdhCloseQuery(q)
    except Exception:
        return None


def ram_prestada(*nombres: str) -> int | None:
    """MiB que la tarjeta le pidio a la RAM entre todos los procesos cuyo nombre empieza asi (None = no se puede saber)."""
    if not WINDOWS:
        return None
    partes = [vram_compartida(pid) for pid, _, n in procesos() if n.lower().startswith(nombres)]
    return sum(x for x in partes if x) if any(x is not None for x in partes) else None


# ---------------------------------------------------------------- escritorio
def hay_sesion_grafica() -> bool:
    """Windows: hay alguien con el escritorio abierto (no es un servicio ni una conexion remota sin pantalla)."""
    if os.environ.get("KLEM_SIN_ESCRITORIO"):
        return False
    sesion = w.DWORD(0)
    return bool(_api(_k32, "ProcessIdToSessionId", w.BOOL, w.DWORD, ctypes.POINTER(w.DWORD))(
        os.getpid(), ctypes.byref(sesion))) and sesion.value != 0


def abrir(que: str) -> None:
    """Windows: abre una url, carpeta, archivo o acceso directo con su programa de siempre, fuera del grupo de Klem."""
    popen_libre([python_actual(), "-c", "import os, sys; os.startfile(sys.argv[1])", str(que)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def colores_consola() -> None:
    """Windows: deja que esta consola entienda los colores (las ventanas viejas los traen apagados)."""
    if not WINDOWS:
        return
    try:
        h = msvcrt.get_osfhandle(sys.stdout.fileno())
        modo = w.DWORD(0)
        if _api(_k32, "GetConsoleMode", w.BOOL, w.HANDLE, ctypes.POINTER(w.DWORD))(h, ctypes.byref(modo)):
            _api(_k32, "SetConsoleMode", w.BOOL, w.HANDLE, w.DWORD)(h, modo.value | 4)
    except (OSError, ValueError, AttributeError):
        pass


def cerrar_programa(pid: int, forzar: bool = False) -> bool:
    """Linux: SIGTERM. Windows: pide cerrar la ventana (como la X, puede preguntar si guardar); forzar=True lo termina."""
    try:
        if not WINDOWS:
            os.kill(pid, signal.SIGTERM)
            return True
        r = subprocess.run(["taskkill", "/PID", str(pid), *(["/T", "/F"] if forzar else [])], capture_output=True, timeout=15,
                           creationflags=SIN_VENTANA)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def instalador(parte: str, multimedia: bool = False) -> str:
    """El comando que instala una parte opcional, para decirselo al usuario."""
    if WINDOWS:
        return f"windows\\instalar-extras.cmd {parte}"
    return f"bash linux/instalar-{'multimedia' if multimedia else 'extras'}.sh {parte}"
