"""Parte de orquestador.py: herramienta "mirar_web" del chat. Saca capturas de una pagina (escritorio y celular) con
Firefox sin ventana: el usuario las ve en el chat y, si el modelo tiene la vision activa, el modelo tambien (en su
proximo paso). Asi puede revisar su propio diseno en vez de adivinar como quedo (skill diseno-interfaces).

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.
Se engancha envolviendo esquemas_chat, _grupo_de, ejecutar_herramienta_chat (parte 15/19) y mensajes_para_modelo (14).

Seguridad: Firefox no corre dentro del encierro (su propio sandbox no funciona ahi), asi que el perfil de la captura
manda TODO lo que vaya a este PC o a la red local a un proxy que no existe (PAC + sin "failover" directo): una pagina
escrita por el modelo no puede llamar a la API del orquestador ni a los servicios. Internet (fuentes, CDN) si."""
import tempfile

TAMANOS_CAPTURA = {"escritorio": (1400, 900), "celular": (390, 844)}
PAC_SIN_LOCAL = (
    "function FindProxyForURL(url, host) {"
    " var no = 'PROXY 127.0.0.1:9';"
    " if (isPlainHostName(host) || host == 'localhost' || dnsDomainIs(host, '.local') || host.indexOf(':') >= 0) return no;"
    " var ip = dnsResolve(host); if (!ip) return no;"
    " var redes = [['127.0.0.0','255.0.0.0'],['10.0.0.0','255.0.0.0'],['172.16.0.0','255.240.0.0'],"
    "  ['192.168.0.0','255.255.0.0'],['100.64.0.0','255.192.0.0'],['169.254.0.0','255.255.0.0'],['0.0.0.0','255.0.0.0']];"
    " for (var i = 0; i < redes.length; i++) if (isInNet(ip, redes[i][0], redes[i][1])) return no;"
    " return 'DIRECT'; }")


def perfil_captura(carpeta: Path, puerto_app: int | None = None) -> None:
    """puerto_app: el UNICO puerto local al que puede entrar (el servidor que levanto mirar_web, encerrado)."""
    from urllib.parse import quote as _q
    pac = PAC_SIN_LOCAL
    if puerto_app:
        pac = pac.replace("function FindProxyForURL(url, host) {",
                          "function FindProxyForURL(url, host) {"
                          f" if (url.substring(0, {len(f'http://127.0.0.1:{puerto_app}/')}) == "
                          f"'http://127.0.0.1:{puerto_app}/') return 'DIRECT';")
    prefs = {
        "network.proxy.type": 2,
        "network.proxy.autoconfig_url": "data:application/x-ns-proxy-autoconfig," + _q(pac),
        "network.proxy.allow_hijacking_localhost": True,     # sin esto localhost no pasa por el PAC
        "network.proxy.failover_direct": False,              # si el proxy falla, NO conectarse directo
        "toolkit.telemetry.enabled": False, "datareporting.healthreport.uploadEnabled": False,
        "browser.shell.checkDefaultBrowser": False, "app.update.enabled": False,
    }
    (carpeta / "user.js").write_text("".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in prefs.items()),
                                     encoding="utf-8")


async def capturar(url: str, ancho: int, alto: int, puerto_app: int | None = None) -> bytes:
    exe = plataforma.buscar_programa("firefox")
    if not exe:
        raise RuntimeError("Firefox no esta instalado (se usa para las capturas)"
                           + (": winget install Mozilla.Firefox" if WINDOWS else ""))
    # en Windows Firefox tarda un poco en soltar su perfil despues de cerrarse
    with tempfile.TemporaryDirectory(prefix="klem-captura-", ignore_cleanup_errors=WINDOWS) as d:
        perfil, salida = Path(d) / "perfil", Path(d) / "captura.png"
        perfil.mkdir()
        perfil_captura(perfil, puerto_app)
        pr = popen_hijo([exe, "--headless", "--no-remote", *(["--wait-for-browser"] if WINDOWS else []),
                         "--profile", str(perfil), f"--window-size={ancho},{alto}", "--screenshot", str(salida), url],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        env=dict(os.environ, MOZ_HEADLESS="1", MOZ_CRASHREPORTER_DISABLE="1"))
        try:
            fin = time.time() + 60
            while pr.poll() is None:
                if time.time() > fin:
                    raise asyncio.TimeoutError
                await asyncio.sleep(0.1)
        finally:
            plataforma.matar_grupo(pr)
        if not salida.exists():
            raise RuntimeError("Firefox no pudo sacar la captura (la pagina no cargo?)")
        return salida.read_bytes()


def _puerto_libre() -> int:
    """Un puerto alto libre que no sea de Klem ni de sus servicios."""
    import socket
    for _ in range(50):
        with socket.socket() as so:
            so.bind(("127.0.0.1", 0))
            p = so.getsockname()[1]
        if p > 10000 and p not in (8080, 8081, 3000, 8188, 4990, 8189, 8191, 8192):
            return p
    raise RuntimeError("no encontre un puerto libre")


async def _levantar_servidor(ctx, comando: str) -> tuple[subprocess.Popen, int]:
    """28-10 (app de inversiones): una app con servidor (FastAPI, Flask, Node...) no se podia mirar: los comandos no
    dejan procesos vivos y el perfil de captura bloquea localhost. Aqui el ORQUESTADOR la levanta encerrada (como
    cualquier comando: no llega al 8080 ni a los servicios) en un puerto al azar ({puerto} o $PUERTO en el comando) y
    el perfil de Firefox solo deja entrar a ese puerto. Se cierra al terminar las capturas."""
    esp = await asyncio.to_thread(ctx.espacio)
    raiz = esp.raices[0] if esp.raices else Path.cwd()
    puerto = _puerto_libre()
    linea = comando.replace("{puerto}", str(puerto))
    if hc_exige_permiso() and not await ctx.pedir_permiso("Levantar un servidor", f"Carpeta: {raiz}\n\n{linea}"):
        raise RuntimeError("el usuario no lo aprobo (en Windows los comandos no se pueden encerrar)")
    args, _ = esp.args_encierro(linea, raiz)
    pr = popen_hijo(args, cwd=str(raiz), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                    stdin=subprocess.DEVNULL, env=dict(os.environ, PUERTO=str(puerto), PORT=str(puerto)))
    for _ in range(60):                                   # hasta 30 s para que abra el puerto
        if pr.poll() is not None:
            err = (pr.stderr.read() or b"").decode("utf-8", "replace")[-1500:]
            raise RuntimeError(f"el servidor se cerro al arrancar (codigo {pr.returncode}):\n{err}")
        if await asyncio.to_thread(puerto_abierto, puerto):
            return pr, puerto
        await asyncio.sleep(0.5)
    _cerrar_servidor(pr)
    raise RuntimeError(f"el servidor no abrio el puerto {puerto} en 30 s (usa {{puerto}} o $PUERTO en el comando)")


def _cerrar_servidor(pr: subprocess.Popen) -> None:
    plataforma.matar_grupo(pr)
    with contextlib.suppress(Exception):
        pr.wait(timeout=5)


async def herramienta_mirar_web(ctx, a: dict) -> tuple[str, list]:
    que = str(a.get("pagina") or "").strip()
    servidor = str(a.get("servidor") or "").strip()
    if servidor:
        if "{puerto}" not in servidor and "$PUERTO" not in servidor and "$PORT" not in servidor:
            return ("En 'servidor' pon el puerto como {puerto} (ej: .venv/bin/uvicorn app:app --port {puerto}): lo "
                    "elige el orquestador."), []
        ctx.aviso("Levantando la app para mirarla")
        try:
            pr, puerto = await _levantar_servidor(ctx, servidor)
        except RuntimeError as e:
            return f"No pude levantar la app: {e}", []
        try:
            rutas = [r.strip() for r in (que or "/").split(",") if r.strip()][:4]
            adjuntos, errores = [], []
            for r in rutas:
                url = f"http://127.0.0.1:{puerto}/" + r.lstrip("/")
                for v in ([str(a.get("vista")).lower()] if str(a.get("vista") or "").lower() in TAMANOS_CAPTURA
                          else list(TAMANOS_CAPTURA)):
                    ctx.aviso(f"Mirando {r} ({v})")
                    try:
                        adjuntos.append(dict(_guardar_medio(await capturar(url, *TAMANOS_CAPTURA[v], puerto), "png"),
                                             vista=f"{r} {v}"))
                    except RuntimeError as e:
                        errores.append(f"{r} {v}: {e}")
        finally:
            await asyncio.to_thread(_cerrar_servidor, pr)
        if not adjuntos:
            return "No pude sacar las capturas: " + "; ".join(errores), []
        return (f"Capturas listas ({', '.join(x['vista'] for x in adjuntos)}): el usuario ya las ve. Si tienes vision, "
                "te llegan en el proximo mensaje: revisalas con la lista final de diseno-interfaces y corrige. OJO: la "
                "captura se saca apenas carga la pagina; lo que el JavaScript trae despues (fetch a /api/...) puede salir "
                "como 'cargando' o spinner y NO es un error. Para comprobar esos datos, en UN comando levanta la app en "
                "otro puerto, llama a SU api con curl (no al 8080: es el de Klem, esta bloqueado) y cierrala." +
                (" Fallo: " + "; ".join(errores) if errores else "")), adjuntos
    if not que:
        return "Falta 'pagina': un archivo .html del proyecto o una URL https.", []
    if re.match(r"(?i)https?://", que):
        url = que                                 # lo local queda bloqueado por el proxy del perfil
    else:
        try:
            ruta = (await asyncio.to_thread(ctx.espacio)).ruta(que)
        except ValueError as e:
            return f"Error: {e}", []
        if not ruta.is_file():
            return f"No existe {ruta}", []
        url = ruta.as_uri()
    vistas = [str(a.get("vista") or "ambas").lower()]
    vistas = list(TAMANOS_CAPTURA) if vistas[0] not in TAMANOS_CAPTURA else vistas
    adjuntos, errores = [], []
    for v in vistas:
        ctx.aviso(f"Mirando la pagina ({v})")
        try:
            adjuntos.append(dict(_guardar_medio(await capturar(url, *TAMANOS_CAPTURA[v]), "png"), vista=v))
        except RuntimeError as e:
            errores.append(f"{v}: {e}")
    if not adjuntos:
        return "No pude sacar la captura: " + "; ".join(errores), []
    return (f"Capturas listas ({', '.join(x['vista'] for x in adjuntos)}): el usuario ya las ve en el chat. Si tienes "
            "vision, te llegan en el proximo mensaje: revisalas con la lista final de diseno-interfaces (jerarquia, "
            "contraste, celular a 360 px, estados) y corrige antes de dar por terminado." +
            (" Fallo: " + "; ".join(errores) if errores else "")), adjuntos


ESQ_MIRAR_WEB = [_esq(
    "mirar_web", "Saca capturas de una pagina web en escritorio y celular para revisar como se ve. Usala despues de "
    "disenar o cambiar una pagina, antes de decir que esta lista. Archivo .html del proyecto o URL https; para una app "
    "con servidor (FastAPI, Flask, Node...) pasa 'servidor' con el comando para levantarla y 'pagina' con las rutas: "
    "el orquestador la levanta, mira y la cierra. No la levantes tu con & / nohup: el comando se queda esperando "
    "hasta cortarse por tiempo (10 min) y el servidor queda ocupando el puerto.",
    {"pagina": {"type": "string", "description": "archivo .html, URL https, o con servidor: rutas separadas por coma "
                                                 "(ej: /,/cartera; hasta 4)"},
     "servidor": {"type": "string", "description": "opcional: comando que levanta la app con el puerto como {puerto}, "
                                                   "ej: cd app-inversiones && .venv/bin/uvicorn app:app --port {puerto}"},
     "vista": {"type": "string", "description": "escritorio, celular o ambas (por defecto)"}}, ["pagina"])]

_esquemas_chat_sin_mirar = esquemas_chat
_grupo_de_sin_mirar = _grupo_de
_ejecutar_herramienta_sin_mirar = ejecutar_herramienta_chat
_mensajes_para_modelo_sin_mirar = mensajes_para_modelo


def _con_mirar(chat: dict) -> bool:
    return bool({"archivos", "terminal"} & set(chat.get("herramientas") or []))     # donde se hacen paginas


def esquemas_chat(chat: dict) -> list:                # noqa: F811
    esq = _esquemas_chat_sin_mirar(chat)
    return esq + ESQ_MIRAR_WEB if _con_mirar(chat) else esq


def _grupo_de(nombre: str) -> str:                    # noqa: F811
    return "archivos" if nombre == "mirar_web" else _grupo_de_sin_mirar(nombre)


async def ejecutar_herramienta_chat(ctx, nombre: str, a: dict) -> tuple[str, list]:    # noqa: F811
    if nombre == "mirar_web" and _con_mirar(ctx.chat):
        return await herramienta_mirar_web(ctx, a)
    return await _ejecutar_herramienta_sin_mirar(ctx, nombre, a)


def mensajes_para_modelo(chat: dict, filas: list[dict]) -> list[dict]:      # noqa: F811
    """Si el ultimo paso fue mirar_web, las capturas van como imagen para que el modelo (con vision) las vea. Solo en
    ese paso: las imagenes pesan mucho para dejarlas en todo el historial. Sin vision, quitar_imagenes las cambia por
    una nota."""
    msgs = _mensajes_para_modelo_sin_mirar(chat, filas)
    ultimas = []
    for f in reversed(filas):
        if f["rol"] != "tool":
            break
        if f["extra"].get("nombre") == "mirar_web":
            ultimas += [x for x in f["extra"].get("adjuntos") or [] if x.get("tipo") == "imagen"]
    partes = []
    for x in ultimas:
        try:
            datos = base64.b64encode((carpeta_ia("mediosDir", "medios") / Path(x["nombre"]).name).read_bytes()).decode()
        except OSError:
            continue
        partes += [{"type": "text", "text": f"Captura ({x.get('vista', '')}):"},
                   {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{datos}"}}]
    if partes:
        msgs.append({"role": "user", "content": [{"type": "text", "text": "[Capturas de mirar_web para que revises tu "
                                                  "trabajo; no las describas al usuario, ya las ve]"}] + partes})
    return msgs
