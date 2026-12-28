"""Parte de orquestador.py: herramienta "escritorio" del chat propio (abrir y cerrar programas, volumen, musica,
bloquear la pantalla). La usa sobre todo el control por voz (servicios/oido.py), pero sirve en cualquier chat.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.
Se engancha envolviendo esquemas_chat, _grupo_de y ejecutar_herramienta_chat (parte 15), como la parte 12 con al_iniciar.

COSMIC es Wayland: xdotool no sirve. Escribir y apretar teclas va con ydotool 0.1.8 (apt; escribe directo en
/dev/uinput, que el usuario ya puede usar por ACL: sin ydotoold). Teclea como teclado "us": las letras con tilde, la n
con tilde y los signos de apertura salen con la tecla Compose (Ctrl derecho, compose:rctrl en la config de COSMIC)."""
import configparser

GRUPOS_CHAT["escritorio"] = "Controlar el PC: abrir/cerrar programas, escribir, teclas, volumen, musica, bloquear"
PISTAS_HERRAMIENTAS["escritorio"] = (
    r"\b(abr[ei]\w*|cierra\w*|cerrar|lanza\w*|volumen|s[uú]bele|b[aá]jale|sube|baja|silencia\w*|mute|pausa\w*|"
    r"reanuda\w*|siguiente|anterior|canci[oó]n|m[uú]sica|spotify|bloquea\w*|suspend\w*|aplicaci[oó]n\w*|apps?|"
    r"programas?|navegador|firefox|ventana|escrib\w*|tecl\w*|aprieta|presiona|pega\w*|copia\w*|pesta[nñ]a)\b")
ESQ_ACTIVAR["function"]["description"] = ESQ_ACTIVAR["function"]["description"].replace(
    "medios (", "escritorio (abrir/cerrar programas, volumen, musica), medios (")

ESQ_ESCRITORIO = [
    _esq("escritorio", f"Controla el escritorio del PC ({'Windows' if WINDOWS else 'Pop!_OS COSMIC'}). Acciones:\n"
         "apps (lista los programas instalados) | abrir (que=nombre del programa, una url o una carpeta) | "
         "cerrar (que=nombre del programa; pide confirmacion) | volumen (nivel=0-150, o cambio=+10/-10, o silenciar=true/false) | "
         "musica (orden=play, pausa, siguiente, anterior, detener; lo que este sonando: Spotify, el navegador...) | "
         "escribir (texto=lo que se escribe donde este el cursor; enter=true para mandarlo, pide confirmacion) | "
         "teclas (teclas=combinacion como ctrl+t, alt+tab, alt+F4, ctrl+shift+t, super, F11, esc; varias separadas por espacio) | "
         "escribir y teclas SOLO cuando el usuario pida escribir o apretar algo: nunca para averiguar o probar cosas | "
         "bloquear (bloquea la pantalla) | suspender (pide confirmacion).",
         {"accion": {"type": "string", "enum": ["apps", "abrir", "cerrar", "escribir", "teclas", "volumen", "musica", "bloquear",
                                              "suspender"]},
          "que": _S, "nivel": {"type": "integer"}, "cambio": _S, "silenciar": {"type": "boolean"}, "orden": _S,
          "texto": _S, "enter": {"type": "boolean"}, "teclas": _S},
         ["accion"]),
]
CARPETAS_APPS = [Path("/usr/share/applications"), Path.home() / ".local/share/applications",
                 Path("/var/lib/flatpak/exports/share/applications"),
                 Path.home() / ".local/share/flatpak/exports/share/applications"]
# nunca se cierran (el escritorio, el propio Klem, servicios del sistema)
NO_CERRAR = re.compile(r"^(cosmic|systemd|pipewire|wireplumber|dbus|xwayland|gnome-keyring|python|llama|klem|bash|sh|"
                       r"ssh|sudo|pkexec|login|Xwayland|polkit)", re.I)
if WINDOWS:
    NO_CERRAR = re.compile(r"^(explorer|pythonw?|llama|klem|cmd|conhost|powershell|pwsh|windowsterminal|svchost|csrss|dwm|"
                           r"winlogon|services|lsass|sihost|ctfmon|textinputhost|applicationframehost|searchhost|"
                           r"startmenuexperiencehost|shellexperiencehost|systemsettings|taskmgr|securityhealth\w*)$", re.I)
# en Windows "abrir" uno de estos archivos es correrlo: eso va por ejecutar_comando, que pide permiso
EJECUTABLES = {".exe", ".bat", ".cmd", ".com", ".msi", ".msix", ".ps1", ".vbs", ".js", ".jse", ".wsf", ".hta", ".scr", ".lnk",
               ".url", ".reg", ".py", ".pyw", ".jar", ".cpl", ".msc", ".appinstaller"}
ORDENES_MUSICA = {"play": "play", "reanudar": "play", "pausa": "pause", "pausar": "pause", "detener": "stop",
                  "stop": "stop", "siguiente": "next", "anterior": "previous", "alternar": "play-pause"}


# letras que el teclado "us" no tiene: Compose (Ctrl derecho) + estas dos teclas
COMPOSE = {"á": "'a", "é": "'e", "í": "'i", "ó": "'o", "ú": "'u", "Á": "'A", "É": "'E", "Í": "'I", "Ó": "'O", "Ú": "'U",
           "ñ": "~n", "Ñ": "~N", "ü": '"u', "Ü": '"U', "¿": "??", "¡": "!!", "°": "oo", "€": "=e"}
RX_ENTER = re.compile(r"(^|\+)(enter|return|kpenter)$", re.I)
# combinaciones que cierran o salen de algo (27-10: para "averiguar la hora" el modelo apreto super, esc y alt+F4 solo)
RX_CIERRA = re.compile(r"^(alt\+f4|(ctrl\+)?(shift\+)?ctrl\+(w|q)|ctrl\+(shift\+)?(w|q)|super\+(q|shift\+q)|"
                       r"ctrl\+alt\+(delete|backspace))$", re.I)


def _sin_tildes(t: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def apps_instaladas() -> list[dict]:
    """Programas con ventana (.desktop visibles, o el menu Inicio): [{id, nombre, generico, exec}]."""
    if WINDOWS:
        return escritorio_win.apps_instaladas()
    vistos, salida = set(), []
    for carpeta in CARPETAS_APPS:
        for f in sorted(carpeta.glob("*.desktop")) if carpeta.is_dir() else []:
            if f.name in vistos:
                continue
            cp = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                cp.read(f, encoding="utf-8")
                e = cp["Desktop Entry"]
            except (configparser.Error, KeyError, UnicodeDecodeError):
                continue
            if e.get("NoDisplay", "").lower() == "true" or e.get("Hidden", "").lower() == "true" or e.get("Type") != "Application":
                continue
            vistos.add(f.name)
            nombre = e.get("Name[es]") or e.get("Name") or f.stem
            salida.append({"id": f.stem, "nombre": nombre, "generico": e.get("GenericName[es]") or e.get("GenericName") or "",
                           "exec": (e.get("Exec") or "").split()[0:1]})
    return salida


def buscar_app(que: str, apps: list[dict]) -> dict | None:
    """La app que mejor calza con lo dicho ("el navegador", "firefox", "archivos", "steam")."""
    q = _sin_tildes(que).strip()
    q = re.sub(r"^(el|la|los|las|un|una|mi)\s+", "", q)
    if not q:
        return None
    mejor, puntos = None, 0
    for a in apps:
        nombre, gen = _sin_tildes(a["nombre"]), _sin_tildes(a["generico"])
        ident = nombre if WINDOWS else _sin_tildes(a["id"].split(".")[-1])
        p = (100 if q in (nombre, ident) else 80 if nombre.startswith(q) or ident.startswith(q) else
             60 if q in nombre or q in ident else 40 if q in gen else 0)
        if p > puntos:
            mejor, puntos = a, p
    return mejor


def entorno_grafico() -> dict:
    """El entorno de la sesion grafica (el servicio del orquestador arranca sin WAYLAND_DISPLAY ni DISPLAY)."""
    env = dict(os.environ)
    if WINDOWS:
        return env
    try:
        out = subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True, text=True, timeout=5).stdout
        for linea in out.splitlines():
            k, _, v = linea.partition("=")
            if k in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "DBUS_SESSION_BUS_ADDRESS",
                     "XAUTHORITY") and k not in env:
                env[k] = v
    except (OSError, subprocess.SubprocessError):
        pass
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path=/run/user/{os.getuid()}/bus")
    return env


def _correr(cmd: list) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=10, env=entorno_grafico())
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)


def _lanzar(destino: str, env: dict) -> None:
    """Abre una url, un archivo o una carpeta con su programa de siempre."""
    if WINDOWS:
        plataforma.abrir(destino)
    else:
        _abrir_aparte(["xdg-open", destino], env)


def _abrir(que: str) -> str:
    env = entorno_grafico()
    if not hay_escritorio(env):
        return "No hay sesion grafica abierta en el PC."
    if re.match(r"^(https?://|www\.)", que) or re.match(r"^[\w-]+\.(com|cl|org|net|io|ai|tv)(/|$)", que):
        url = que if que.startswith("http") else "https://" + que
        _lanzar(url, env)
        return f"Abri {url} en el navegador."
    ruta = Path(que).expanduser()
    if (que.startswith(("/", "~")) or WINDOWS and ruta.is_absolute()) and ruta.exists():
        if WINDOWS and ruta.is_file() and ruta.suffix.lower() in EJECUTABLES:
            return f"{ruta.name} es un programa: abrirlo es ejecutarlo. Usa ejecutar_comando, que pide permiso."
        _lanzar(str(ruta), env)
        return f"Abri {ruta}."
    app = buscar_app(que, apps_instaladas())
    if not app:
        return f"No encontre un programa que se llame '{que}'. Usa accion=apps para ver la lista."
    if WINDOWS:
        plataforma.abrir(app["id"])
    else:
        _abrir_aparte(["gtk-launch", app["id"]], env)
    return f"Abri {app['nombre']}."


def _cerrables(que: str) -> list[tuple[int, str]]:
    """(pid, nombre) de los procesos principales del usuario que calzan con 'que' (por la app o el nombre del proceso)."""
    if WINDOWS:
        return escritorio_win.cerrables(que, NO_CERRAR, _sin_tildes)
    q = _sin_tildes(que).strip()
    app = buscar_app(que, apps_instaladas())
    nombres = {q}
    if app and app["exec"]:
        nombres.add(Path(app["exec"][0]).name.lower())
    salida, uid = [], os.getuid()
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            if d.stat().st_uid != uid:
                continue
            comm = (d / "comm").read_text().strip()
            padre = int((d / "stat").read_text().rsplit(")", 1)[1].split()[1])
            comm_padre = Path(f"/proc/{padre}/comm").read_text().strip() if padre > 1 else ""
        except (OSError, ValueError, IndexError):
            continue
        if NO_CERRAR.match(comm) or comm_padre == comm:          # solo el proceso principal (no cada pestaña)
            continue
        if any(n and (comm.lower() == n[:15] or comm.lower().startswith(n[:15])) for n in nombres):
            salida.append((int(d.name), comm))
    return salida


async def _cerrar(ctx, que: str) -> str:
    procesos = await asyncio.to_thread(_cerrables, que)
    if not procesos:
        return f"No hay ningun programa abierto que se llame '{que}'."
    nombres = sorted({n for _, n in procesos})
    if not await ctx.pedir_permiso("Cerrar programa", f"Cerrar {', '.join(nombres)}"):
        return "El usuario no quiso cerrarlo."
    for pid, _ in procesos:
        await asyncio.to_thread(plataforma.cerrar_programa, pid)   # como cerrar la ventana: guarda lo que pueda
    if WINDOWS:
        await asyncio.sleep(2)
        if await asyncio.to_thread(_cerrables, que):
            return f"Le pedi a {', '.join(nombres)} que se cierre, pero sigue abierto (quiza pregunta si guardar)."
    return f"Cerre {', '.join(nombres)}."


def _volumen(a: dict) -> str:
    if WINDOWS:
        m = re.match(r"^\s*([+-])?\s*(\d+)", str(a.get("cambio") or ""))
        try:
            nivel, mudo = escritorio_win.volumen(int(a["nivel"]) if a.get("nivel") is not None else None,
                                                 int((m.group(1) or "+") + m.group(2)) if m else None, a.get("silenciar"))
        except (OSError, ValueError) as e:
            return f"No pude cambiar el volumen: {e}"
        return f"Volumen: {nivel}%" + (" (silenciado)" if mudo else "")
    sink = "@DEFAULT_AUDIO_SINK@"
    if a.get("silenciar") is not None:
        _correr(["wpctl", "set-mute", sink, "1" if a["silenciar"] else "0"])
    if a.get("nivel") is not None:
        _correr(["wpctl", "set-volume", sink, f"{max(0, min(150, int(a['nivel'])))}%"])
    elif a.get("cambio"):
        m = re.match(r"^\s*([+-])?\s*(\d+)", str(a["cambio"]))
        if m:
            _correr(["wpctl", "set-volume", "-l", "1.5", sink, f"{m.group(2)}%{m.group(1) or '+'}"])
    cod, out = _correr(["wpctl", "get-volume", sink])
    m = re.search(r"([\d.]+)", out)
    if cod or not m:
        return f"No pude leer el volumen: {out[:200]}"
    return f"Volumen: {round(float(m.group(1)) * 100)}%" + (" (silenciado)" if "MUTED" in out else "")


def _musica(orden: str) -> str:
    o = ORDENES_MUSICA.get(_sin_tildes(orden).strip(), "play-pause")
    if WINDOWS:                                  # las teclas multimedia: play y pausa son la misma
        return escritorio_win.teclas(o if o in ("next", "previous", "stop") else "play-pause") or f"Hecho ({o})."
    cod, out = _correr(["playerctl", o])
    if cod:
        return "No hay nada reproduciendo musica o video ahora." if "No players" in out else f"playerctl: {out[:200]}"
    _, info = _correr(["playerctl", "metadata", "--format", "{{artist}} - {{title}} ({{status}})"])
    return f"Hecho ({o}). {info[:200]}".strip()


def _ydotool(*args: str) -> str:
    if not shutil.which("ydotool"):
        return "Falta ydotool (sudo apt install ydotool)."
    cod, out = _correr(["ydotool", *args])
    out = "\n".join(l for l in out.splitlines() if "ydotoold backend unavailable" not in l)
    return f"ydotool fallo: {out[:200]}" if cod else ""


def _escribir(texto: str) -> str:
    """Escribe por tramos: lo ASCII de una vez y cada letra especial con Compose. Los saltos de linea pasan a espacios
    (escribirlos seria apretar Enter sin confirmar) y un guion inicial va como tecla (ydotool lo leeria como opcion)."""
    texto = re.sub(r"[\r\n\t]+", " ", texto)
    if WINDOWS:
        return escritorio_win.escribir(texto)
    tramo = ""
    for c in texto + "\0":
        if c != "\0" and c.isascii() and c.isprintable():
            tramo += c
            continue
        if tramo.startswith("-"):
            if err := _ydotool("key", "minus"):
                return err
            tramo = tramo[1:]
        if tramo:
            if err := _ydotool("type", "--key-delay", "8", tramo):
                return err
            tramo = ""
        if c in COMPOSE:
            if (err := _ydotool("key", "--delay", "20", "rightctrl")) or (err := _ydotool("type", "--delay", "20", COMPOSE[c])):
                return err
    return ""


def _teclas(teclas: str) -> str:
    if WINDOWS:
        return escritorio_win.teclas(teclas)
    for combo in teclas.split():
        if err := _ydotool("key", "--delay", "60", combo):
            return err
    return ""


async def herramienta_escritorio(ctx, a: dict) -> str:
    accion = str(a.get("accion") or "")
    que = str(a.get("que") or "").strip()
    if accion == "apps":
        apps = await asyncio.to_thread(apps_instaladas)
        return "Programas instalados: " + ", ".join(sorted({x["nombre"] for x in apps}, key=str.lower))
    if accion in ("abrir", "cerrar") and not que:
        return "Falta 'que' (el programa, la url o la carpeta)."
    if accion == "abrir":
        return await asyncio.to_thread(_abrir, que)
    if accion == "cerrar":
        return await _cerrar(ctx, que)
    if accion in ("escribir", "teclas"):
        texto, teclas = str(a.get("texto") or ""), str(a.get("teclas") or "").strip()
        if accion == "escribir" and not texto or accion == "teclas" and not teclas:
            return "Falta 'texto'." if accion == "escribir" else "Falta 'teclas'."
        enter = (accion == "escribir" and bool(a.get("enter"))) or any(RX_ENTER.search(t) for t in teclas.split())
        if enter and not ctx.automatico() and not await ctx.pedir_permiso(
                "Apretar Enter", f"Mandar con Enter{': ' + texto[:200] if texto else ' (' + teclas + ')'}"):
            return "El usuario no quiso apretar Enter (en una terminal eso ejecuta lo escrito). Lo escrito quedo sin mandar."
        cierra = [t for t in teclas.split() if RX_CIERRA.match(t)]
        if cierra and not await ctx.pedir_permiso("Cerrar ventana", f"Apretar {' '.join(cierra)} (cierra lo que este al frente)"):
            return "El usuario no quiso cerrar nada. No aprietes teclas para averiguar cosas: preguntale o usa otra herramienta."
        err = await asyncio.to_thread(_escribir, texto) if accion == "escribir" else await asyncio.to_thread(_teclas, teclas)
        if not err and accion == "escribir" and a.get("enter"):
            err = await asyncio.to_thread(_teclas, "enter")
        return err or ("Escrito." if accion == "escribir" else f"Apretado: {teclas}.")
    if accion == "volumen":
        return await asyncio.to_thread(_volumen, a)
    if accion == "musica":
        return await asyncio.to_thread(_musica, str(a.get("orden") or ""))
    if accion == "bloquear" and WINDOWS:
        return "Pantalla bloqueada." if escritorio_win.bloquear() else "No pude bloquear la pantalla."
    if accion == "bloquear":
        cod, out = await asyncio.to_thread(_correr, ["loginctl", "lock-session"])
        return "Pantalla bloqueada." if not cod else f"No pude bloquear: {out[:200]}"
    if accion == "suspender":
        if not await ctx.pedir_permiso("Suspender el PC", "Suspender el PC ahora"):
            return "El usuario no quiso suspenderlo."
        if WINDOWS:
            return "Suspendiendo." if await asyncio.to_thread(escritorio_win.suspender) else "No pude suspender el PC."
        cod, out = await asyncio.to_thread(_correr, ["systemctl", "suspend"])
        return "Suspendiendo." if not cod else f"No pude suspender: {out[:200]}"
    return f"Accion desconocida: {accion}"


_esquemas_chat_sin_escritorio = esquemas_chat
_grupo_de_sin_escritorio = _grupo_de
_ejecutar_herramienta_sin_escritorio = ejecutar_herramienta_chat


def esquemas_chat(chat: dict) -> list:                # noqa: F811
    esq = _esquemas_chat_sin_escritorio(chat)
    return esq + ESQ_ESCRITORIO if "escritorio" in set(chat.get("herramientas") or []) else esq


def _grupo_de(nombre: str) -> str:                    # noqa: F811
    return "escritorio" if nombre == "escritorio" else _grupo_de_sin_escritorio(nombre)


async def ejecutar_herramienta_chat(ctx, nombre: str, a: dict) -> tuple[str, list]:    # noqa: F811
    if nombre == "escritorio" and "escritorio" in set(ctx.chat.get("herramientas") or []):
        return await herramienta_escritorio(ctx, a), []
    return await _ejecutar_herramienta_sin_escritorio(ctx, nombre, a)


# ---------------------------------------------------------------- control por voz (servicio klem-oido) desde la app
def oido_activo() -> bool:
    if WINDOWS:
        p = servicios.get("oido")
        return bool(p and p.poll() is None)
    try:
        return subprocess.run(["systemctl", "--user", "is-active", "--quiet", "klem-oido"], timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _oido_windows(encender: bool) -> str:
    """Sin systemd: es un hijo mas del orquestador, y "oidoAuto" en orquestador.json lo vuelve a abrir al arrancar."""
    datos = carpeta_ia("oidoDir", "oido")
    py = python_servicio("oido", datos)
    if not py.exists():
        return f"no instalado ({plataforma.instalador('oido', True)})"
    guardar_config({"oidoAuto": encender})
    if not encender:
        matar_arbol(servicios.pop("oido", None))
        return "apagado"
    if oido_activo():
        return "escuchando"
    if not puerto_abierto(PUERTO_HABLA):
        iniciar_servicio("habla")
    datos.mkdir(parents=True, exist_ok=True)
    servicios["oido"] = popen_hijo(
        [str(py), str(KLEM / "servicios" / "oido.py")], cwd=str(KLEM),
        env=dict(os.environ, OIDO_DATOS=str(datos), KLEM_URL=f"http://127.0.0.1:{PUERTO}", PYTHONUNBUFFERED="1"),
        stdout=open(LOGDIR / "oido.log", "w", encoding="utf-8", errors="replace"), stderr=subprocess.STDOUT)
    return "escuchando"


if WINDOWS:
    _al_iniciar_sin_oido = al_iniciar

    async def al_iniciar():                        # noqa: F811  (en Linux lo abre systemd)
        await _al_iniciar_sin_oido()
        if leer_config().get("oidoAuto"):
            gestor.evento("oido: " + await asyncio.to_thread(oido_poner, True))


def oido_poner(encender: bool) -> str:
    """Enciende o apaga el control por voz y lo deja asi al reiniciar (enable/disable). Necesita habla (Whisper+Kokoro)."""
    if WINDOWS:
        return _oido_windows(encender)
    if not (Path.home() / ".config/systemd/user/klem-oido.service").exists():
        return f"no instalado ({plataforma.instalador('oido', True)})"
    if encender and not puerto_abierto(PUERTO_HABLA):
        iniciar_servicio("habla")
    p = subprocess.run(["systemctl", "--user", "enable" if encender else "disable", "--now", "klem-oido"],
                       capture_output=True, text=True, timeout=20)
    return ("escuchando" if encender else "apagado") if p.returncode == 0 else f"error: {p.stderr.strip()[:200]}"


_iniciar_servicio_sin_oido = iniciar_servicio
_detener_servicio_sin_oido = detener_servicio


def iniciar_servicio(nombre: str) -> str:            # noqa: F811
    return oido_poner(True) if nombre == "oido" else _iniciar_servicio_sin_oido(nombre)


def detener_servicio(nombre: str) -> str:            # noqa: F811
    return oido_poner(False) if nombre == "oido" else _detener_servicio_sin_oido(nombre)


# ---------------------------------------------------------------- ajustes del control por voz (la app los cambia)
# Viven en ~/.config/klem/oido.json, o %APPDATA%\\Klem\\oido.json (junto al id del chat "Voz"); oido.py los relee antes de cada respuesta.
OIDO_CONF = plataforma.carpeta_config() / "oido.json"
OIDO_DEFECTO = {"motor": "qwen", "vozQwen": "Serena", "vozKokoro": "ef_dora"}
FRASE_PRUEBA = "Hola, soy Klem. Así sueno cuando te respondo por voz."


def oido_ajustes() -> dict:
    return {**OIDO_DEFECTO, **leer_json(OIDO_CONF, {})}


async def _voces_kokoro() -> list:
    try:
        async with httpx.AsyncClient(timeout=10) as cli:
            voces = [v["id"] for v in (await cli.get(f"http://127.0.0.1:{PUERTO_HABLA}/v1/audio/voices")).json()["voices"]]
    except Exception:
        voces = ["ef_dora", "em_alex", "em_santa"]
    return sorted(voces, key=lambda v: (not v.startswith(("ef_", "em_")), v))     # las de espanol primero


@app.get("/api/oido")
async def api_oido():
    aj = oido_ajustes()
    chat = chat_leer(aj.get("chat", "")) if aj.get("chat") else None
    propias = sorted(f.stem for f in (voz_dir() / "voces").glob("*") if f.suffix.lower() in EXT_AUDIO and "@" not in f.stem)
    return {"activo": await asyncio.to_thread(oido_activo), "motor": aj["motor"], "vozQwen": aj["vozQwen"],
            "vozKokoro": aj["vozKokoro"], "modelo": (chat or {}).get("modelo", "rapido"), "chat": aj.get("chat", ""),
            "vocesQwen": {"predefinidas": VOCES_PREDEFINIDAS, "clonadas": propias},
            "vocesKokoro": await _voces_kokoro(), "rapido": leer_config().get("roles", {}).get("rapido", ""),
            "pausaFin": aj.get("pausaFin", 1.2), "seguirEscuchando": aj.get("seguirEscuchando", 8),
            "vocabulario": aj.get("vocabulario", ""), "interrumpir": aj.get("interrumpir", True)}


@app.post("/api/oido")
async def api_oido_cambiar(request: Request):
    d = await request.json()
    aj = leer_json(OIDO_CONF, {})
    for k in ("motor", "vozQwen", "vozKokoro"):
        if isinstance(d.get(k), str) and d[k].strip():
            aj[k] = re.sub(r"[^\w@\-]", "", d[k])[:40]
    if aj.get("motor") not in ("qwen", "kokoro"):
        aj["motor"] = "qwen"
    # oido.py relee el archivo en cada frase: no hay que reiniciarlo
    for k, minimo, maximo in (("pausaFin", 0.6, 3.0), ("seguirEscuchando", 0, 30)):
        if isinstance(d.get(k), (int, float)):
            aj[k] = max(minimo, min(maximo, float(d[k])))
    if isinstance(d.get("interrumpir"), bool):
        aj["interrumpir"] = d["interrumpir"]
    if isinstance(d.get("vocabulario"), str):
        aj["vocabulario"] = re.sub(r"[\r\n]+", ", ", d["vocabulario"]).strip()[:600]
    OIDO_CONF.parent.mkdir(parents=True, exist_ok=True)
    escribir_json(OIDO_CONF, aj)
    if isinstance(d.get("modelo"), str) and d["modelo"].strip() and aj.get("chat"):
        chat_cambiar(aj["chat"], {"modelo": d["modelo"].strip()})
    return await api_oido()


@app.post("/api/oido/probar")
async def api_oido_probar(request: Request):
    """Una frase con la voz elegida, para escucharla en la app (no usa el microfono ni el chat)."""
    d = await request.json()
    aj = {**oido_ajustes(), **{k: v for k, v in d.items() if k in ("motor", "vozQwen", "vozKokoro") and v}}
    async with httpx.AsyncClient(timeout=180) as cli:
        if aj["motor"] == "qwen":
            m = gestor.modelo
            if modo_estado.get("modo") == "juego" or (m and m["id"] != leer_config().get("roles", {}).get("rapido")):
                return JSONResponse({"error": "Qwen3-TTS solo cabe junto al modelo rapido: carga el rol rapido (o "
                                              "descarga el modelo) para probarla. En uso, Klem habla con Kokoro."}, status_code=409)
            if not puerto_abierto(PUERTO_VOZ):
                await asyncio.to_thread(iniciar_servicio, "voz")
                for _ in range(60):
                    if puerto_abierto(PUERTO_VOZ):
                        break
                    await asyncio.sleep(1)
            r = await cli.post(f"http://127.0.0.1:{PUERTO_VOZ}/tts", json={"texto": FRASE_PRUEBA, "voz": aj["vozQwen"],
                                                                         "idioma": "es", "tamano": "0.6B"})
            if r.status_code != 200:
                return JSONResponse({"error": f"Qwen3-TTS: {r.text[:200]}"}, status_code=502)
            nombre = r.json()["archivo"]
            ruta = voz_dir() / "salidas" / nombre
            datos = ruta.read_bytes()
            ruta.unlink(missing_ok=True)                        # no llenar la galeria con pruebas
            return Response(datos, media_type="audio/wav")
        if not puerto_abierto(PUERTO_HABLA):
            await asyncio.to_thread(iniciar_servicio, "habla")
        r = await cli.post(f"http://127.0.0.1:{PUERTO_HABLA}/v1/audio/speech",
                           json={"input": FRASE_PRUEBA, "voice": aj["vozKokoro"], "response_format": "wav"})
        return Response(r.content, media_type="audio/wav", status_code=r.status_code)
