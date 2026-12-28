"""Herramientas de programacion compartidas.

Las usan dos lados:
- la herramienta "Programador" de Open WebUI (el modelo con el que chateas), que importa este archivo;
- el orquestador, cuando un modelo le delega una tarea a otro (el delegado trabaja en los archivos sin terminal).

Todo queda dentro de las carpetas de programador.json. Nunca borra archivos y respalda antes de cada cambio.
"""
from __future__ import annotations

import fnmatch
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:      # Open WebUI carga este archivo suelto
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import plataforma  # noqa: E402
from plataforma import WINDOWS, ruta_os  # noqa: E402

SISTEMA = f"{plataforma.SISTEMA}, {plataforma.TERMINAL}"
AQUI = Path(__file__).resolve().parent
KLEM = AQUI.parent
CONFIG = KLEM / "programador.json"
SKILLS = KLEM / "skills"
DOCS_GODOT = KLEM / "docs" / "godot"
INSTALAR_GIT = "winget install Git.Git" if WINDOWS else "sudo apt install git"
NOTAS = ("NOTAS-IA.md", "AGENTS.md", "README.md")

IGNORAR = {".git", "node_modules", "__pycache__", ".venv", "venv", ".godot", ".import", ".ia-respaldos",
           "build", "dist", ".gradle", ".idea", ".vs", "bin", "obj", "Library", "Temp"}
_GIT_PIERDE = (r"git\s+clean|git\s+reset|git\s+rm|git\s+restore|git\s+stash\s+(drop|clear)|"
               r"git\s+checkout\s+(--|\.)|git\s+push\s+.*--force|git\s+branch\s+-D")
BORRAR = re.compile(r"(?i)(^|[\s;|&(])(rm|rmdir|unlink|shred|wipefs|mkfs(\.\w+)?|" + _GIT_PIERDE + r")(?=[\s;|&)]|$)")
GIT_DEJAR_DE_SEGUIR = re.compile(r"\bgit\s+rm\b(?=[^;&|\n]*\s--cached\b)[^;&|\n]*")   # el archivo sigue en el disco
# Aunque el chat este en modo automatico, esto siempre pide permiso: cambia el sistema (no solo tus carpetas), sale del
# PC o baja y ejecuta codigo de internet. (Borrar sigue bloqueado aparte: BORRAR.) Instalar programas NO: para eso esta
# "sudo klem-instalar" (linux/klem-instalar), que solo instala paquetes de los repositorios y no pide contrasena.
CON_CLAVE = re.compile(r"(^|[\s;|&(`$])(sudo(?!\s+(-n\s+)?klem-instalar\s)|pkexec|su)(?=\s|$)")
PEDIR_SIEMPRE = re.compile(
    r"(?i)(^|[\s;|&(`$])(sudo(?!\s+(-n\s+)?klem-instalar\s)|su|pkexec|doas|shutdown|reboot|poweroff|halt|mkfs\S*|fdisk|parted|wipefs|mount|umount|"
    r"crontab|chown|passwd|useradd|usermod|kill|killall|pkill)(?=[\s;|&)]|$)"
    r"|\bdd\b[^\n]*\bof=|\bsystemctl\b(?![^;&|\n]*--user)|\b(apt|apt-get|dpkg|snap|flatpak|dnf|pacman)\s+(remove|purge|"
    r"autoremove|uninstall|-r|-P)\b|\bgit\s+push\b|\b(curl|wget)\b[^\n|]*\|\s*(sudo\s+)?(ba|z|fi)?sh\b"
    r"|\bchmod\s+(-R\s+)?[0-7]*7[0-7]*\s+/(\s|$)|>\s*/(etc|usr|boot|sys|proc)/|>\s*/dev/(?!null\b)|\bpip3?\s+install\b[^\n]*--break-system-packages")

if WINDOWS:
    # Los mismos filtros para PowerShell y cmd. "del" y "ri" solo al comienzo de un comando: "la carpeta del juego" no borra.
    BORRAR = re.compile(
        r"(?i)((^|[;|&({\n])\s*(rm|rmdir|rd|del|erase|ri|clc|unlink|shred)(?=[\s;|&)}/]|$)"
        r"|\b(remove-item|clear-content|clear-recyclebin|remove-itemproperty|format-volume|clear-disk|remove-partition)\b"
        r"|\bcmd(\.exe)?\s+/c\s+[\"']?\s*(del|erase|rd|rmdir|format)\b|\.delete\(|\[io\.(file|directory)\]::delete"
        r"|\brobocopy\b[^\n]*\s/(mir|purge)\b|(^|[\s;|&(])(" + _GIT_PIERDE + r")(?=[\s;|&)]|$))")
    CON_CLAVE = re.compile(r"(?i)(^|[\s;|&({])(runas|gsudo|sudo)(?=\s|$)|-verb\s+[\"']?runas\b")
    PEDIR_SIEMPRE = re.compile(
        r"(?i)(^|[;|&({\n])\s*(runas|gsudo|sudo|shutdown|stop-computer|restart-computer|diskpart|bcdedit|netsh|schtasks|sc\.exe|"
        r"reg(\.exe)?|icacls|takeown|attrib|taskkill|stop-process|spps|kill|msiexec|start-process|saps|start|invoke-expression|"
        r"iex|mshta|rundll32|regsvr32|wscript|cscript|certutil|bitsadmin|wmic|invoke-wmimethod|invoke-cimmethod|"
        r"(new|set|start|stop|restart)-service|(register|new|set)-scheduledtask\w*|set-executionpolicy|"
        r"(new|set)-itemproperty|enable-\w+|disable-\w+|(set|add)-mppreference|setx|powershell|pwsh|cmd|wsl)(?=[\s;|&)]|$)"
        r"|-verb\s+[\"']?runas\b|\bgit\s+push\b"
        r"|\b(winget|choco|scoop)\s+(install|uninstall|remove|upgrade|import)\b"
        # correr algo recien bajado
        r"|(downloads|descargas|\\temp\\|\$env:te?mp\b)[^\n;|]*\.(exe|msi|bat|cmd|ps1|vbs|js|py|jar|scr)\b"
        # que algo arranque solo despues
        r"|\\startup\b|currentversion\\run|\$profile\b")

SENALES = re.compile(r"(^|[\s;|&(`$])(kill|killall|pkill)(?=[\s;|&)]|$)")
_ABI_LANDLOCK: int | None = None
# Encierro (encierro.py) de los comandos que corren sin que una persona los apruebe. Lo activa el orquestador poniendo
# config_encierro (se pierde en cada reload: _hc() lo vuelve a poner); sin eso (Open WebUI) todo corre como antes.
ENCIERRO = Path(__file__).with_name("encierro.py")
ESCRIBIR_SIEMPRE = ["/tmp", "/var/tmp", "/dev", "/dev/shm", "~/.cache", "~/.local", "~/.npm", "~/.cargo", "~/.rustup",
                    "~/.gradle", "~/.m2", "~/.nuget", "~/.dotnet", "~/.config/godot",
                    # instalar herramientas en el usuario (sin sudo): nvm, bun, deno, go, pyenv, conda, AppImages, flatpak
                    "~/.nvm", "~/.bun", "~/.deno", "~/go", "~/.pyenv", "~/miniconda3", "~/.conda", "~/bin",
                    "~/Aplicaciones", "~/Applications", "~/.var/app",
                    # configuracion de programas y descargas: el usuario prefiere que pregunte poco (28-10)
                    "~/.config", "~/Descargas", "~/Downloads"]
# ...pero lo que haria que algo arranque solo FUERA del encierro (al iniciar sesion) o cambiaria a Klem queda de solo
# lectura (bwrap). ~/.bashrc y ~/.profile no estan en ESCRIBIR_SIEMPRE: tampoco se puede dejar nada en el PATH.
# 28-12: lo que queda en el PATH lo corre despues el usuario, o el servicio, sin encierro (ahi vive el comando klem), y
# systemd tambien carga servicios de ~/.local/share/systemd. Instalar un comando ahi ahora pide permiso.
SOLO_LECTURA = ["~/.config/systemd", "~/.config/autostart", "~/.config/environment.d", "~/.config/klem",
                "~/.local/bin", "~/bin", "~/.local/share/systemd"]
# Claves y sesiones abiertas: dentro del encierro se ven vacias (tiene internet: una pagina con instrucciones escondidas
# podria hacer que las mande afuera). Se cambia con "encierro": {"ocultar": [...]} en orquestador.json.
OCULTAR = ["~/.ssh", "~/.gnupg", "~/.aws", "~/.mozilla", "~/.config/BraveSoftware", "~/.config/google-chrome", "~/.config/chromium",
           "~/snap/firefox", "~/.local/share/keyrings"]
# 02-11: lo descargado corre sin internet (encierro) y se escanea con ClamAV. Detecta lo que un comando ejecuta leyendo su
# texto: un programa copiado a otra carpeta antes de correrlo, o llamado por otro script, no se detecta.
ZONAS_DESCARGA = ("~/Descargas", "~/Downloads")
ZONAS_TEMPORALES = ("/tmp", "/var/tmp")
INTERPRETES = {"bash", "sh", "zsh", "dash", "python", "python3", "node", "perl", "ruby", "php", "wine", "wine64", "source", "."}
ANTEPONER = {"nohup", "env", "setsid", "nice", "exec", "time", "stdbuf", "timeout"}
DESCARGADOR = re.compile(r"(^|[\s;|&(])(curl|wget|aria2c|gdown|yt-dlp|git\s+clone|pip3?\s+download)(?=[\s;|&)]|$)")
CUARENTENA = "~/.local/share/klem-cuarentena"
AVISO_SIN_RED = ("\n[corrio SIN INTERNET porque es un programa descargado. Si lo necesita de verdad, repitelo con "
                 "pedir_permiso=true: el usuario decide y corre sin encierro.]")
_ESCANEADOS: dict = {}


def _dentro(ruta: Path, base) -> bool:
    try:
        ruta.relative_to(Path(os.path.expanduser(str(base))).resolve())
        return True
    except ValueError:
        return False


def partes_de_comando(comando: str) -> list[str]:
    """Separa por ; | & y saltos de linea, sin mirar dentro de las comillas. 02-11: grep '(a|b)/x' mix.html se partia en el |
    y "b)/x" parecia un programa de Descargas: bloqueaba descargas normales. Comillas sin cerrar: separa todo, por las dudas."""
    partes, actual, comilla, i, texto = [], [], "", 0, comando or ""
    while i < len(texto):
        c = texto[i]
        if comilla:
            if c == "\\" and comilla == '"' and i + 1 < len(texto):
                actual.append(texto[i:i + 2])
                i += 2
                continue
            comilla = "" if c == comilla else comilla
            actual.append(c)
        elif c == "\\" and i + 1 < len(texto):
            actual.append(texto[i:i + 2])
            i += 2
            continue
        elif c in "'\"":
            comilla = c
            actual.append(c)
        elif c in ";|&\n":
            partes.append("".join(actual))
            actual = []
        else:
            actual.append(c)
        i += 1
    if comilla:
        return re.split(r"&&|\|\||[;|&\n]", texto)
    return [*partes, "".join(actual)]


def programas_descargados(comando: str, cwd, proyectos=()) -> list[Path]:
    """Lo que el comando ejecuta desde Descargas o /tmp (no lo que solo copia, lista o descomprime). En Windows no se puede
    cortar la red a un programa: correr algo bajado siempre pregunta (PEDIR_SIEMPRE)."""
    if WINDOWS:
        return []
    import shlex
    hallados: list[Path] = []
    actual = Path(cwd)
    for parte in partes_de_comando(comando):
        try:
            t = shlex.split(parte)
        except ValueError:
            t = parte.split()
        while t and (re.fullmatch(r"\w+=.*", t[0]) or t[0] in ANTEPONER or re.fullmatch(r"-\S*|\d+[smhd]?", t[0])):
            t.pop(0)
        if not t:
            continue
        def resolver(x: str) -> Path:
            return (actual / os.path.expanduser(os.path.expandvars(x))).resolve()
        if t[0] == "cd":
            actual = resolver(t[1] if len(t) > 1 else "~")
            continue
        destino = None
        if Path(t[0]).name in INTERPRETES:
            for k, x in enumerate(t[1:], 1):
                if x == "-c" and Path(t[0]).name in ("bash", "sh", "zsh", "dash") and k + 1 < len(t):
                    hallados += [h for h in programas_descargados(t[k + 1], actual, proyectos) if h not in hallados]
                if x in ("-c", "-m", "-e"):
                    break
                if not x.startswith("-"):
                    destino = x
                    break
        elif "/" in t[0]:
            destino = t[0]
        if not destino:
            continue
        r = resolver(destino)
        temporal = any(_dentro(r, z) for z in ZONAS_TEMPORALES) and not any(_dentro(r, p) for p in proyectos)
        if (any(_dentro(r, z) for z in ZONAS_DESCARGA) or temporal) and r not in hallados:
            hallados.append(r)
    return hallados


def exige_permiso() -> bool:
    """True si aqui no se puede encerrar un comando y por eso ninguno corre sin que una persona lo apruebe. Es lo normal en
    Windows (no hay Landlock ni bwrap). El usuario lo puede cambiar a mano, sabiendo que un comando podra tocar todo lo que
    el puede tocar: "encierro": {"sinEncierro": true} en orquestador.json."""
    if not WINDOWS:
        return False
    enc = config_encierro() if callable(config_encierro) else None
    return not (enc or {}).get("sinEncierro")


def escanear(archivos: list[Path]) -> tuple[str, list[Path]]:
    """Pasa ClamAV y deja en cuarentena lo detectado. Devuelve (nota para el modelo, archivos detectados). No detectar nada
    NO significa que sea seguro, y un error nunca se informa como limpio. En Windows no hace falta: el antivirus del
    sistema revisa cada archivo al escribirlo y al abrirlo."""
    if WINDOWS:
        return "", []
    archivos = [a for a in archivos if a.is_file()]
    nuevos = [a for a in archivos if _ESCANEADOS.get(str(a)) != (a.stat().st_mtime, a.stat().st_size)]
    if not nuevos:
        return "", []
    exe = shutil.which("clamscan")
    if not exe:
        return "\n[antivirus: no se escaneo porque ClamAV no esta instalado]", []
    try:
        r = subprocess.run([exe, "--no-summary", "--infected", "--max-filesize=2000M", "--max-scansize=2000M",
                            "--alert-exceeds-max=yes", "--", *map(str, nuevos)], capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"\n[antivirus: no se pudo escanear ({type(e).__name__}); no se sabe si es seguro]", []
    if r.returncode not in (0, 1):
        return f"\n[antivirus: no se pudo escanear ({(r.stderr or '').strip()[:160]}); no se sabe si es seguro]", []
    detalle = dict(re.findall(r"(?m)^(.*): (.*) FOUND$", r.stdout))
    grandes = [k for k, v in detalle.items() if "Exceeds" in v]
    malos = [a for a in nuevos if str(a) in detalle and str(a) not in grandes]
    for a in nuevos:
        if a not in malos and str(a) not in grandes:
            _ESCANEADOS[str(a)] = (a.stat().st_mtime, a.stat().st_size)
    nota = ""
    if malos:
        destino = Path(os.path.expanduser(CUARENTENA))
        destino.mkdir(parents=True, exist_ok=True, mode=0o700)
        lin = []
        for a in malos:
            nuevo = destino / f"{time.strftime('%Y%m%d-%H%M%S')}_{a.name}"
            try:
                shutil.move(str(a), nuevo)
                nuevo.chmod(0o400)
                lin.append(f"{a} -> {nuevo} ({detalle[str(a)]})")
            except OSError as e:
                lin.append(f"{a} ({detalle[str(a)]}); NO se pudo mover: {e}")
        nota += ("\n[ALERTA DE ANTIVIRUS: ClamAV detecto malware. Dile esto al usuario y NO lo ejecutes ni lo vuelvas a bajar. "
                 "Cuarentena: " + "; ".join(lin) + "]")
    if grandes:
        nota += "\n[antivirus: muy grande para escanear entero, no se sabe si es seguro: " + ", ".join(grandes) + "]"
    limpios = len(nuevos) - len(malos) - len(grandes)
    if limpios:
        nota += f"\n[antivirus: ClamAV no detecto nada en {limpios} archivo(s); eso no garantiza que sean seguros]"
    return nota, malos


def recien_bajados(cwd: Path, desde: float, tope: int = 200) -> list[Path]:
    salida: list[Path] = []
    for raiz in [cwd, *[Path(os.path.expanduser(z)) for z in ZONAS_DESCARGA]]:
        for carpeta, subs, nombres in os.walk(raiz):
            subs[:] = [s for s in subs if s not in (".git", "node_modules", ".venv", "__pycache__")]
            for n in nombres:
                f = Path(carpeta, n)
                try:
                    if f.stat().st_mtime >= desde - 1 and f not in salida:
                        salida.append(f)
                except OSError:
                    pass
                if len(salida) >= tope:
                    return salida
    return salida


config_encierro = globals().get("config_encierro")      # un reload no lo deja en None ni un instante
# (comando, carpeta) -> bool. Lo pone el orquestador: pregunta en la app y espera, para lo que corre sin chat (autopiloto)
pedir_aprobacion = globals().get("pedir_aprobacion")
SIN_APROBAR = ("No corri el comando: en Windows no se puede encerrar y nadie lo aprobo. Sigue sin el (revisa leyendo el "
               "codigo) y di que falto comprobarlo.")
# sudo + no_new_privs no anda: el instalador acotado corre fuera del encierro, pero SOLO solo y sin nada encadenado
# (klem-instalar valida cada nombre de paquete como root)
SOLO_INSTALAR = re.compile(r"\s*sudo\s+(-n\s+)?klem-instalar(\s+[A-Za-z0-9][A-Za-z0-9_.:+-]*)+\s*")
AVISO_SUDO = ("\n[sudo no anda dentro del encierro. Para instalar paquetes del sistema corre "
              "`sudo -n klem-instalar apt|snap|flatpak PAQUETES` SOLO, sin && ni ; ni nada mas (asi corre fuera del "
              "encierro), y despues lo demas en otro comando.]")
AVISO_ENCERRADO = ("\n[corrio ENCERRADO (sin aprobacion de una persona): escribe en el proyecto, /tmp, caches, ~/.config "
                   "y Descargas (no en ~/.bashrc, ~/.config/systemd ni autostart), "
                   "no llega a la API del orquestador (puertos {puertos}) ni a systemd --user. Si de verdad necesita mas, "
                   "repitelo con pedir_permiso=true y el usuario decide.]")

DEFECTO = {
    "carpetas": [str(Path.home() / "Proyectos")],
    # comandos que solo revisan: corren sin pedir confirmacion (si no encadenan nada mas)
    "comandosSinConfirmar": [
        r"git (status|diff|log|show|branch)\b",
        r"python3? -m (py_compile|pyflakes|pytest)\b",
        r"node --check\b", r"npx tsc --noEmit\b", r"npm (test|run (build|lint|test))\b",
        r"dotnet (build|test)\b",
        r"godot\S* --headless .*(--quit|--check-only)",
    ] if not WINDOWS else [],            # sin encierro, compilar o probar tambien pregunta; aqui puedes agregar los tuyos
    "maxCaracteres": 14000,
    "segundosComando": 180,
}


def config() -> dict:
    cfg = dict(DEFECTO)
    try:
        cfg.update(json.loads(CONFIG.read_text(encoding="utf-8-sig")))
    except FileNotFoundError:
        try:
            CONFIG.write_text(json.dumps(DEFECTO, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
    except Exception:
        pass
    return cfg


def _leer_texto(p: Path) -> str:
    datos = p.read_bytes()
    if b"\x00" in datos[:4096]:
        raise ValueError(f"{p.name} es un archivo binario")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return datos.decode(enc)
        except UnicodeDecodeError:
            continue
    return datos.decode("utf-8", errors="replace")


def revisar_godot(p: Path, texto: str) -> list[str]:
    """Errores tipicos al escribir a mano .tscn/.tres/project.godot (los que Godot reporta con mensajes confusos)."""
    nombre = p.name.lower()
    errores: list[str] = []
    lineas = (texto or "").splitlines()
    if nombre == "project.godot":
        utiles = [l.strip() for l in lineas if l.strip() and not l.strip().startswith(";")]
        if not utiles or utiles[0] != "config_version=5":
            errores.append("project.godot debe empezar (tras los comentarios ;) con la linea exacta config_version=5.")
        antes = []
        for l in utiles[1:]:
            if l.startswith("["):
                break
            antes.append(l)
        if antes:
            errores.append(f"Hay claves fuera de una seccion [..] al inicio: {antes[:3]}. Muevelas a su seccion "
                           "(ej config/name va en [application]).")
        return errores
    if not nombre.endswith((".tscn", ".tres")):
        return errores
    cab = next((l.strip() for l in lineas if l.strip()), "")
    if not re.match(r"^\[(gd_scene|gd_resource)\b", cab):
        errores.append("La primera linea debe ser [gd_scene format=3] (o [gd_resource ...] en .tres).")
    for m in re.finditer(r'\buid="([^"]*)"', texto or ""):
        if not m.group(1).startswith("uid://"):
            errores.append(f'uid="{m.group(1)}" no es valido. Borra el uid= (Godot lo pone solo); nunca lo inventes.')
            break
    visto_nodo = False
    for i, l in enumerate(lineas, 1):
        t = l.strip()
        if t.startswith("[node "):
            visto_nodo = True
        elif visto_nodo and (t.startswith("[sub_resource") or t.startswith("[ext_resource")):
            errores.append(f"Linea {i}: {t.split()[0]}] va DESPUES de un [node]. Orden obligatorio: cabecera, "
                           "todos los ext_resource, todos los sub_resource, y recien entonces los [node] y [connection]. "
                           "(Este error produce 'Condition !int_resources.has(id)').")
            break
    ids_ext = set(re.findall(r'^\[ext_resource[^\]]*\bid="([^"]+)"', texto or "", re.M))
    ids_sub = set(re.findall(r'^\[sub_resource[^\]]*\bid="([^"]+)"', texto or "", re.M))
    for ref in sorted(set(re.findall(r'ExtResource\("([^"]+)"\)', texto or "")) - ids_ext):
        errores.append(f'ExtResource("{ref}") no esta definido en un [ext_resource ... id="{ref}"].')
    for ref in sorted(set(re.findall(r'SubResource\("([^"]+)"\)', texto or "")) - ids_sub):
        errores.append(f'SubResource("{ref}") no esta definido en un [sub_resource ... id="{ref}"].')
    raiz = next((d for d in [p.parent, *p.parents] if (d / "project.godot").exists()), None)
    if raiz:
        for ruta_res in re.findall(r'^\[ext_resource[^\]]*\bpath="res://([^"]+)"', texto or "", re.M):
            if not (raiz / ruta_res).exists():
                errores.append(f"El recurso res://{ruta_res} no existe (todavia). Crealo o corrige la ruta.")
    return errores[:8]


GD3 = [
    (r"\bKinematicBody(2D)?\b", "KinematicBody no existe en Godot 4: usa CharacterBody2D/CharacterBody3D"),
    (r"\byield\s*\(", "yield() es de Godot 3: usa await"),
    (r"(?<!@)\bonready\s+var\b", "onready var es de Godot 3: usa @onready var"),
    (r"(?<![@\w])export(\s*\(.*?\))?\s+var\b", "export var es de Godot 3: usa @export var"),
    (r"\bsetget\b", "setget es de Godot 3: usa var x: set = ..., get = ..."),
    (r"\.instance\(\)", ".instance() es de Godot 3: usa .instantiate()"),
    (r"\bmove_and_slide\(\s*[^\s)]", "En Godot 4 move_and_slide() va sin argumentos (asigna velocity antes)"),
    (r"\bSpatial\b", "Spatial es de Godot 3: usa Node3D"),
    (r"\bPool\w*Array\b", "Pool*Array es de Godot 3: usa Packed*Array"),
    (r"\.connect\(\s*\"\w+\"\s*,", "connect(\"senal\", objeto, ...) es de Godot 3: usa senal.connect(funcion)"),
    (r"\brand_range\(", "rand_range() es de Godot 3: usa randf_range()"),
]


def revisar_gd(p: Path, texto: str) -> list[str]:
    """Errores tipicos de GDScript: sangria mezclada, APIs de Godot 3 y recursos res:// que no existen."""
    errores: list[str] = []
    tabs = esp = 0
    primera_esp = 0
    for i, l in enumerate((texto or "").splitlines(), 1):
        if not l.strip() or l.lstrip().startswith("#"):
            continue
        ind = l[:len(l) - len(l.lstrip(" \t"))]
        if " " in ind and "\t" in ind:
            errores.append(f"Linea {i}: mezcla tabs y espacios en la sangria (Godot falla). Usa solo tabs.")
        elif ind.startswith("\t"):
            tabs += 1
        elif ind.startswith(" "):
            esp += 1
            primera_esp = primera_esp or i
        codigo = l.split("#", 1)[0]
        for rx, msg in GD3:
            if re.search(rx, codigo):
                errores.append(f"Linea {i}: {msg}.")
                break
    if tabs and esp:
        errores.insert(0, f"El archivo mezcla sangria con tabs ({tabs} lineas) y con espacios ({esp}, la primera en la "
                          f"linea {primera_esp}). Godot da 'Mixed use of tabs and spaces'. Usa solo tabs.")
    raiz = next((d for d in [p.parent, *p.parents] if (d / "project.godot").exists()), None)
    if raiz:
        for ruta_res in sorted(set(re.findall(r'(?:pre)?load\(\s*"res://([^"]+)"', texto or ""))):
            if not (raiz / ruta_res).exists():
                errores.append(f"res://{ruta_res} no existe (todavia). Crealo o corrige la ruta.")
    return errores[:8]


def revisar_sintaxis(p: Path, texto: str) -> str:
    """Revision rapida al guardar (.py, .json, .gd, .js). Devuelve '' si no ve problemas."""
    ext = p.suffix.lower()
    try:
        if ext == ".py":
            compile(texto or "", str(p), "exec")
        elif ext == ".json":
            json.loads(texto or "")
        elif ext == ".gd":
            e = revisar_gd(p, texto)
            if e:
                return "\nAVISO GDScript (corrigelo ahora):\n- " + "\n- ".join(e)
        elif ext in (".js", ".mjs", ".cjs") and shutil.which("node"):
            r = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True, timeout=20)
            if r.returncode:
                return "\nAVISO: error de sintaxis JavaScript (corrigelo ahora):\n" + (r.stderr or r.stdout).strip()[-700:]
    except SyntaxError as e:
        cita = (e.text or "").strip()
        return (f"\nAVISO: error de sintaxis en la linea {e.lineno}: {e.msg}" + (f" -> {cita}" if cita else "")
                + ". Corrigelo antes de seguir.")
    except json.JSONDecodeError as e:
        return f"\nAVISO: JSON invalido en la linea {e.lineno}: {e.msg}. Corrigelo antes de seguir."
    except Exception:
        return ""
    return ""


PISTAS_GODOT = [
    (r'!int_resources\.has\(id\)',
     'Una escena usa SubResource("id") que no existe o que esta definido DESPUES del [node] que lo usa. Todos los '
     '[sub_resource] van antes del primer [node] y el id debe coincidir letra por letra.'),
    (r'!ext_resources\.has\(id\)|ExtResource.*not found',
     'Una escena usa ExtResource("id") que no esta en sus [ext_resource]. Revisa que el id coincida.'),
    (r'Could not preload resource file "(res://[^"]+)"',
     'El preload falla porque {0} tiene su propio error (o no existe). Arregla {0} PRIMERO. Los "Cannot infer the type", '
     '"is a constant but does not contain a type" y "Failed to load script" que vienen despues son CONSECUENCIA y '
     'desaparecen solos.'),
    (r'Unknown tag',
     'El archivo no sigue el formato .tscn: debe empezar con [gd_scene format=3] y tener el orden cabecera, '
     'ext_resource, sub_resource, node, connection (nada de eso despues de los [node]).'),
    (r'Node not found: "([^"]+)"',
     'Un $Ruta / get_node("{0}") no coincide con los name= y parent= de la escena. Lee el .tscn y copia la ruta exacta.'),
    (r'Identifier "(\w+)" not declared',
     '"{0}" no existe en ese script: error de tipeo, variable sin declarar, o un autoload/clase que no esta registrado.'),
    (r'Invalid (?:call|access)[^\n]*?(?:on|in) (?:a )?(?:base )?(?:object of type )?.?(null|\w+)',
     'Error al correr (no de sintaxis): se uso algo sobre {0}. Si es null, el nodo/recurso no existia en ese momento '
     '(usa @onready, revisa la ruta del nodo o el orden de _ready).'),
]


def pistas_godot(salida: str, cwd: Path, comando: str = "") -> str:
    """Lee la salida de Godot y agrega pistas: el PRIMER error (los demas suelen ser cascada), que significa, y si
    la escena nombrada esta bien AHORA (para no perseguir errores viejos). Tambien avisa si se leyo un .log viejo."""
    notas: list[str] = []
    for m in re.finditer(r'(?i)(?:cat|head|tail|less)\s+(?:-\S+\s+)*"?([^\s"|;]+\.log)', comando or ""):
        f = (cwd / m.group(1)).resolve()
        if f.is_file():
            minutos = (time.time() - f.stat().st_mtime) / 60
            if minutos > 5:
                notas.append(f"OJO: {f.name} es de hace {minutos / 60:.1f} h. Esa salida es VIEJA: corre Godot de nuevo y "
                             "lee la salida directo (sin guardarla en .log).")
    raiz = next((d for d in [cwd, *cwd.parents] if (d / "project.godot").exists()), None)
    # 28-10: "ERROR:" solo no basta (uvicorn escribe "ERROR: Exception in ASGI application" y la app de inversiones
    # recibia "vuelve a correr Godot"): tiene que ser un proyecto Godot o una salida de Godot
    if not (raiz or re.search(r"SCRIPT ERROR|Parse Error|Godot Engine", salida or "")):
        return ("\n\n[Pistas]\n- " + "\n- ".join(notas)) if notas else ""
    lineas = (salida or "").splitlines()
    errores = [i for i, l in enumerate(lineas) if re.search(r"SCRIPT ERROR|Parse Error|^\s*ERROR:", l)]
    if errores:
        i = errores[0]
        primero = " | ".join(x.strip() for x in lineas[i:i + 2])
        notas.append(f"Hay {len(errores)} lineas de error. Arregla SOLO el primero y vuelve a correr Godot: {primero[:300]}")
    vistas = set()
    for patron, pista in PISTAS_GODOT:
        m = re.search(patron, salida or "")
        if m and patron not in vistas:
            vistas.add(patron)
            notas.append(pista.format(*(m.groups() or ("",))))
    if raiz:
        for res in sorted(set(re.findall(r"res://([\w./-]+\.(?:tscn|tres))", salida or "")))[:6]:
            f = raiz / res
            if not f.is_file():
                notas.append(f"res://{res} NO existe.")
                continue
            prob = revisar_godot(f, _leer_texto(f))
            if prob:
                notas.append(f"res://{res} tiene ahora: " + " / ".join(prob[:3]))
            else:
                notas.append(f"res://{res} esta bien formado AHORA. Si el error lo nombra, la salida es vieja o el "
                             "problema esta en lo que esa escena carga (scripts, otras escenas).")
        pruebas = [x.relative_to(raiz).as_posix() for x in raiz.rglob("*.tscn")
                   if x.name.startswith(("_", "test", "prueba")) and ".godot" not in x.parts][:4]
        if pruebas:
            notas.append("Escenas de prueba en el proyecto (Godot tambien las revisa y sus errores ensucian la salida): "
                         + ", ".join(pruebas) + ". Arreglalas o pidele al usuario borrarlas.")
    return ("\n\n[Pistas para leer esta salida]\n- " + "\n- ".join(notas)) if notas else ""


def nota_godot(p: Path, texto: str) -> str:
    """Avisos que se agregan al resultado de escribir/editar: escenas de Godot y sintaxis."""
    e = revisar_godot(p, texto)
    nota = ("\nATENCION, el archivo quedo guardado pero Godot NO lo va a cargar; corrigelo ahora:\n- " + "\n- ".join(e)) if e else ""
    return nota + revisar_sintaxis(p, texto)


def _zona_parecida(texto: str, buscar: str) -> str:
    """Muestra (con numeros de linea) la zona del archivo que mas se parece a 'buscar', para corregir la edicion."""
    import difflib
    lineas = texto.splitlines()
    pedidas = [l.strip() for l in buscar.replace("\r\n", "\n").split("\n") if l.strip()]
    if not pedidas or not lineas:
        return ""
    limpias = [l.strip() for l in lineas]
    mejor, mejor_i = 0.0, -1
    for i, l in enumerate(limpias):
        if not l:
            continue
        r = difflib.SequenceMatcher(None, pedidas[0], l).quick_ratio()
        if r < 0.5:
            continue
        r = difflib.SequenceMatcher(None, pedidas[0], l).ratio()
        if r > mejor:
            mejor, mejor_i = r, i
    if mejor_i < 0 or mejor < 0.6:
        return ""
    ini, fin = max(0, mejor_i - 2), min(len(lineas), mejor_i + len(pedidas) + 3)
    zona = "\n".join(f"{i + 1:>5}| {lineas[i]}" for i in range(ini, fin))
    return f"\nLo mas parecido esta aqui (copia el texto SIN el numero ni el '| '):\n{zona}"


# Se agrega al sistema de los delegados, del autopiloto y de los chats con archivos o terminal (va en cada mensaje: corto)
REGLAS_HERRAMIENTAS = """[Metodo de trabajo con archivos]
1. Entender: contexto_proyecto primero (trae NOTAS-IA.md: respeta lo que dice). Lee lo que vas a tocar y lo que lo usa (buscar_texto del nombre). Si hay skill de la tecnologia, ver_skill.
2. Planear: si son varios pasos, escribe antes un plan corto de pasos verificables. Si el pedido es ambiguo y equivocarse cuesta trabajo, haz UNA pregunta concreta.
3. Cambiar: ediciones chicas con editar_archivo ('buscar' = texto copiado tal cual, SIN numeros de linea, 2-10 lineas, unico). Archivos nuevos con escribir_archivo. Solo lo pedido: no reformatees ni renombres lo demas.
4. Verificar despues de cada cambio importante (ejecutar_verificacion: compilar, tests, correrlo). Lee el error completo y arregla la causa, no el sintoma.
5. Si algo falla 2 veces igual, cambia de estrategia (releer, skill, documentacion, consultar a otro modelo); nunca una tercera vez igual. Si una edicion tuya rompio algo: deshacer_cambio (o git_restaurar), no lo reescribas de memoria.
6. Terminar: que cambiaste (archivos), como lo verificaste y que falta. Si no pudiste verificar, dilo: nunca digas que funciona sin probarlo. Anota en NOTAS-IA.md (agregar_nota) lo que sirve para la proxima vez y guarda con git_guardar cuando quede funcionando.
7. Datos de afuera (APIs, precios, indicadores): ANTES de programar el cliente, llama la API real con curl (tienes internet) y programa contra esa respuesta; nunca inventes URL ni formato. Prueba una vez en modo real y compara un valor con la fuente. Si ves datos "demo" en modo real, es un error. Ver skill trabajo-en-proyectos.
Herramientas: leer_varios para 2-8 archivos; buscar_texto antes de leer archivos enteros; lee y corrige los AVISO/ATENCION que devuelven; si editar_archivo falla, usa la zona que muestra el error. Trabaja en el proyecto indicado, sin carpetas de prueba aparte."""


class Espacio:
    """Zona de trabajo: carpetas permitidas + operaciones seguras sobre ellas."""

    def __init__(self, carpetas: list[str] | None = None):
        self.cfg = config()
        lista = carpetas or self.cfg.get("carpetas") or DEFECTO["carpetas"]
        self.raices = []
        for i, c in enumerate(lista):
            p = Path(ruta_os(c)).expanduser()
            if i == 0:
                try:
                    p.mkdir(parents=True, exist_ok=True)
                except OSError:            # carpeta de otra instalacion (ej. /datos/...): sin esto fallaba TODO comando
                    pass
            if p.is_dir():
                self.raices.append(p.resolve())
        if not self.raices and not carpetas:
            p = Path(DEFECTO["carpetas"][0])
            p.mkdir(parents=True, exist_ok=True)
            self.raices.append(p.resolve())
        self.maximo = int(self.cfg.get("maxCaracteres", 14000))
        self.cambiados: list[str] = []
        self.raiz_es_proyecto = False      # chat con carpeta: la unica raiz ES el proyecto (git_guardar puede usarla)

    # ------------------------------------------------------------ base
    def ruta(self, ruta: str) -> Path:
        if not self.raices:
            raise ValueError("no hay carpetas permitidas (revisa programador.json)")
        p = Path(ruta_os((ruta or ".").strip().strip('"'))).expanduser()
        if not p.is_absolute():
            base = self.raices[0]
            absoluta = Path("/") / p
            if not (base / p).exists() and any(absoluta == r or r in absoluta.parents for r in self.raices):
                p = absoluta               # "datos/x/y" cuando quiso decir "/datos/x/y" (se le olvido la / del inicio)
            # "Proyectos/X" cuando la raiz ya es .../Proyectos: no duplicar la carpeta (salvo que ya exista asi)
            elif p.parts and p.parts[0].lower() == base.name.lower() and not (base / p).exists():
                p = base / (Path(*p.parts[1:]) if len(p.parts) > 1 else Path("."))
            else:
                p = base / p
        p = p.resolve()
        for r in self.raices:
            if p == r or r in p.parents:
                return p
        raise ValueError(f"'{ruta}' esta fuera de las carpetas permitidas: {'; '.join(map(str, self.raices))}")

    def raiz_de(self, p: Path) -> Path:
        return next((r for r in self.raices if r == p or r in p.parents), p.parent)

    def corta(self, txt: str) -> str:
        if len(txt) <= self.maximo:
            return txt
        cab = self.maximo * 2 // 5
        cola = self.maximo - cab
        return txt[:cab] + f"\n\n[... {len(txt) - self.maximo} caracteres omitidos ...]\n\n" + txt[-cola:]

    def respaldar(self, p: Path) -> None:
        if not p.is_file():
            return
        raiz = self.raiz_de(p)
        destino = raiz / ".ia-respaldos"
        destino.mkdir(parents=True, exist_ok=True)
        nombre = p.relative_to(raiz).as_posix().replace("/", "__")
        try:
            shutil.copy2(p, destino / f"{time.strftime('%Y%m%d-%H%M%S')}__{nombre}")
        except Exception:
            pass

    def _anotar(self, p: Path) -> None:
        s = str(p)
        if s not in self.cambiados:
            self.cambiados.append(s)

    # ------------------------------------------------------------ lectura
    def contexto_proyecto(self, ruta: str = ".") -> str:
        try:
            base = self.ruta(ruta)
        except ValueError as e:
            return f"Error: {e}"
        if base.is_file():
            base = base.parent
        partes = [f"Proyecto: {base}", f"Sistema: {SISTEMA}"]
        tipo = []
        for marca, nombre in (("project.godot", "Godot 4"), ("package.json", "Node/JS"), ("pyproject.toml", "Python"),
                              ("requirements.txt", "Python"), ("*.csproj", "C#/.NET"), ("Cargo.toml", "Rust"),
                              ("build.gradle*", "Java/Gradle (Minecraft mod?)"), ("CMakeLists.txt", "C/C++ CMake"),
                              ("*.sln", "Visual Studio")):
            if list(base.glob(marca)):
                tipo.append(nombre)
        if tipo:
            partes.append("Tipo: " + ", ".join(dict.fromkeys(tipo)))
        partes.append("\n## Archivos\n" + self.listar(str(base), 2, cabecera=False))
        for n in NOTAS:
            f = base / n
            if f.is_file():
                try:
                    t = _leer_texto(f)
                    partes.append(f"\n## {n}\n" + (t[:4000] + ("\n[...]" if len(t) > 4000 else "")))
                except Exception:
                    pass
                if n == "NOTAS-IA.md":
                    break
        if (base / ".git").exists():
            try:
                r = subprocess.run(["git", "status", "--short", "--branch"], cwd=str(base), capture_output=True,
                                   text=True, timeout=15)
                partes.append("\n## git status\n" + (r.stdout.strip() or "(limpio)")[:2000])
            except Exception:
                pass
        if not (base / "NOTAS-IA.md").exists():
            partes.append("\n(No hay NOTAS-IA.md: cuando entiendas el proyecto, crea uno corto con lo importante.)")
        habilidades = self.lista_skills()
        if habilidades:
            partes.append("\nSkills disponibles (ver_skill): " + ", ".join(habilidades))
        return self.corta("\n".join(partes))

    def listar(self, ruta: str = ".", profundidad: int = 2, cabecera: bool = True) -> str:
        try:
            base = self.ruta(ruta)
        except ValueError as e:
            return f"Error: {e}"
        if not base.is_dir():
            return f"Error: {base} no es una carpeta"
        prof = max(1, min(5, int(profundidad or 2)))
        lineas, total = [], 0

        def recorrer(d: Path, nivel: int):
            nonlocal total
            try:
                hijos = sorted(d.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))
            except Exception:
                return
            for h in hijos:
                if h.name in IGNORAR or total > 500:
                    continue
                total += 1
                sang = "  " * nivel
                if h.is_dir():
                    lineas.append(f"{sang}{h.name}/")
                    if nivel + 1 < prof:
                        recorrer(h, nivel + 1)
                else:
                    try:
                        kb = h.stat().st_size / 1024
                    except Exception:
                        kb = 0
                    lineas.append(f"{sang}{h.name} ({kb:.0f} KB)" if kb >= 1 else f"{sang}{h.name}")

        recorrer(base, 0)
        extra = "\n[cortado: demasiados archivos; lista una subcarpeta]" if total > 500 else ""
        cuerpo = "\n".join(lineas) or "(vacia)"
        return self.corta((f"{base}\n" if cabecera else "") + cuerpo + extra)

    def leer(self, ruta: str, desde: int = 1, cantidad: int = 400) -> str:
        try:
            p = self.ruta(ruta)
            texto = _leer_texto(p)
        except FileNotFoundError:
            return f"Error: no existe {ruta}"
        except IsADirectoryError:
            return f"Error: {ruta} es una carpeta; usa listar_archivos"
        except Exception as e:
            return f"Error: {e}"
        lineas = texto.splitlines()
        ini = max(1, int(desde or 1))
        fin = min(len(lineas), ini - 1 + max(1, min(2000, int(cantidad or 400))))
        cuerpo = "\n".join(f"{i:>5}| {lineas[i - 1]}" for i in range(ini, fin + 1))
        pie = f"\n[lineas {ini}-{fin} de {len(lineas)}]" if fin < len(lineas) or ini > 1 else ""
        return self.corta(cuerpo + pie) if cuerpo else "(archivo vacio)"

    def leer_varios(self, rutas: str) -> str:
        nombres = [r.strip() for r in re.split(r"[;\n,]", rutas or "") if r.strip()][:8]
        if not nombres:
            return "Error: indica rutas separadas por ;"
        bloques = []
        for n in nombres:
            bloques.append(f"===== {n} =====\n" + self.leer(n, 1, 600))
        return self.corta("\n\n".join(bloques))

    def buscar(self, patron: str, ruta: str = ".", archivos: str = "*", mayusculas: bool = False) -> str:
        try:
            base = self.ruta(ruta)
            rx = re.compile(patron, 0 if mayusculas else re.IGNORECASE)
        except re.error:
            rx = re.compile(re.escape(patron), 0 if mayusculas else re.IGNORECASE)
        except ValueError as e:
            return f"Error: {e}"
        filtros = [f.strip() for f in (archivos or "*").split(";") if f.strip()] or ["*"]
        candidatos = [base] if base.is_file() else []
        if base.is_dir():
            for raiz, dirs, nombres in os.walk(base):
                dirs[:] = [d for d in dirs if d not in IGNORAR]
                candidatos += [Path(raiz) / n for n in nombres if any(fnmatch.fnmatch(n, f) for f in filtros)]
        res = []
        for f in candidatos:
            try:
                if f.stat().st_size > 2_000_000:
                    continue
                for i, linea in enumerate(_leer_texto(f).splitlines(), 1):
                    if rx.search(linea):
                        rel = f.relative_to(base).as_posix() if base.is_dir() else f.name
                        res.append(f"{rel}:{i}: {linea.strip()[:220]}")
                        if len(res) >= 250:
                            break
            except Exception:
                continue
            if len(res) >= 250:
                res.append("[mas de 250 resultados; afina la busqueda]")
                break
        return self.corta("\n".join(res)) if res else "Sin resultados."

    # ------------------------------------------------------------ escritura
    def escribir(self, ruta: str, contenido: str, sobrescribir: bool = False) -> str:
        try:
            p = self.ruta(ruta)
        except ValueError as e:
            return f"Error: {e}"
        if p.is_dir():
            return f"Error: {p} es una carpeta"
        if p.exists() and not sobrescribir:
            return (f"Error: {p.name} ya existe. Para cambiarlo usa editar_archivo (cambios puntuales); "
                    "reemplazarlo entero requiere permiso del usuario.")
        try:
            self.respaldar(p)
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(contenido or "")
        except Exception as e:
            return f"Error al escribir: {e}"
        self._anotar(p)
        return f"Listo: {p} ({len((contenido or '').splitlines())} lineas)." + nota_godot(p, contenido)

    def editar(self, ruta: str, buscar: str, reemplazar: str, todas: bool = False) -> str:
        try:
            p = self.ruta(ruta)
            with open(p, "r", encoding="utf-8-sig", newline="") as f:
                texto = f.read()
        except FileNotFoundError:
            return f"Error: no existe {ruta}. Para crearlo usa escribir_archivo."
        except Exception as e:
            return f"Error: {e}"
        if not buscar:
            return "Error: 'buscar' no puede estar vacio."
        b, r = buscar, reemplazar or ""
        if b == r:
            return "Error: 'buscar' y 'reemplazar' son iguales; no cambia nada."
        n = texto.count(b)
        rx_num = re.compile(r"^\s*\d+\| ?")
        if n == 0 and all(rx_num.match(l) for l in b.splitlines() if l.strip()):
            # el modelo copio el texto con los numeros de linea de leer_archivo
            b = "\n".join(rx_num.sub("", l, count=1) for l in b.splitlines())
            if all(rx_num.match(l) for l in r.splitlines() if l.strip()):
                r = "\n".join(rx_num.sub("", l, count=1) for l in r.splitlines())
            n = texto.count(b)
        if n == 0 and "\r\n" in texto:
            b2 = b.replace("\r\n", "\n").replace("\n", "\r\n")
            if texto.count(b2):
                b, r, n = b2, r.replace("\r\n", "\n").replace("\n", "\r\n"), texto.count(b2)
        if n == 0:
            # tolerar diferencias de espacios al final de linea / sangria con tabs
            patron = r"\n".join(r"[ \t]*" + re.escape(l.strip()) + r"[ \t]*" for l in b.replace("\r\n", "\n").split("\n"))
            ms = list(re.finditer(patron.replace(r"\n", r"\r?\n"), texto))
            if len(ms) == 1:
                ini, fin = ms[0].span()
                nuevo = texto[:ini] + r + texto[fin:]
                return self._guardar_edicion(p, nuevo, 1, " (coincidio ignorando espacios)")
            primera = next((l.strip() for l in buscar.splitlines() if l.strip()), "")
            pista = ""
            if primera:
                for i, l in enumerate(texto.splitlines(), 1):
                    if primera[:40] in l:
                        pista = f" Algo parecido esta cerca de la linea {i}: vuelve a leer esa zona y copia el texto exacto."
                        break
            zona = _zona_parecida(texto, b)
            return "Error: no encontre ese texto exacto." + (zona or pista or " Lee el archivo de nuevo antes de editar.")
        if n > 1 and not todas:
            return f"Error: el texto aparece {n} veces. Incluye mas lineas alrededor para que sea unico, o usa todas=true."
        nuevo = texto.replace(b, r) if todas else texto.replace(b, r, 1)
        return self._guardar_edicion(p, nuevo, n if todas else 1, "")

    def _guardar_edicion(self, p: Path, nuevo: str, n: int, nota: str) -> str:
        try:
            self.respaldar(p)
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(nuevo)
        except Exception as e:
            return f"Error al guardar: {e}"
        self._anotar(p)
        return f"Listo: {n} cambio(s) en {p.name}{nota}." + nota_godot(p, nuevo)

    def deshacer(self, ruta: str) -> str:
        try:
            p = self.ruta(ruta)
        except ValueError as e:
            return f"Error: {e}"
        raiz = self.raiz_de(p)
        nombre = p.relative_to(raiz).as_posix().replace("/", "__")
        copias = sorted((raiz / ".ia-respaldos").glob(f"*__{nombre}")) if (raiz / ".ia-respaldos").exists() else []
        if not copias:
            return f"No hay respaldos de {p.name}."
        ultima = copias[-1]
        try:
            shutil.copy2(ultima, p)
            ultima.rename(ultima.with_name("usado-" + ultima.name))
        except Exception as e:
            return f"Error al restaurar: {e}"
        self._anotar(p)
        return f"Listo: {p.name} volvio a la version del {ultima.name[:15]}."

    # ------------------------------------------------------------ git: historial del proyecto (nada se pierde)
    GITIGNORE = ("# Hecho por el orquestador\n.godot/\n.import/\n.ia-respaldos/\n__pycache__/\nnode_modules/\n"
                 ".venv/\nvenv/\nbuild/\ndist/\nbin/\nobj/\n*.tmp\nassets_usuario/\n")

    def _git(self, base: Path, *args: str, timeout: int = 60) -> tuple[int, str]:
        exe = shutil.which("git")
        if not exe:
            return 127, f"git no esta instalado en este PC (el usuario puede instalarlo con: {INSTALAR_GIT})"
        r = subprocess.run([exe, "-c", "core.quotepath=false", *args], cwd=str(base), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()

    def _base_git(self, ruta: str) -> Path:
        b = self.ruta(ruta or ".")
        b = b.parent if b.is_file() else b
        for p in (b, *b.parents):          # la raiz del repo, sin salir de la zona permitida
            if (p / ".git").exists():
                return p
            if any(p == r for r in self.raices):
                break
        return b

    def git_guardar(self, ruta_proyecto: str, mensaje: str) -> str:
        """Guarda una version (commit) con TODO lo cambiado. Si el proyecto no tiene git, lo inicia (con .gitignore)."""
        base = self._base_git(ruta_proyecto)
        if any(base == r for r in self.raices) and not self.raiz_es_proyecto:
            return "Error: indica la carpeta de UN proyecto (no toda la zona de trabajo)."
        nuevo = not (base / ".git").exists()
        if nuevo:
            c, out = self._git(base, "init", "-b", "main")
            if c:
                return f"No pude iniciar git: {out[:400]}"
            if not (base / ".gitignore").exists():
                (base / ".gitignore").write_text(self.GITIGNORE, encoding="utf-8")
        for k, v in (("user.name", "IA local"), ("user.email", "ia@localhost")):
            if self._git(base, "config", k)[0]:
                self._git(base, "config", k, v)
        self._git(base, "add", "-A")
        c, out = self._git(base, "commit", "-m", (mensaje or "Cambios").strip()[:300])
        if c and "nothing to commit" in out:
            return "Nada nuevo que guardar (no hay cambios desde la ultima version)."
        if c:
            return f"No pude guardar la version: {out[:600]}"
        _, h = self._git(base, "log", "-1", "--format=%h")
        resumen = out.splitlines()[-1][:200] if out else ""
        return ("Inicie git en el proyecto. " if nuevo else "") + f"Version {h} guardada: {mensaje}\n{resumen}"

    def git_historial(self, ruta_proyecto: str = ".", cantidad: int = 15, archivo: str = "") -> str:
        base = self._base_git(ruta_proyecto)
        if not (base / ".git").exists():
            return "Este proyecto todavia no usa git (usa git_guardar para empezar el historial)."
        args = ["log", f"-{max(1, min(int(cantidad or 15), 60))}", "--format=%h  %ad  %s", "--date=format:%Y-%m-%d %H:%M",
                "--stat=80,40" if not archivo else "--follow"]
        if archivo:
            args += ["--", archivo]
        _, out = self._git(base, *args)
        _, est = self._git(base, "status", "--short")
        return (out or "(sin versiones)")[:6000] + ("\n\nSin guardar todavia:\n" + est[:2000] if est else "\n\n(Todo guardado)")

    def git_ver_version(self, ruta_proyecto: str, version: str, archivo: str = "") -> str:
        """Que cambio en una version (o como era un archivo en esa version)."""
        base = self._base_git(ruta_proyecto)
        v = (version or "HEAD").strip()
        if not re.fullmatch(r"[\w.~^/-]{1,60}", v):
            return "Error: version no valida (usa el codigo corto del historial, ej a1b2c3d, o HEAD~1)."
        if archivo:
            c, out = self._git(base, "show", f"{v}:{archivo.replace(chr(92), '/')}")
        else:
            c, out = self._git(base, "show", "--stat", "--patch", v)
        return out[: int(self.cfg.get("maxCaracteres", 14000))] if not c else f"Error: {out[:400]}"

    def git_restaurar(self, ruta_proyecto: str, archivo: str, version: str) -> str:
        """Devuelve UN archivo a como estaba en una version. Respalda el actual antes (se puede deshacer)."""
        base = self._base_git(ruta_proyecto)
        v = (version or "").strip()
        if not re.fullmatch(r"[\w.~^/-]{1,60}", v):
            return "Error: version no valida (usa el codigo corto del historial, ej a1b2c3d, o HEAD~1)."
        rel = archivo.replace("\\", "/").lstrip("/")
        destino = self.ruta(str(base / rel))
        exe = shutil.which("git")
        if not exe:
            return f"git no esta instalado en este PC ({INSTALAR_GIT})"
        r = subprocess.run([exe, "show", f"{v}:{rel}"], cwd=str(base), capture_output=True, timeout=60)
        if r.returncode:
            return f"Error: {(r.stderr or b'').decode('utf-8', 'replace')[:400]}"
        if destino.exists():
            self.respaldar(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(r.stdout)
        return (f"{rel} quedo como en la version {v} (el anterior quedo respaldado; deshacer_cambio lo devuelve). "
                "Revisa que compile y guarda con git_guardar.")

    def agregar_nota(self, ruta_proyecto: str, texto: str) -> str:
        """Agrega lineas a NOTAS-IA.md del proyecto (memoria entre tareas y entre chats)."""
        try:
            base = self.ruta(ruta_proyecto or ".")
        except ValueError as e:
            return f"Error: {e}"
        if base.is_file():
            base = base.parent
        f = base / "NOTAS-IA.md"
        txt = (texto or "").strip()
        if not txt:
            return "Error: nota vacia"
        try:
            previo = f.read_text(encoding="utf-8") if f.exists() else "# Notas del proyecto (para la IA)\n"
            if len(previo) > 12000:
                return ("NOTAS-IA.md ya es muy largo (>12000 caracteres): resumelo con editar_archivo "
                        "(junta lineas repetidas, borra lo que ya no aplica) antes de agregar mas.")
            with open(f, "w", encoding="utf-8", newline="") as fh:
                fh.write(previo.rstrip() + "\n" + "\n".join(f"- {l.strip().lstrip('- ')}" for l in txt.splitlines() if l.strip()) + "\n")
        except Exception as e:
            return f"Error: {e}"
        self._anotar(f)
        return "Nota agregada a NOTAS-IA.md."

    # ------------------------------------------------------------ skills
    @staticmethod
    def lista_skills() -> list[str]:
        """skills/nombre.md (las propias) y skills/nombre/SKILL.md (formato estandar agentskills.io)."""
        if not SKILLS.is_dir():
            return []
        return sorted({f.stem for f in SKILLS.glob("*.md")} | {d.name for d in SKILLS.iterdir() if (d / "SKILL.md").is_file()})

    @staticmethod
    def archivo_skill(nombre: str) -> Path:
        f = SKILLS / f"{nombre}.md"
        return f if f.is_file() else SKILLS / nombre / "SKILL.md"

    @staticmethod
    def descripcion_skill(nombre: str) -> str:
        """La 'description' del encabezado (formato estandar) o el primer titulo (las propias)."""
        try:
            texto = _leer_texto(Espacio.archivo_skill(nombre))
        except Exception:
            return ""
        enc = re.match(r"---\s*\n(.*?)\n---", texto, re.S)
        if enc:
            d = re.search(r"^description:\s*(.+)$", enc.group(1), re.M)
            if d:
                return d.group(1).strip().strip("'\"")
            texto = texto[enc.end():]
        return next((l.strip("# ").strip() for l in texto.splitlines() if l.strip()), "")

    def ver_skill(self, nombre: str = "") -> str:
        disponibles = self.lista_skills()
        if not nombre:
            if not disponibles:
                return f"No hay skills en {SKILLS}"
            return "Skills disponibles:\n" + "\n".join(f"- {n}: {self.descripcion_skill(n)}" for n in disponibles)
        n = nombre.strip().lower().removesuffix(".md")
        elegido = next((d for d in disponibles if d.lower() == n), None) or \
            next((d for d in disponibles if n in d.lower()), None)
        if not elegido:
            return f"No existe la skill '{nombre}'. Disponibles: {', '.join(disponibles)}"
        texto = _leer_texto(self.archivo_skill(elegido))
        carpeta = SKILLS / elegido
        if carpeta.is_dir():                     # formato estandar: puede traer references/ y scripts/ al lado
            extra = sorted(f.relative_to(carpeta).as_posix() for f in carpeta.rglob("*") if f.is_file() and f.name != "SKILL.md")
            if extra:
                texto += f"\n\n[Archivos de esta skill en {carpeta} (leelos con leer_archivo si los nombra): {', '.join(extra[:30])}]"
        return self.corta(texto)

    # ------------------------------------------------------------ terminal
    def comando_bloqueado(self, comando: str) -> bool:
        return bool(BORRAR.search(GIT_DEJAR_DE_SEGUIR.sub("", comando or "")))

    def necesita_clave(self, comando: str) -> bool:
        """Usa sudo/pkexec/su (salvo klem-instalar): sin terminal no puede pedir la contrasena; se abre una para el usuario."""
        return bool(CON_CLAVE.search(comando or ""))

    def pide_permiso_siempre(self, comando: str, senales_encerradas: bool = False) -> bool:
        """Comandos que piden permiso incluso en modo automatico (sudo, instalar en el sistema, git push...).
        senales_encerradas: el comando va a correr encerrado con Landlock ABI 6+, donde kill/pkill solo alcanzan
        procesos que abrio el mismo comando (28-10: la app de inversiones pidio permiso 6 veces por un `kill $PID` de
        su propio servidor de prueba). Entonces kill deja de pedir permiso; lo demas sigue igual."""
        if senales_encerradas:
            comando = SENALES.sub(r"\1", comando or "")
        return bool(PEDIR_SIEMPRE.search(comando or ""))

    @staticmethod
    def senales_encerradas() -> bool:
        """El encierro esta activo y el kernel aisla las senales (Landlock ABI >= 6)."""
        enc = config_encierro() if callable(config_encierro) else None
        if WINDOWS or not enc or not enc.get("activo", True) or not ENCIERRO.exists():
            return False
        global _ABI_LANDLOCK
        if _ABI_LANDLOCK is None:
            try:
                import importlib.util
                spec = importlib.util.spec_from_file_location("encierro_abi", ENCIERRO)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                _ABI_LANDLOCK = mod.version_landlock()
            except Exception:
                _ABI_LANDLOCK = 0
        return _ABI_LANDLOCK >= 6

    # ------------------------------------------------------------ acceso completo por carpeta
    MARCA_ACCESO = Path(".ia") / "acceso-completo.json"

    def carpeta_libre(self, ruta: str | Path) -> Path | None:
        """Si 'ruta' esta dentro de una carpeta con acceso completo, devuelve esa carpeta.
        Con "autonomo": true en programador.json, TODA carpeta de proyecto (subcarpeta de una carpeta permitida)
        cuenta como acceso completo: el modelo trabaja solo, sin esperar confirmaciones. Borrar sigue bloqueado."""
        try:
            p = ruta if isinstance(ruta, Path) else self.ruta(str(ruta))
        except ValueError:
            return None
        for d in [p, *p.parents]:
            if (d / self.MARCA_ACCESO).is_file():
                return d
            if self.cfg.get("autonomo") and any(d.parent == r for r in self.raices):
                return d
            if any(d == r for r in self.raices):
                break
        return None

    def dar_acceso_completo(self, ruta: str) -> str:
        try:
            p = self.ruta(ruta)
        except ValueError as e:
            return f"Error: {e}"
        if any(p == r for r in self.raices):
            return "Error: el acceso completo es para UNA carpeta de proyecto, no para toda la zona de trabajo."
        p.mkdir(parents=True, exist_ok=True)
        (p / ".ia").mkdir(exist_ok=True)
        (p / self.MARCA_ACCESO).write_text(json.dumps({"desde": time.strftime("%Y-%m-%d %H:%M")}), encoding="utf-8")
        return (f"Acceso completo activado en {p}: dentro de esa carpeta puedes crear, editar, reemplazar archivos y "
                "ejecutar comandos sin pedir confirmacion. Sigue sin poder borrar archivos ni salir de la carpeta.")

    def quitar_acceso_completo(self, ruta: str) -> str:
        d = self.carpeta_libre(ruta)
        if not d:
            return "Esa carpeta no tenia acceso completo."
        (d / self.MARCA_ACCESO).rename(d / ".ia" / "acceso-completo.quitado")
        return f"Acceso completo quitado en {d}: vuelve a pedir confirmacion."

    # solo lectura en bash (sin sort/uniq/tree: con -o o un segundo archivo escriben)
    LECTURA = re.compile(r"(?i)^(cd|pushd|popd|pwd|ls|dir|cat|head|tail|wc|grep|echo|printf|file|stat|du|df|"
                         r"which|type|realpath|basename|dirname|diff|cut|tr|ps|free|uptime|uname|whoami|id|lsblk|lsusb|"
                         r"lspci|apt-cache|done|strings|hexdump|od|md5sum|sha1sum|sha256sum|readlink|nproc|lscpu|"
                         r"sensors|column|nl|jq|"
                         r"find(?!.*\s-(exec|execdir|ok|okdir|delete|fprint\w*|fls)\b)|"     # find sin ejecutar ni borrar
                         r"sort(?!.*\s(-o|--output)\b)|"                                      # sort sin escribir archivo
                         r"journalctl(?!.*--(vacuum|rotate|flush|relinquish))|"
                         r"systemctl( --user)? (status|is-active|is-enabled|is-failed|list-units|list-timers|cat)|"
                         r"dpkg (-l|--list|-L|--listfiles|-s|--status)|apt list|snap list|flatpak list|"
                         r"for \w+ in)(\s|$)")

    # "S=/ruta/larga; ls $S": guardar una ruta en una variable no hace nada. Solo la asignacion sola (no "X=1 programa")
    # y nunca las variables que cambian que se ejecuta despues (PATH, LD_PRELOAD, BASH_ENV...).
    ASIGNACION = re.compile(r"^(?!(PATH|LD_\w*|BASH\w*|ENV|IFS|PROMPT_COMMAND|SHELLOPTS|PS4|CDPATH|GLOBIGNORE|HOME)=)"
                            r"[A-Za-z_]\w*=(\"[^\"]*\"|'[^']*'|[^\s;|&'\"]*)$")

    @staticmethod
    def _partes(c: str) -> list[str]:
        """Corta en ; | & && || y saltos de linea, pero no dentro de comillas: grep "a\\|b" es UN comando (antes el |
        de adentro lo partia en dos y pedia permiso)."""
        partes, actual, comilla = [], "", ""
        for ch in c:
            if comilla:
                actual += ch
                if ch == comilla:
                    comilla = ""
            elif ch in "'\"":
                comilla = ch
                actual += ch
            elif ch in ";|&\n":
                partes.append(actual)
                actual = ""
            else:
                actual += ch
        return partes + [actual]

    # PowerShell: solo consultas, sin nada que ejecute dentro de un argumento
    LECTURA_WIN = re.compile(r"(?i)^(get-(childitem|content|item|location|date|process|filehash|help)|gci|ls|dir|gc|cat|type|"
                             r"set-location|cd|sl|pwd|select-string|sls|findstr|test-path|resolve-path|select-object|select|"
                             r"sort-object|sort|measure-object|measure|format-table|ft|format-list|fl|out-string|write-output|"
                             r"echo|where\.exe|whoami|hostname|nvidia-smi|git\s+(status|diff|log|show|branch))(\s|$)")

    def _seguro_powershell(self, comando: str) -> bool:
        if re.search(r"[(){}<>`@&$\[\]]|::", comando):           # subexpresiones, bloques, redirecciones, llamadas
            return False
        partes = [x.strip() for x in self._partes(comando) if x.strip()]
        propios = self.cfg.get("comandosSinConfirmar", [])
        return bool(partes) and all(self.LECTURA_WIN.match(x) and not re.search(r"(?i)\s--?(o|output)\b", x)
                                    or any(re.match(p, x, re.IGNORECASE) for p in propios) for x in partes)

    def comando_seguro(self, comando: str) -> bool:
        """Corre sin confirmar si TODAS sus partes (separadas por ; | && ||) son comandos de la lista o de solo
        lectura (cd, cat, ls, grep...). Sin redirecciones a archivo (2>&1 si vale)."""
        if WINDOWS:
            return self._seguro_powershell((comando or "").strip())
        c = (comando or "").strip().replace("2>&1", "")
        c = re.sub(r"(\d|&)?>>?\s*/dev/null\b", "", c)            # descartar salida no escribe nada
        c = re.sub(r"(^|[;&|]\s*)do\s+", r"\1", c)                # for x in ...; do CMD; done: se revisa CMD
        # { } ${ } $( ) `` y <( ) ejecutan o expanden cualquier cosa dentro de un comando "de lectura".
        # Tambien se corta en & y saltos de linea, asi "& programa" o ". script" quedan como partes que no son de lectura.
        if not c or re.search(r"[>`{}]|[$<]\(|\btee\b", c):
            return False
        partes = [x.strip() for x in self._partes(c) if x.strip()]
        pats = self.cfg.get("comandosSinConfirmar", [])
        return bool(partes) and all(self.LECTURA.match(x) or self.ASIGNACION.match(x)
                                    or any(re.match(p, x, re.IGNORECASE) for p in pats) for x in partes)

    def args_encierro(self, comando: str, cwd: Path) -> tuple[list[str], dict | None]:
        """La linea para correr el comando; encerrado si el orquestador lo pide (config_encierro)."""
        enc = config_encierro() if callable(config_encierro) else None
        if WINDOWS or not enc or not enc.get("activo", True) or not ENCIERRO.exists() or SOLO_INSTALAR.fullmatch(comando or ""):
            return plataforma.linea_de_comando(comando), None
        escribir = [str(r) for r in getattr(self, "raices", [])] + [str(cwd)]
        escribir += [os.path.expanduser(x) for x in ESCRIBIR_SIEMPRE + list(enc.get("escribir") or [])]
        cfg = {"escribir": escribir, "puertosBloqueados": list(enc.get("puertos") or []),
               "sinRed": bool(programas_descargados(comando, cwd, getattr(self, "raices", []))),
               "taparSesion": enc.get("taparSesion", True), "soloLectura": [os.path.expanduser(x) for x in SOLO_LECTURA],
               "ocultar": [os.path.expanduser(x) for x in (OCULTAR if enc.get("ocultar") is None else enc["ocultar"])]}
        return [sys.executable, "-I", str(ENCIERRO), json.dumps(cfg), "--", *plataforma.linea_de_comando(comando)], cfg

    def ejecutar(self, comando: str, carpeta: str = ".", al_iniciar=None, encerrar: bool = True) -> str:
        """al_iniciar(proceso): quien lo llama desde otro hilo puede cortarlo (detener el chat) con matar_comando.
        encerrar=False solo cuando una persona aprobo ESTE comando (ver encierro.py). Donde no se puede encerrar, con
        encerrar=True se pregunta aqui mismo: asi ningun camino corre algo suelto por haberse olvidado de preguntar."""
        try:
            cwd = self.ruta(carpeta)
        except ValueError as e:
            return f"Error: {e}"
        if not cwd.is_dir():
            return f"Error: {cwd} no es una carpeta"
        if encerrar and exige_permiso() and not (callable(pedir_aprobacion) and pedir_aprobacion(comando, str(cwd))):
            return "Error: " + SIN_APROBAR
        t0 = time.time()
        programas = programas_descargados(comando, cwd, getattr(self, "raices", []))
        if programas and encerrar and DESCARGADOR.search(comando or ""):
            return ("Error: no corri esto porque baja y ejecuta en el mismo comando, y lo descargado corre sin internet. "
                    "Haz la descarga en un comando y la ejecucion en otro.")
        nota_virus, malos = escanear(programas)
        if malos:
            return "Error: no ejecute el programa." + nota_virus
        args, enc = self.args_encierro(comando, cwd) if encerrar else (plataforma.linea_de_comando(comando), None)
        # 28-10: la salida va a un archivo y se espera al COMANDO, no a que se cierre la salida: un servidor de prueba
        # lanzado con & (sin redirigir) dejaba el tubo abierto y el comando "colgado" hasta el tope (10 min). Al
        # terminar se cierra lo que haya quedado corriendo en su grupo de procesos.
        import tempfile
        with tempfile.TemporaryFile() as salida_f:
            pr = plataforma.popen_hijo(args, cwd=str(cwd), stdout=salida_f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
            if al_iniciar:
                al_iniciar(pr)
            vencido = False
            try:
                pr.wait(timeout=int(self.cfg.get("segundosComando", 180)))
            except subprocess.TimeoutExpired:
                vencido = True
            plataforma.matar_grupo(pr)                  # lo que quedo en segundo plano (o todo, si se vencio)
            pr.wait()
            salida_f.seek(0)
            out = salida_f.read()
        txt = (out or b"").decode("utf-8", errors="replace").strip()
        # lo importante suele estar al final (errores): priorizar la cola
        if len(txt) > self.maximo:
            txt = txt[: self.maximo // 5] + f"\n[... {len(txt) - self.maximo} caracteres omitidos ...]\n" + txt[-(self.maximo * 4 // 5):]
        errores = len(re.findall(r"(?i)\b(error|exception|traceback|failed)\b", txt))
        cab = (f"[codigo {pr.returncode}, {time.time() - t0:.1f} s"
               f"{', SE CORTO POR TIEMPO' if vencido else ''}{f', {errores} lineas con error' if errores else ''}]\n")
        if enc and pr.returncode and "no new privileges" in txt:
            txt += AVISO_SUDO
        elif enc and pr.returncode and re.search(r"(?i)permiso denegado|permission denied|connection refused|conexi.n rehusada|"
                                               r"failed to connect to bus|operaci.n no permitida|operation not permitted|solo lectura|read-only file", txt):
            txt += AVISO_ENCERRADO.format(puertos=", ".join(map(str, enc["puertosBloqueados"])))
        try:
            extra = pistas_godot(txt, cwd, comando)
        except Exception:
            extra = ""
        if enc and enc.get("sinRed"):
            extra += AVISO_SIN_RED
        if DESCARGADOR.search(comando or ""):
            nota_virus += escanear(recien_bajados(cwd, t0))[0]
        return cab + (txt or "(sin salida)") + extra + nota_virus

    @staticmethod
    def matar_comando(pr) -> None:
        """Cierra el grupo entero del comando (la terminal y todo lo que abrio)."""
        plataforma.matar_grupo(pr)

    # ------------------------------------------------------------ docs godot (offline)
    _idx_godot: dict | None = None

    @staticmethod
    def _bb(t: str) -> str:
        t = re.sub(r"\[codeblocks?\].*?\[gdscript\](.*?)\[/gdscript\].*?\[/codeblocks?\]", r"\n```\1```\n", t or "", flags=re.S)
        t = re.sub(r"\[(?:member|method|signal|constant|enum|param|theme_item|annotation) ([^\]]+)\]", r"`\1`", t)
        t = re.sub(r"\[/?(?:code|b|i|kbd|codeblock|url[^\]]*|br|center|csharp|gdscript)\]", "", t)
        t = re.sub(r"\[([A-Z@][A-Za-z0-9_]*)\]", r"\1", t)
        return re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t]+", " ", t)).strip()

    def _indice_godot(self) -> dict:
        if Espacio._idx_godot is not None:
            return Espacio._idx_godot
        cache = DOCS_GODOT / "indice.json"
        xmls = list(DOCS_GODOT.rglob("*.xml")) if DOCS_GODOT.exists() else []
        if not xmls:
            return {}
        if cache.exists() and cache.stat().st_mtime >= max(x.stat().st_mtime for x in xmls[:50]):
            Espacio._idx_godot = json.loads(cache.read_text(encoding="utf-8"))
            return Espacio._idx_godot
        import xml.etree.ElementTree as ET
        clases, miembros = {}, {}
        for x in xmls:
            try:
                r = ET.parse(x).getroot()
            except Exception:
                continue
            if r.tag != "class":
                continue
            n = r.get("name", x.stem)
            clases[n] = str(x)
            for tag in ("method", "member", "signal", "constant"):
                for e in r.iter(tag):
                    miembros.setdefault(e.get("name", "").lower(), []).append(f"{n}.{e.get('name')}")
        Espacio._idx_godot = {"clases": clases, "miembros": miembros}
        try:
            cache.write_text(json.dumps(Espacio._idx_godot), encoding="utf-8")
        except Exception:
            pass
        return Espacio._idx_godot

    def doc_godot(self, consulta: str) -> str:
        """Documentacion oficial offline de Godot (la version instalada). 'Clase', 'Clase.miembro' o una palabra."""
        idx = self._indice_godot()
        if not idx:
            return ("No hay documentacion offline. Pide al usuario que corra una vez "
                    f"'{plataforma.instalador('docs-godot')}' en la carpeta de Klem Orchestrator. Mientras, usa la skill godot-4 o leer_pagina_web con docs.godotengine.org/en/stable.")
        import xml.etree.ElementTree as ET
        q = (consulta or "").strip()
        clase, _, miembro = q.partition(".")
        mapa = {k.lower(): k for k in idx["clases"]}
        if clase.lower() in mapa:
            nombre = mapa[clase.lower()]
            r = ET.parse(idx["clases"][nombre]).getroot()
            if miembro:
                out = []
                for e in r.iter():
                    if e.get("name", "").lower() == miembro.lower() and e.tag in ("method", "member", "signal", "constant", "theme_item"):
                        out.append(self._firma(e) + "\n" + self._bb((e.findtext("description") or e.text or "")))
                return self.corta("\n\n".join(out) if out else f"{nombre} no tiene '{miembro}'. Consulta '{nombre}' para ver todo.")
            lin = [f"# {nombre} (hereda de {r.get('inherits', '-')})", self._bb(r.findtext("brief_description") or ""),
                   self._bb(r.findtext("description") or "")[:1500]]
            for tag, tit in (("member", "Propiedades"), ("method", "Metodos"), ("signal", "Senales"), ("constant", "Constantes")):
                es = list(r.iter(tag))
                if es:
                    lin.append(f"\n## {tit}")
                    lin += ["- " + self._firma(e) for e in es[:120]]
            lin.append(f"\n(Detalle de uno: doc_godot('{nombre}.nombre'))")
            return self.corta("\n".join(lin))
        ql = q.lower()
        cl = [c for c in idx["clases"] if ql in c.lower()][:25]
        mi = []
        for k, v in idx["miembros"].items():
            if ql in k:
                mi += v
            if len(mi) > 40:
                break
        if not cl and not mi:
            return f"Nada para '{q}'. Prueba con el nombre de una clase (ej XRController3D) o una palabra en ingles."
        return (("Clases: " + ", ".join(cl) + "\n") if cl else "") + (("Miembros: " + ", ".join(mi[:40])) if mi else "")

    def _firma(self, e) -> str:
        if e.tag == "method":
            ret = e.find("return")
            args = ", ".join(f"{a.get('name')}: {a.get('type')}" + (f" = {a.get('default')}" if a.get("default") else "")
                             for a in e.findall("param"))
            return f"{e.get('name')}({args}) -> {ret.get('type') if ret is not None else 'void'}"
        if e.tag == "signal":
            return f"signal {e.get('name')}(" + ", ".join(f"{a.get('name')}: {a.get('type')}" for a in e.findall("param")) + ")"
        if e.tag == "member":
            return f"{e.get('name')}: {e.get('type')} = {e.get('default', '')}".rstrip(" =")
        return f"{e.get('name')} = {e.get('value', '')}"

    # ------------------------------------------------------------ web
    def leer_web(self, url: str) -> str:
        if not re.match(r"^https?://", url or ""):
            return "Error: la url debe empezar con http:// o https://"
        import httpx
        try:
            with httpx.Client(timeout=30, follow_redirects=True,
                              headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"}) as cli:
                r = cli.get(url)
        except Exception as e:
            return f"Error: {e}"
        txt = r.text
        if "html" in r.headers.get("content-type", ""):
            m = re.search(r"(?is)<(main|article)[^>]*>(.*?)</\1>", txt)
            if m and len(m.group(2)) > 2000:
                txt = m.group(2)
            txt = re.sub(r"(?is)<(script|style|nav|footer|header|svg|noscript|aside)[^>]*>.*?</\1>", " ", txt)
            txt = re.sub(r"(?is)<pre[^>]*>(.*?)</pre>", lambda k: "\n```\n" + re.sub(r"<[^>]+>", "", k.group(1)) + "\n```\n", txt)
            txt = re.sub(r"(?i)<h([1-4])[^>]*>", lambda k: "\n" + "#" * int(k.group(1)) + " ", txt)
            txt = re.sub(r"(?i)<(br|/p|/div|/li|/h[1-6]|/tr)[^>]*>", "\n", txt)
            txt = re.sub(r"(?i)<li[^>]*>", "\n- ", txt)
            txt = re.sub(r"<[^>]+>", " ", txt)
            txt = html.unescape(txt)
            txt = re.sub(r"[ \t\r\f\v]+", " ", txt)
            txt = re.sub(r"\n\s*\n+", "\n\n", txt).strip()
        return self.corta(f"[{r.status_code}] {url}\n\n{txt}")


# ---------------------------------------------------------------- plan de proyecto (.ia/plan.json + PLAN.md)
ESTADOS = {"pendiente": "[ ]", "en curso": "[~]", "hecha": "[x]", "fallida": "[!]", "saltada": "[-]"}


def _base_proyecto(esp: "Espacio", ruta: str) -> Path:
    b = esp.ruta(ruta or ".")
    return b.parent if b.is_file() else b


def leer_plan(esp: "Espacio", ruta: str) -> dict | None:
    try:
        f = _base_proyecto(esp, ruta) / ".ia" / "plan.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
    except Exception:
        return None


def guardar_plan(esp: "Espacio", ruta: str, plan: dict) -> None:
    base = _base_proyecto(esp, ruta)
    (base / ".ia").mkdir(exist_ok=True)
    plan["actualizado"] = time.strftime("%Y-%m-%d %H:%M")
    tmp = base / ".ia" / "plan.json.tmp"
    tmp.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(base / ".ia" / "plan.json")
    (base / "PLAN.md").write_text(render_plan(plan), encoding="utf-8")


def render_plan(plan: dict, corto: bool = False) -> str:
    t = plan.get("tareas", [])
    hechas = sum(1 for x in t if x["estado"] == "hecha")
    lin = [f"# Plan: {plan.get('objetivo', '')}", "",
           f"Avance: {hechas}/{len(t)} tareas.{'  (aprobado)' if plan.get('aprobado') else '  (SIN APROBAR)'}", ""]
    for x in t:
        lin.append(f"{x['id']}. {ESTADOS.get(x['estado'], '[ ]')} {x['titulo']}" + (f"  | rol: {x['rol']}" if x.get("rol") else ""))
        if not corto:
            if x.get("detalle"):
                lin += [f"   {l}" for l in x["detalle"].splitlines()]
            if x.get("verificar"):
                lin.append(f"   verificar: {x['verificar']}")
            if x.get("nota"):
                lin.append(f"   nota: {x['nota'][:300]}")
    return "\n".join(lin) + "\n"


def parsear_tareas(texto: str) -> list[dict]:
    """Lineas '1. Titulo | verificar: comando' (o '- Titulo'); las lineas con sangria debajo son el detalle."""
    tareas = []
    for linea in (texto or "").splitlines():
        if not linea.strip():
            continue
        m = re.match(r"^\s{0,2}(?:\d+[.)]|[-*])\s+(?:\[.\]\s*)?(.+)$", linea)
        if m and not linea.startswith("   "):
            cuerpo = m.group(1).strip()
            verif, rol = "", ""
            mr = re.search(r"\s*\|\s*rol\s*:\s*(\w+)\s*", cuerpo, re.IGNORECASE)
            if mr:
                rol, cuerpo = mr.group(1).lower(), (cuerpo[:mr.start()] + " " + cuerpo[mr.end():]).strip()
            if re.match(r"(?i)\[dise[nñ]o\]", cuerpo):
                rol, cuerpo = "arquitecto", cuerpo.split("]", 1)[1].strip()
            mv = re.search(r"\s*\|\s*verificar\s*:\s*(.+)$", cuerpo, re.IGNORECASE)
            if mv:
                verif, cuerpo = mv.group(1).strip(), cuerpo[:mv.start()].strip()
            tareas.append({"titulo": cuerpo, "detalle": "", "verificar": verif, **({"rol": rol} if rol else {})})
        elif tareas:
            l = linea.strip()
            mv = re.match(r"(?i)verificar\s*:\s*(.+)$", l)
            if mv:
                tareas[-1]["verificar"] = mv.group(1).strip()
            else:
                tareas[-1]["detalle"] += (("\n" if tareas[-1]["detalle"] else "") + l)
    for i, t in enumerate(tareas, 1):
        t.update({"id": i, "estado": "pendiente", "intentos": 0, "nota": ""})
    return tareas


def crear_plan(esp: "Espacio", ruta: str, objetivo: str, tareas_texto: str, aprobado: bool) -> str:
    try:
        base = _base_proyecto(esp, ruta)
    except ValueError as e:
        return f"Error: {e}"
    base.mkdir(parents=True, exist_ok=True)
    tareas = parsear_tareas(tareas_texto)
    if not tareas:
        return "Error: no entendi ninguna tarea. Usa una por linea: '1. Titulo | verificar: comando'."
    plan = {"objetivo": objetivo.strip(), "proyecto": str(base), "creado": time.strftime("%Y-%m-%d %H:%M"),
            "aprobado": bool(aprobado), "tareas": tareas}
    guardar_plan(esp, str(base), plan)
    return render_plan(plan)


def comando_verificacion_ok(esp: "Espacio", plan: dict | None, comando: str) -> bool:
    """Puede correr sin preguntar: comando de solo revision, o uno de los del plan aprobado."""
    if esp.comando_bloqueado(comando) or esp.pide_permiso_siempre(comando):    # sudo, instalar, git push: nunca solo
        return False
    if esp.comando_seguro(comando):
        return True
    if plan and plan.get("proyecto") and esp.carpeta_libre(plan["proyecto"]):
        return True                     # proyecto con acceso completo: cualquier comando que no borre
    if plan and plan.get("aprobado"):
        return any((t.get("verificar") or "").strip() == comando.strip() for t in plan.get("tareas", []))
    return False


# ---------------------------------------------------------------- para el orquestador (delegados)
def _f(nombre, desc, props, req):
    return {"type": "function", "function": {"name": nombre, "description": desc,
                                             "parameters": {"type": "object", "properties": props, "required": req}}}


S = {"type": "string"}
ESQUEMAS_DELEGADO = [
    _f("contexto_proyecto", "Resumen del proyecto: archivos, notas (NOTAS-IA.md/README) y git status. Usalo primero.",
       {"ruta": S}, []),
    _f("listar_archivos", "Lista archivos y carpetas.", {"ruta": S, "profundidad": {"type": "integer"}}, []),
    _f("leer_archivo", "Lee un archivo con numeros de linea.",
       {"ruta": S, "desde_linea": {"type": "integer"}, "cantidad_lineas": {"type": "integer"}}, ["ruta"]),
    _f("leer_varios", "Lee hasta 8 archivos de una vez (rutas separadas por ;).", {"rutas": S}, ["rutas"]),
    _f("buscar_texto", "Busca texto o regex en archivos (como grep).",
       {"patron": S, "ruta": S, "archivos": {"type": "string", "description": "ej *.gd;*.py"}}, ["patron"]),
    _f("editar_archivo", "Reemplaza un texto exacto por otro en un archivo. Lee antes y copia 'buscar' tal cual, sin los "
       "numeros de linea; 2 a 10 lineas, unico en el archivo.",
       {"ruta": S, "buscar": S, "reemplazar": S, "todas": {"type": "boolean"}}, ["ruta", "buscar", "reemplazar"]),
    _f("escribir_archivo", "Crea un archivo NUEVO (no reemplaza existentes).", {"ruta": S, "contenido": S}, ["ruta", "contenido"]),
    _f("deshacer_cambio", "Devuelve un archivo a como estaba antes de tu ultima edicion (cada edicion deja un respaldo). "
       "Usalo si un cambio tuyo lo rompio, en vez de arreglarlo de memoria.", {"ruta": S}, ["ruta"]),
    _f("ver_skill", "Lee una guia (skill) con reglas y trucos para una tecnologia. Sin nombre: lista las disponibles.",
       {"nombre": S}, []),
    _f("leer_pagina_web", "Lee una pagina de documentacion.", {"url": S}, ["url"]),
    _f("doc_godot", "Documentacion oficial OFFLINE de Godot (la version instalada). 'Clase' (ej CharacterBody3D) da "
       "propiedades/metodos/senales; 'Clase.miembro' da el detalle; una palabra busca coincidencias. Usala antes de "
       "usar una API de la que no estes seguro.", {"consulta": S}, ["consulta"]),
    _f("git_guardar", "Guarda una version del proyecto con git (commit de todo lo cambiado; si no hay git lo inicia). "
       "Hazlo al terminar algo que funciona, con un mensaje corto de que cambiaste.", {"ruta_proyecto": S, "mensaje": S},
       ["mensaje"]),
    _f("git_historial", "Historial de versiones del proyecto (git log) y lo que falta guardar. Con 'archivo' solo las "
       "versiones de ese archivo.", {"ruta_proyecto": S, "cantidad": {"type": "integer"}, "archivo": S}, []),
    _f("git_ver_version", "Muestra que cambio en una version (diff) o, con 'archivo', como era ese archivo en esa version.",
       {"ruta_proyecto": S, "version": S, "archivo": S}, ["version"]),
    _f("git_restaurar", "Devuelve UN archivo a como estaba en una version anterior (si un cambio lo rompio). Respalda el "
       "actual antes.", {"ruta_proyecto": S, "archivo": S, "version": S}, ["archivo", "version"]),
    _f("agregar_nota", "Agrega una o mas lineas a NOTAS-IA.md del proyecto (decisiones, estructura, como compilar). "
       "Es la memoria que leen las proximas tareas.", {"ruta_proyecto": S, "texto": S}, ["texto"]),
]
ESQUEMA_VERIFICAR = _f("ejecutar_verificacion", "Ejecuta un comando de REVISION (compilar, tests, godot --headless --quit, "
                       "py_compile, git status/diff) para comprobar tu trabajo. Solo se permiten comandos que no cambian nada "
                       "o los de verificacion del plan aprobado.", {"comando": S}, ["comando"])


def despachar(esp: Espacio, nombre: str, args: dict, plan: dict | None = None, carpeta: str = ".") -> str:
    a = args or {}
    try:
        if nombre == "agregar_nota":
            return esp.agregar_nota(a.get("ruta_proyecto") or carpeta, a.get("texto", ""))
        if nombre == "ejecutar_verificacion":
            c = str(a.get("comando", ""))
            if not comando_verificacion_ok(esp, plan, c):
                return ("No permitido: solo comandos de revision (compilar, tests, godot --headless --quit, git status/diff) "
                        "o los de verificacion del plan. Pide al usuario lo demas.")
            return esp.ejecutar(c, carpeta)
        if nombre == "contexto_proyecto":
            return esp.contexto_proyecto(a.get("ruta", "."))
        if nombre == "git_guardar":
            return esp.git_guardar(a.get("ruta_proyecto") or carpeta, a.get("mensaje", ""))
        if nombre == "git_historial":
            return esp.git_historial(a.get("ruta_proyecto") or carpeta, a.get("cantidad", 15), a.get("archivo", ""))
        if nombre == "git_ver_version":
            return esp.git_ver_version(a.get("ruta_proyecto") or carpeta, a.get("version", ""), a.get("archivo", ""))
        if nombre == "git_restaurar":
            return esp.git_restaurar(a.get("ruta_proyecto") or carpeta, a.get("archivo", ""), a.get("version", ""))
        if nombre == "listar_archivos":
            return esp.listar(a.get("ruta", "."), a.get("profundidad", 2))
        if nombre == "leer_archivo":
            return esp.leer(a.get("ruta", ""), a.get("desde_linea", 1), a.get("cantidad_lineas", 400))
        if nombre == "leer_varios":
            return esp.leer_varios(a.get("rutas", ""))
        if nombre == "buscar_texto":
            return esp.buscar(a.get("patron", ""), a.get("ruta", "."), a.get("archivos", "*"))
        if nombre == "editar_archivo":
            return esp.editar(a.get("ruta", ""), a.get("buscar", ""), a.get("reemplazar", ""), bool(a.get("todas")))
        if nombre == "escribir_archivo":
            return esp.escribir(a.get("ruta", ""), a.get("contenido", ""), sobrescribir=False)
        if nombre == "deshacer_cambio":
            return esp.deshacer(a.get("ruta", ""))
        if nombre == "ver_skill":
            return esp.ver_skill(a.get("nombre", ""))
        if nombre == "leer_pagina_web":
            return esp.leer_web(a.get("url", ""))
        if nombre == "doc_godot":
            return esp.doc_godot(a.get("consulta", ""))
    except Exception as e:
        return f"Error en {nombre}: {e}"
    return f"No existe la herramienta {nombre}."
