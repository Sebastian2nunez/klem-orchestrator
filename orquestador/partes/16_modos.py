"""Parte de orquestador.py: modo IA (cerrar programas pesados y poner el PC en rendimiento) y modo juego (dejarle
toda la tarjeta a un juego: nada vuelve a cargar hasta salir del modo).

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.
asegurar() (parte 02) e iniciar_servicio() (parte 09) miran modo_estado para no cargar nada en modo juego."""

modo_estado = {"modo": "normal", "cerrados": [], "liberado": 0}
NOMBRES_PROCESO = {"discord": "Discord", "steam": "steam", "spotify": "spotify"}     # nombre real del proceso
CERRAR_POR_DEFECTO = ["discord", "steam", "spotify"]
PROTEGIDOS = {"brave", "brave-browser", "chrome", "chromium", "firefox", "msedge", "microsoft-edge"}
SERVICIOS_MODO_JUEGO = ("comfyui", "voz", "habla", "freevideo", "loralab")          # los que usan la tarjeta
_RESTAURAR: dict = {}      # lo que hay que devolver al salir del modo (no se muestra en la API: trae entornos)


def _procesos_de(nombre: str) -> list[tuple[int, list[str]]]:
    """(pid, argv) de los procesos del usuario cuyo nombre es exactamente `nombre`."""
    if WINDOWS:                              # solo el principal, con la ruta del programa
        return [(pid, [ruta]) for pid in escritorio_win.principales(nombre) if (ruta := plataforma.ruta_proceso(pid))]
    salida, uid = [], os.getuid()
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            if d.stat().st_uid != uid or (d / "comm").read_text().strip() != nombre[:15]:
                continue
            argv = [a for a in (d / "cmdline").read_bytes().decode(errors="replace").split("\0") if a]
            salida.append((int(d.name), argv))
        except OSError:
            continue
    return salida


def _entorno_de(pid: int) -> dict:
    if WINDOWS:
        return {}                            # hay un solo escritorio: no hace falta copiarlo
    try:
        crudo = Path(f"/proc/{pid}/environ").read_bytes().decode(errors="replace")
        return dict(l.split("=", 1) for l in crudo.split("\0") if "=" in l)
    except OSError:
        return {}


def _abrir_aparte(cmd: list, env: dict) -> None:
    """Abre un programa que NO debe morir si se reinicia el servicio del orquestador (systemd mata todo lo que
    cuelga de el), con el entorno grafico que tenia el programa original (DISPLAY, etc.)."""
    if WINDOWS:
        popen_libre(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    visibles = {k: v for k, v in env.items()
                if k in ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")}
    plano = dict(env={**os.environ, **env} if env else None, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                 stderr=subprocess.DEVNULL, start_new_session=True)
    if shutil.which("systemd-run"):
        p = subprocess.Popen(["systemd-run", "--user", "--scope", "--quiet",
                              *[f"--setenv={k}={v}" for k, v in visibles.items()], "--", *cmd], **plano)
        try:
            p.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            return                    # sigue corriendo dentro de su propio scope: listo
        if p.returncode == 0:
            return
        # systemd-run fallo (por ejemplo sin bus de usuario): se abre directo, sin scope
    subprocess.Popen(cmd, **plano)


def _entorno_dbus() -> dict:
    env = dict(os.environ)
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path=/run/user/{os.getuid()}/bus")
    return env


def _xfce_compositor(poner: bool | None = None) -> bool | None:
    """Sin argumento: dice si el compositor de Xfce esta activo (None si no hay Xfce). Con argumento: lo cambia."""
    if not shutil.which("xfconf-query"):
        return None
    base = ["xfconf-query", "-c", "xfwm4", "-p", "/general/use_compositing"]
    try:
        if poner is None:
            r = subprocess.run(base, capture_output=True, text=True, timeout=5, env=_entorno_dbus())
            if r.returncode != 0:
                return True                  # sin valor guardado: Xfce lo trae activo
            return r.stdout.strip() != "false"
        r = subprocess.run(base + ["--create", "-t", "bool", "-s", "true" if poner else "false"],
                           capture_output=True, timeout=5, env=_entorno_dbus())
        return poner if r.returncode == 0 else None
    except Exception:
        return None


_S76_PERFIL = {"power-saver": "battery"}      # nombres de power-profiles-daemon -> system76-power


def _perfil_s76(poner: str | None = None) -> str | None:
    """Lo mismo con system76-power (Pop!_OS). Al cambiar puede salir con error por cosas que no aplican (el ahorro
    de los discos SATA) aunque el perfil si cambio: por eso se vuelve a leer en vez de mirar el codigo de salida."""
    try:
        if poner is not None:
            subprocess.run(["system76-power", "profile", _S76_PERFIL.get(poner, poner)], capture_output=True, timeout=10)
        r = subprocess.run(["system76-power", "profile"], capture_output=True, text=True, timeout=5)
        m = re.search(r"Power Profile:\s*(\w+)", r.stdout)
        actual = m.group(1).lower() if m else None
        actual = {"battery": "power-saver"}.get(actual, actual)
        return actual if poner is None or actual == poner else None
    except Exception:
        return None


def _perfil_energia(poner: str | None = None) -> str | None:
    """Perfil de energia (power-profiles-daemon o system76-power, sin sudo). Sin argumento: el actual; con argumento: lo cambia."""
    if WINDOWS:
        return escritorio_win.plan_energia(poner)
    if not shutil.which("powerprofilesctl"):
        return _perfil_s76(poner) if shutil.which("system76-power") else None
    try:
        if poner is None:
            r = subprocess.run(["powerprofilesctl", "get"], capture_output=True, text=True, timeout=5)
            return (r.stdout.strip() or None) if r.returncode == 0 else None
        r = subprocess.run(["powerprofilesctl", "set", poner], capture_output=True, timeout=5)
        return poner if r.returncode == 0 else None
    except Exception:
        return None


def _poner_rendimiento(cfg: dict, restaurar: dict, avisos: list, compositor: bool) -> None:
    if compositor and cfg.get("compositor", True):
        previo = _xfce_compositor()           # None: no hay Xfce (COSMIC/GNOME no dejan apagarlo), no se avisa
        if previo is not None:
            if _xfce_compositor(False) is not None:
                restaurar["compositor"] = previo
            else:
                avisos.append("No pude apagar el compositor de Xfce")
    if cfg.get("perfil", True):
        previo = _perfil_energia()
        if previo is None:
            avisos.append("No pude leer el plan de energia de Windows" if WINDOWS else
                          "Sin power-profiles-daemon ni system76-power no cambio el perfil de energia")
        elif previo != "performance":
            if _perfil_energia("performance"):
                restaurar["perfil"] = previo
            else:
                avisos.append("No pude poner el perfil de energia en rendimiento")


def _respuesta_modo(avisos: list, detenidos: list | None = None) -> dict:
    return {"modo": modo_estado.get("modo", "normal"), "liberado": modo_estado.get("liberado", 0),
            "cerrados": list(modo_estado.get("cerrados", [])), "detenidos": detenidos or [], "avisos": avisos}


def modo_ia_activar() -> dict:
    """Cierra (con SIGTERM, como la X de la ventana) los programas pesados de la lista, apaga el compositor de Xfce y
    pone el perfil de energia en rendimiento. Los navegadores nunca se cierran: la interfaz de la IA corre en uno."""
    cfg = leer_config().get("modoIA", {})
    antes = (leer_vram() or {}).get("usado", 0)
    avisos, restaurar, cerrados = [], {"cerrados": []}, []
    for n in cfg.get("cerrar", CERRAR_POR_DEFECTO):
        proc = NOMBRES_PROCESO.get(n.lower(), n)
        if n.lower() in PROTEGIDOS or proc.lower() in PROTEGIDOS:
            avisos.append(f"No cierro {n}: la interfaz de la IA corre en el navegador")
            continue
        if WINDOWS and proc == "steam" and escritorio_win.juego_de_steam():
            avisos.append("No cierro Steam: hay un juego abierto")
            continue
        for pid, argv in _procesos_de(proc):
            if any(a.startswith("--type=") for a in argv):
                continue                      # hijos de un Electron/Chromium: se cierran con el principal
            env = _entorno_de(pid)
            # en Windows Discord y Spotify con la X solo se esconden (y siguen usando la tarjeta): se terminan
            if not plataforma.cerrar_programa(pid, forzar=WINDOWS):
                continue
            restaurar["cerrados"].append({"nombre": n, "argv": argv, "env": env})
            if n not in cerrados:
                cerrados.append(n)
    _poner_rendimiento(cfg, restaurar, avisos, compositor=True)
    time.sleep(4)                             # que la tarjeta suelte la memoria
    despues = (leer_vram() or {}).get("usado", 0)
    _RESTAURAR.clear()
    _RESTAURAR.update(restaurar)
    modo_estado.update(modo="ia", cerrados=cerrados, liberado=max(0, antes - despues))
    gestor.evento(f"Modo IA: cerre {', '.join(cerrados) or 'nada'}; se liberaron {modo_estado['liberado']} MiB de VRAM")
    return _respuesta_modo(avisos)


def restaurar_modo() -> None:
    r = dict(_RESTAURAR)
    _RESTAURAR.clear()
    if r.get("compositor") is not None:
        _xfce_compositor(r["compositor"])
    if r.get("perfil"):
        _perfil_energia(r["perfil"])
    vistos = set()
    for c in r.get("cerrados", []):
        if c["nombre"] in vistos:
            continue
        vistos.add(c["nombre"])
        if any(not any(a.startswith("--type=") for a in av) for _, av in _procesos_de(NOMBRES_PROCESO.get(c["nombre"].lower(), c["nombre"]))):
            continue                          # ya lo volviste a abrir tu
        exe = (c["argv"][0] if WINDOWS and c["argv"] else shutil.which(c["nombre"])) or (c["argv"][0] if c["argv"] else "")
        if exe:
            try:
                _abrir_aparte([exe], c["env"])
            except OSError:
                pass
    modo_estado.update(modo="normal", cerrados=[], liberado=0)


async def modo_juego_activar() -> dict:
    """Deja toda la tarjeta libre para un juego: descarga el modelo, apaga ComfyUI/voz/video y no deja que nada
    vuelva a cargar hasta salir del modo (asegurar() y iniciar_servicio() lo respetan)."""
    cfg = leer_config().get("modoJuego", {})
    antes = (leer_vram() or {}).get("usado", 0)
    avisos, restaurar, detenidos = [], {"cerrados": []}, []
    modo_estado.update(modo="juego", cerrados=[], liberado=0)    # primero: asi nada vuelve a cargar mientras descargamos
    try:
        if autopiloto.info().get("activo"):
            autopiloto.detener()
    except Exception:
        pass
    turno = False
    try:
        await asyncio.wait_for(gestor.turno.tomar("modo-juego"), timeout=90)      # deja terminar lo que se esta generando
        turno = True
    except asyncio.TimeoutError:
        avisos.append("Habia un pedido en curso que no termino en 90 s: lo corte para liberar la tarjeta")
    try:
        await gestor.descargar()
    finally:
        if turno:
            gestor.turno.soltar()
    for n in SERVICIOS_MODO_JUEGO:
        if await asyncio.to_thread(puerto_abierto, PUERTOS_SERVICIO[n][0]):
            await asyncio.to_thread(detener_servicio, n)
            detenidos.append(n)
    await asyncio.to_thread(_poner_rendimiento, cfg, restaurar, avisos, False)
    await asyncio.sleep(3)
    despues = (leer_vram() or {}).get("usado", 0)
    _RESTAURAR.clear()
    _RESTAURAR.update(restaurar)
    modo_estado.update(liberado=max(0, antes - despues))
    gestor.evento(f"Modo juego: modelo descargado{', apague ' + ', '.join(detenidos) if detenidos else ''}; "
                  f"se liberaron {modo_estado['liberado']} MiB de VRAM")
    return _respuesta_modo(avisos, detenidos)


async def salir_de_modo(anterior: str) -> dict:
    if modo_estado.pop("auto", None) and juego_de_steam():
        modo_estado["ignorar"] = juego_de_steam()       # lo saco el usuario con el juego abierto: no volver a entrar
    await asyncio.to_thread(restaurar_modo)
    if anterior == "juego":
        gestor.evento("Modo normal: la IA vuelve a cargar el modelo cuando alguien lo pida")
    elif anterior == "ia":
        gestor.evento("Modo normal: devolvi lo que cerre y el perfil de energia")
    return _respuesta_modo([])


@app.post("/api/modo")
async def api_modo(request: Request):
    d = await request.json()
    modo = d.get("modo") if d.get("modo") in ("ia", "juego") else "normal"
    anterior = modo_estado.get("modo", "normal")
    if modo != "normal" and anterior != "normal":
        await salir_de_modo(anterior)                   # de un modo a otro: primero se devuelve todo
    if modo == "juego":
        return await modo_juego_activar()
    if modo == "ia":
        return await asyncio.to_thread(modo_ia_activar)
    return await salir_de_modo(anterior)


# ---------------------------------------------------------------- modo juego automatico (juegos de Steam)
# Antes habia que acordarse del boton: con el modelo de chat cargado (6,5 GB de 8) un juego quedaba con 1,5 GB de VRAM.
# Steam abre cada juego con "reaper SteamLaunch AppId=N -- ...": si hay uno, modo juego; al cerrarlo, se vuelve.
# SteamVR solo no cuenta (la IA sirve dentro del visor); las herramientas de Steam (Proton, runtimes) no son juegos.
EXCLUIR_APPS = {"250820", "1070560", "1391110", "1628350", "1493710", "228980", "2180100"}


def juego_de_steam() -> str:
    """AppId del juego de Steam abierto ('' si no hay ninguno)."""
    excluir = EXCLUIR_APPS | {str(x) for x in leer_config().get("modoJuegoExcluir", [])}
    if WINDOWS:
        app = escritorio_win.juego_de_steam()
        return "" if app in excluir else app
    for _, argv in _procesos_de("reaper"):
        if "SteamLaunch" not in argv:
            continue
        app = next((a.split("=", 1)[1] for a in argv if a.startswith("AppId=")), "")
        if app and app not in excluir:
            return app
    return ""


async def vigilar_juegos() -> None:
    sin_juego = 0
    while True:
        await asyncio.sleep(5)
        try:
            if not leer_config().get("modoJuegoAuto", True):
                continue
            app = await asyncio.to_thread(juego_de_steam)
            modo = modo_estado.get("modo", "normal")
            if not app:
                modo_estado.pop("ignorar", None)
            if app and modo == "normal" and modo_estado.get("ignorar") != app:
                gestor.evento(f"Se abrio un juego de Steam (AppId {app}): modo juego automatico")
                await modo_juego_activar()
                modo_estado["auto"] = app
            elif not app and modo == "juego" and modo_estado.get("auto"):
                sin_juego += 1
                if sin_juego >= 2:                       # 10 s sin el juego: no salir por un reinicio del lanzador
                    await salir_de_modo("juego")
            if app:
                sin_juego = 0
        except Exception as e:
            gestor.evento(f"Modo juego automatico: {e}")


_al_iniciar_sin_juegos = al_iniciar


async def al_iniciar():                            # noqa: F811  (agrega el vigilante de juegos al arranque)
    await _al_iniciar_sin_juegos()
    asyncio.create_task(vigilar_juegos())
