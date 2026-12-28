"""Encierro de los comandos que la IA corre SIN que una persona los apruebe (modo automatico del chat, comandos de
solo lectura, carpetas con acceso completo, autopiloto).

Por que: en modo automatico un comando (o una pagina web con instrucciones escondidas que el modelo leyo) podia
llamar a http://localhost:8080 y auto-aprobar un sudo o un git push (/api/aprobaciones/<id>/si), cambiar la
configuracion o escribir en ~/.bashrc o ~/.config/systemd para quedarse. Los filtros de texto no alcanzan para eso.

Que hace (Linux, sin root, solo la biblioteca estandar):
  1. bwrap (si esta): tapa los sockets de la sesion (D-Bus y systemd --user) para que no pueda pedirle a systemd que
     corra algo FUERA del encierro (systemd-run --user, systemctl --user start...).
  2. Landlock (kernel >= 6.7): no se puede conectar por TCP a los puertos del orquestador, de llama-server y de los
     servicios, ni ABRIR esos puertos (un servidor propio en el 3000 se haria pasar por Open WebUI); escribir
     solo en las carpetas permitidas (proyectos, /tmp, caches de pip/npm/cargo...); no puede mandar senales a
     procesos de fuera (kill al orquestador). Leer y ejecutar sigue igual. Lo heredan todos los hijos, setsid incluido.
Si el kernel no tiene Landlock, corre el comando igual y avisa por stderr (el orquestador lo anota).

Uso: python encierro.py '<json>' -- bash -lc 'comando'
  json: {"escribir": ["/ruta", ...], "puertosBloqueados": [8080, 8081], "taparSesion": true,
         "soloLectura": ["/ruta", ...]}   (soloLectura: carpetas DENTRO de "escribir" que igual no se tocan; con bwrap)
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import sys

# x86_64 / aarch64 comparten los numeros de las llamadas de Landlock
SYS_CREATE, SYS_ADD, SYS_RESTRICT = 444, 445, 446
PR_SET_NO_NEW_PRIVS = 38
REGLA_RUTA, REGLA_PUERTO = 1, 2

# permisos de archivos que se controlan (todo lo que escribe); leer y ejecutar NO se tocan
FS_ESCRIBIR = {1: 2 | 16 | 32 | 64 | 128 | 256 | 512 | 1024 | 2048 | 4096,   # ABI 1: escribir, borrar, crear
               2: 8192,                                                      # REFER (mover entre carpetas)
               3: 16384}                                                     # TRUNCATE
NET_ABRIR, NET_CONECTAR = 1, 2           # abrir un puerto (bind) y conectarse a uno
SCOPE_SENALES = 2


class _Reglas(ctypes.Structure):
    _fields_ = [("fs", ctypes.c_uint64), ("net", ctypes.c_uint64), ("scoped", ctypes.c_uint64)]


class _Ruta(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("acceso", ctypes.c_uint64), ("fd", ctypes.c_int32)]


class _Puerto(ctypes.Structure):
    _fields_ = [("acceso", ctypes.c_uint64), ("puerto", ctypes.c_uint64)]


_libc = ctypes.CDLL(None, use_errno=True)
_libc.syscall.restype = ctypes.c_long


def version_landlock() -> int:
    """0 si el kernel no tiene Landlock (o esta apagado)."""
    v = _libc.syscall(SYS_CREATE, None, ctypes.c_size_t(0), ctypes.c_uint32(1))
    return max(0, int(v))


def encerrar(escribir: list[str], puertos_bloqueados: list[int]) -> int:
    """Aplica Landlock a ESTE proceso (y a todo lo que abra). Devuelve la version usada (0 = no se pudo)."""
    abi = version_landlock()
    if abi < 1:
        return 0
    fs = sum(bits for v, bits in FS_ESCRIBIR.items() if abi >= v)
    net = (NET_CONECTAR | NET_ABRIR) if abi >= 4 and puertos_bloqueados else 0
    scoped = SCOPE_SENALES if abi >= 6 else 0
    attr = _Reglas(fs, net, scoped)
    tam = ctypes.sizeof(_Reglas) if abi >= 6 else (16 if abi >= 4 else 8)
    rs = _libc.syscall(SYS_CREATE, ctypes.byref(attr), ctypes.c_size_t(tam), ctypes.c_uint32(0))
    if rs < 0:
        return 0
    try:
        for ruta in escribir:
            try:
                fd = os.open(ruta, os.O_PATH | os.O_CLOEXEC)
            except OSError:
                continue                          # carpeta que no existe: no se agrega
            try:
                acceso = fs if os.path.isdir(ruta) else fs & (2 | 16384)    # un archivo suelto: solo escribirlo
                r = _Ruta(acceso, fd)
                _libc.syscall(SYS_ADD, ctypes.c_int(rs), ctypes.c_int(REGLA_RUTA), ctypes.byref(r), ctypes.c_uint32(0))
            finally:
                os.close(fd)
        if net:
            # Landlock solo sabe PERMITIR puertos: se permiten todos menos los bloqueados (medido: ~40 ms)
            bloqueados = {int(p) for p in puertos_bloqueados}
            p = _Puerto(net, 0)
            for puerto in range(0, 65536):
                if puerto not in bloqueados:
                    p.puerto = puerto
                    _libc.syscall(SYS_ADD, ctypes.c_int(rs), ctypes.c_int(REGLA_PUERTO), ctypes.byref(p), ctypes.c_uint32(0))
        if _libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
            return 0
        if _libc.syscall(SYS_RESTRICT, ctypes.c_int(rs), ctypes.c_uint32(0)) != 0:
            return 0
    finally:
        os.close(rs)
    return abi


def comando_bwrap(argv: list[str], solo_lectura: list[str] = (), sin_red: bool = False, ocultar: list[str] = ()) -> list[str]:
    """Envuelve argv con bwrap: tapa los sockets de la sesion y deja de solo lectura las carpetas de solo_lectura
    (Landlock solo sabe permitir: no puede cerrar una subcarpeta de una carpeta permitida). Sin bwrap devuelve argv."""
    bw = shutil.which("bwrap")
    run = f"/run/user/{os.getuid()}"
    tapar = [p for p in (f"{run}/bus", f"{run}/systemd/private", f"{run}/systemd/notify") if os.path.exists(p)]
    if not bw or (not tapar and not sin_red):
        return argv
    args = [bw, "--dev-bind", "/", "/", "--die-with-parent"] + (["--unshare-net"] if sin_red else [])
    for p in tapar:
        args += ["--ro-bind", "/dev/null", p]
    for p in solo_lectura:
        try:
            os.makedirs(p, exist_ok=True)         # si no existiera, se podria crear adentro del encierro
            args += ["--ro-bind", p, p]
        except OSError:
            pass
    for p in ocultar:
        if os.path.isdir(p):
            args += ["--tmpfs", os.path.realpath(p)]          # se ve una carpeta vacia
    return args + ["--"] + argv


def main() -> None:
    if len(sys.argv) < 4 or sys.argv[2] != "--":
        print("uso: encierro.py '<json>' -- comando ...", file=sys.stderr)
        sys.exit(2)
    cfg = json.loads(sys.argv[1] or "{}")
    argv = sys.argv[3:]
    sin_red = bool(cfg.get("sinRed"))         # programa descargado: nunca corre con internet por no poder aislarlo
    if (cfg.get("taparSesion", True) or sin_red) and not os.environ.get("KLEM_ENCIERRO_BWRAP"):
        # primero bwrap (necesita crear su espacio de nombres ANTES de no_new_privs) y adentro vuelve a este script
        envuelto = comando_bwrap([sys.executable, os.path.abspath(__file__), sys.argv[1], "--"] + argv,
                                 list(cfg.get("soloLectura") or []), sin_red, list(cfg.get("ocultar") or []))
        if envuelto[0] != sys.executable:
            os.environ["KLEM_ENCIERRO_BWRAP"] = "1"
            try:
                os.execv(envuelto[0], envuelto)
            except OSError:
                pass                              # bwrap no pudo: sigue solo con Landlock
        if sin_red:
            print("[encierro: no pude cortar internet (hace falta bwrap); no corri el programa descargado]", file=sys.stderr)
            sys.exit(126)
    abi = encerrar(list(cfg.get("escribir") or []), list(cfg.get("puertosBloqueados") or []))
    if not abi:
        print("[encierro: este kernel no tiene Landlock; el comando corre sin encierro]", file=sys.stderr)
    os.environ.pop("KLEM_ENCIERRO_BWRAP", None)
    os.execvp(argv[0], argv)


if __name__ == "__main__":
    main()
