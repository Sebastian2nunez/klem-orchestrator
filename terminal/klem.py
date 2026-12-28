#!/usr/bin/env python3
"""klem: el orquestador de IA local desde la terminal.

  klem estado                    que modelo hay, VRAM, RAM, servicios y ultimos eventos
  klem modelos                   modelos y roles (el cargado con *)
  klem cargar tiel | descargar   cambiar de modelo (acepta rol o id, o parte del nombre)
  klem ask "pregunta"            respuesta en streaming; con tuberia: cat error.log | klem ask "que pasa?"
  klem chat [-u]                 conversacion en la terminal (se guarda: sigue en la app y en la TUI)
  klem cmd "describe"            sugiere un comando de shell y pregunta antes de correrlo
  klem tui                       pantalla completa: chat, VRAM/RAM en vivo, eventos y cola
  klem log [-f] | eventos [-f]   log del modelo / eventos del orquestador
  klem errores [-n]   ultimas N lineas de registros/errores.log (por defecto 30)
  klem cola | servicio X on|off  cola de la noche / iniciar o detener comfyui, voz, habla, freevideo...
  klem iniciar | detener | reiniciar | abrir
  klem autoarranque on|off       abrirlo solo al iniciar sesion
  klem red on|off|clave          dejar entrar al celular u otro PC de la wifi (siempre con clave)
  klem respaldar [--activar]     respaldo de chats, memoria y configuraciones (--activar: todos los dias)
  klem medir --etiqueta antes    velocidad, carga y memoria; otra vez con otra etiqueta y muestra la diferencia
  klem basalt adoptar | afinar   usar aqui el modelo que tienes en Basalt, y afinarlo midiendo
  klem strata adoptar | afinar   usar aqui el modelo que tienes en Strata, y afinarlo midiendo
  klem trabajos adaptar          unir tu gpu.py a la fila de Klem (Blender, ComfyUI...); sin nada, muestra cuanto se gana
  klem esperas [exportar A.csv]  cuanto esperas por semana y que cambio de modelo cuesta mas (tambien en /esperas)
  klem comparar --modelos a,b    comparar modelos a ciegas
  klem shell bash|zsh|powershell integracion: Ctrl+G convierte lo que escribiste en un comando

Variables: KLEM_URL (otro PC), KLEM_CLAVE (si el orquestador pide clave), NO_COLOR."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

AQUI = Path(__file__).resolve().parent
KLEM = AQUI.parent
sys.path.insert(0, str(AQUI))
sys.path.append(str(KLEM / "orquestador"))
if sys.stdout is None or sys.stderr is None:             # pythonw (arranque con la sesion): no hay donde escribir
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
import plataforma  # noqa: E402  (antes que cliente: en Windows lee el archivo "entorno")
from cliente import Cliente, SinOrquestador  # noqa: E402

WINDOWS = plataforma.WINDOWS
plataforma.colores_consola()

# Ruta al log de errores del orquestador: klem errores lo lee sin depender del servidor
LOG_ERRORES = KLEM / "orquestador" / "registros" / "errores.log"

# ---------------------------------------------------------------- colores
COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def c(texto: str, codigo: str) -> str:
    return f"\033[{codigo}m{texto}\033[0m" if COLOR else texto


def tenue(t): return c(t, "2")
def verde(t): return c(t, "32")
def amarillo(t): return c(t, "33")
def rojo(t): return c(t, "31")
def cian(t): return c(t, "36")
def negrita(t): return c(t, "1")


def barra(usado: float, total: float, ancho: int = 24) -> str:
    if not total:
        return ""
    f = max(0.0, min(1.0, usado / total))
    llenos = round(f * ancho)
    col = "32" if f < 0.75 else "33" if f < 0.92 else "31"
    return c("█" * llenos, col) + tenue("░" * (ancho - llenos))


ESTADOS = {"listo": verde("● listo"), "cargando": amarillo("◐ cargando"), "descargando": amarillo("◑ descargando"),
           "apagado": tenue("○ sin modelo"), "error": rojo("✖ error")}


# ---------------------------------------------------------------- comandos
def cmd_estado(cli: Cliente, a) -> int:
    e = cli.estado()
    if a.json:
        print(json.dumps(e, ensure_ascii=False, indent=2))
        return 0
    m = e.get("modelo")
    print(negrita("Klem Orchestrator") + tenue(f"  ·  {cli.url}  ·  {e.get('sistema', '')}"))
    linea = ESTADOS.get(e.get("estado"), e.get("estado", "?"))
    if m:
        roles = ", ".join(m.get("roles") or []) or "sin rol"
        linea += f"  {negrita(m['nombre'])} {tenue('(' + roles + ')')}"
        if e.get("detalle"):
            linea += tenue(f"  {e['detalle']}")
    print(linea)
    ctx = e.get("contexto") or {}
    if ctx.get("ctx"):
        print(f"  contexto  {barra(ctx['usado'], ctx['ctx'])} {ctx['usado'] // 1000}k / {ctx['ctx'] // 1000}k")
    v, r = e.get("vram"), e.get("ram")
    if v:
        print(f"  VRAM      {barra(v['usado'], v['total'])} {v['usado'] / 1024:.1f} / {v['total'] / 1024:.1f} GB"
              + tenue(f"  {v['uso']}%  {v['temp']}°C"))
    if r:
        print(f"  RAM       {barra(r['usado'], r['total'])} {r['usado']:.1f} / {r['total']:.1f} GB")
    s = e.get("servicios") or {}
    print("  servicios " + "  ".join((verde("●") if on else tenue("○")) + " " + n for n, on in s.items()))
    t = e.get("trabajo")
    if t:
        print(amarillo(f"  tarjeta   {t['nombre']}: {'corriendo' if t['corre'] else 'espera su turno'} hace {t['segundos'] // 60} min")
              + tenue(f"  {t['enCola']} mas en cola" if t["enCola"] else ""))
    if e.get("esperando"):
        print(amarillo(f"  {e['esperando']} pedido(s) en cola"))
    if e.get("aprobaciones"):
        print(amarillo(f"  {len(e['aprobaciones'])} aprobacion(es) pendiente(s): klem tui o la app"))
    for x in (e.get("avisosConfig") or [])[:4]:
        print(amarillo("  ! ") + x)
    ev = (e.get("eventos") or [])[: a.n]
    if ev:
        print(tenue("  ── eventos"))
        for x in ev:
            print(tenue(f"  {x['hora']} ") + x["texto"][:150])
    return 0


def cmd_modelos(cli: Cliente, a) -> int:
    cfg, e = cli.config(), cli.estado()
    actual = (e.get("modelo") or {}).get("id")
    roles_de: dict[str, list[str]] = {}
    for rol, mid in cfg["roles"].items():
        roles_de.setdefault(mid, []).append(rol)
    for m in cfg["modelos"]:
        marca = verde("*") if m["id"] == actual else " "
        aj = cfg["ajustes"].get(m["id"], {})
        extra = []
        if m["moe"]:
            extra.append("MoE")
        if m["piensa"]:
            extra.append("piensa")
        if m["tieneVision"]:
            extra.append("vision")
        roles = ", ".join(roles_de.get(m["id"], []))
        print(f"{marca} {negrita(m['nombre'][:38]):<40} {cian(roles):<22} "
              + tenue(f"{m['id']}  ctx {aj.get('ctx', '?')} {aj.get('kv', '')}  {' '.join(extra)}"))
    return 0


def _resolver_modelo(cli: Cliente, nombre: str) -> str:
    cfg = cli.config()
    if nombre in cfg["roles"] or any(m["id"] == nombre for m in cfg["modelos"]):
        return nombre
    n = nombre.lower()
    hallados = [m["id"] for m in cfg["modelos"] if n in m["id"].lower() or n in m["nombre"].lower()]
    if len(hallados) == 1:
        return hallados[0]
    if not hallados:
        raise SystemExit(rojo(f"No hay modelo ni rol '{nombre}'. Mira: klem modelos"))
    raise SystemExit(amarillo(f"'{nombre}' coincide con varios: {', '.join(hallados)}"))


def _esperar_carga(cli: Cliente, limite: float = 600) -> int:
    marcos = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    t0, i = time.time(), 0
    while time.time() - t0 < limite:
        e = cli.estado()
        if e["estado"] in ("listo", "error", "apagado") and time.time() - t0 > 1.5:
            if sys.stdout.isatty():
                print("\r\033[K", end="")
            if e["estado"] == "listo":
                print(verde("●") + f" {e['modelo']['nombre']} listo en {time.time() - t0:.0f} s")
                return 0
            print(rojo("✖ ") + (e.get("detalle") or "no cargo") + tenue("  (klem log)"))
            return 1
        if sys.stdout.isatty():
            print(f"\r{marcos[i % len(marcos)]} {e['estado']} {tenue(e.get('detalle', ''))}  {time.time() - t0:.0f} s",
                  end="", flush=True)
        i += 1
        time.sleep(0.5)
    print(rojo("\nSe acabo el tiempo esperando la carga"))
    return 1


def cmd_cargar(cli: Cliente, a) -> int:
    mid = _resolver_modelo(cli, a.modelo)
    cli.cargar(mid)
    return _esperar_carga(cli)


def cmd_descargar(cli: Cliente, a) -> int:
    cli.descargar()
    print("Modelo descargado: la tarjeta queda libre")
    return 0


def _leer_stdin() -> str:
    if sys.stdin is None or sys.stdin.isatty():
        return ""
    datos = sys.stdin.read()
    return datos[-60000:]                    # lo ultimo es lo mas util (logs); ~15k tokens maximo


def _imprimir_stream(cli: Cliente, mensajes: list, modelo: str, pensar: bool, mostrar_pensamiento: bool) -> str:
    texto, pensando_mostrado, aviso_visto = [], False, False
    tty = sys.stdout.isatty()
    for tipo, t in cli.chat_stream(mensajes, modelo=modelo, pensar=pensar):
        if tipo == "aviso":
            if tty and not aviso_visto and t:
                print(tenue(f"[{t}]"), end="\r", flush=True)
                aviso_visto = True
            continue
        if aviso_visto and tty:
            print("\033[K", end="")
            aviso_visto = False
        if tipo == "pensando":
            if mostrar_pensamiento:
                print(tenue(t), end="", flush=True)
            elif tty and not pensando_mostrado:
                print(tenue("pensando..."), end="\r", flush=True)
            pensando_mostrado = True
        elif tipo == "texto":
            if pensando_mostrado and not texto and (mostrar_pensamiento or tty):
                print("\n" if mostrar_pensamiento else "\033[K", end="")
            texto.append(t)
            print(t, end="", flush=True)
        elif tipo == "error":
            print(rojo(f"\nError: {t}"))
            break
    print()
    return "".join(texto)


def cmd_ask(cli: Cliente, a) -> int:
    entrada = _leer_stdin()
    pregunta = " ".join(a.pregunta).strip()
    if not pregunta and not entrada:
        raise SystemExit("Uso: klem ask \"pregunta\"   (o: algo | klem ask \"que hago con esto?\")")
    contenido = pregunta if not entrada else f"{pregunta or 'Analiza esto:'}\n\n```\n{entrada}\n```"
    mensajes = [{"role": "user", "content": contenido}]
    if a.sistema:
        mensajes.insert(0, {"role": "system", "content": a.sistema})
    _imprimir_stream(cli, mensajes, a.modelo, not a.rapido, a.pensamiento)
    return 0


SHELL = plataforma.TERMINAL if WINDOWS else Path(os.environ.get("SHELL", "sh")).name
PROMPT_CMD = ("Eres un asistente de terminal. Sistema: {so}, shell: {shell}, carpeta actual: {cwd}. "
              "Responde SOLO con el comando (una linea, sin explicacion, sin ```), que haga lo que pide el usuario. "
              "Prefiere comandos seguros y no destructivos. Si no se puede, responde: # no se como")


def sugerir_comando(cli: Cliente, descripcion: str, modelo: str) -> str:
    sistema = PROMPT_CMD.format(so=platform.platform(terse=True), shell=SHELL,
                                cwd=os.getcwd())
    partes = []
    for tipo, t in cli.chat_stream([{"role": "system", "content": sistema}, {"role": "user", "content": descripcion}],
                                   modelo=modelo, pensar=False, max_tokens=300):
        if tipo == "texto":
            partes.append(t)
        elif tipo == "error":
            raise RuntimeError(t)
    cmd = "".join(partes).strip().strip("`").strip()
    if cmd.startswith(("bash\n", "sh\n", "powershell\n", "pwsh\n")):
        cmd = cmd.split("\n", 1)[1]
    return cmd.splitlines()[0].strip() if cmd else "# no se como"


def cmd_cmd(cli: Cliente, a) -> int:
    descripcion = " ".join(a.descripcion).strip()
    if not descripcion:
        raise SystemExit("Uso: klem cmd \"lista los 5 archivos mas grandes de esta carpeta\"")
    cmd = sugerir_comando(cli, descripcion, a.modelo)
    if a.solo:                               # para la integracion con la shell: solo el comando
        print(cmd)
        return 0
    print(cian("$ ") + negrita(cmd))
    if cmd.startswith("#") or not sys.stdin.isatty():
        return 0
    r = input(tenue("¿Lo corro? [s/N/e=editar] ")).strip().lower()
    if r == "e":
        try:
            import readline
        except ImportError:                      # Windows no lo trae: se escribe de nuevo (vacio = dejarlo igual)
            cmd = input(cian("$ ")).strip() or cmd
        else:
            try:
                readline.set_startup_hook(lambda: readline.insert_text(cmd))
                cmd = input(cian("$ "))
            finally:
                readline.set_startup_hook()
        r = "s"
    if r in ("s", "si", "sí", "y"):
        if WINDOWS:
            return subprocess.call([plataforma.powershell(), "-NoLogo", "-NoProfile", "-Command", cmd])
        return subprocess.call(cmd, shell=True)
    return 0


def cmd_chat(cli: Cliente, a) -> int:
    from chat_terminal import _ultimo_chat, chat_interactivo
    cid = a.id or ((_ultimo_chat(cli) or {}).get("id", "") if a.ultimo else "")
    return chat_interactivo(cli, a.modelo, cid)


def _seguir(funcion, intervalo: float) -> int:
    try:
        while True:
            funcion()
            time.sleep(intervalo)
    except KeyboardInterrupt:
        return 0


def cmd_log(cli: Cliente, a) -> int:
    vistas: list[str] = []

    def mostrar():
        nonlocal vistas
        lineas = cli.get("/api/log")["lineas"]
        nuevas = lineas[len(vistas):] if lineas[:len(vistas)] == vistas else lineas[-a.n:]
        for l in nuevas:
            print(l)
        vistas = lineas
    mostrar()
    return _seguir(mostrar, 1.5) if a.f else 0


def cmd_eventos(cli: Cliente, a) -> int:
    vistos: set = set()

    def mostrar():
        for x in reversed(cli.estado().get("eventos") or []):
            clave = (x["hora"], x["texto"])
            if clave not in vistos:
                vistos.add(clave)
                print(tenue(x["hora"]) + " " + x["texto"])
    mostrar()
    return _seguir(mostrar, 2) if a.f else 0


def cmd_errores(cli: Cliente, a) -> int:
    """Ultimas N lineas de registros/errores.log (sin necesidad de que el orquestador esta corriendo)."""
    if not LOG_ERRORES.exists():
        print(tenue("No hay registros/errores.log (sin errores todavia)."))
        return 0
    try:
        texto = LOG_ERRORES.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        print(rojo(f"No pude leer {LOG_ERRORES}: {e}"))
        return 1
    lineas = texto.splitlines()
    mostradas = lineas[-a.n:] if a.n > 0 else lineas
    print(tenue(f"── {LOG_ERRORES.name}  (ultimas {len(mostradas)} de {len(lineas)} lineas)"))
    print("\n".join(mostradas))
    return 0


def cmd_cola(cli: Cliente, a) -> int:
    d = cli.get("/api/cola")
    cfg = d.get("config") or {}
    print(negrita("Cola de la noche") + tenue(f"  {cfg.get('desde')}–{cfg.get('hasta')}  ")
          + (verde("en horario") if d.get("enHorario") else tenue("fuera de horario"))
          + (tenue(f"  · {d['motivo']}") if d.get("motivo") else ""))
    iconos = {"pendiente": "○", "trabajando": amarillo("◐"), "listo": verde("●"), "error": rojo("✖"), "cancelado": tenue("–")}
    items = d.get("items") or []
    if not items:
        print(tenue("  (vacia)"))
    for it in items[-20:]:
        print(f"  {iconos.get(it['estado'], '?')} {it['tipo']:<10} {it.get('titulo', '')[:70]}"
              + tenue(f"  {it.get('mensaje', '')[:60]}"))
    return 0


def cmd_servicio(cli: Cliente, a) -> int:
    accion = "iniciar" if a.accion in ("on", "iniciar", "abrir", "start") else "detener"
    r = cli.post("/api/servicio", {"nombre": a.nombre, "accion": accion, "abrir": False})
    print(f"{a.nombre}: {r.get('resultado')}")
    return 0


def _tono(frecs: tuple) -> None:
    """Pitido corto por los parlantes (subiendo = encendido, bajando = apagado): para el atajo de teclado."""
    import math
    import tempfile
    import wave
    tasa, muestras = 16000, bytearray()
    for f in frecs:
        n = int(tasa * 0.09)
        for i in range(n):
            env = min(1.0, min(i, n - i) / tasa * 60)
            muestras += int(math.sin(2 * math.pi * f * i / tasa) * env * 0.25 * 32767).to_bytes(2, "little", signed=True)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as t:
        with wave.open(t, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(tasa)
            w.writeframes(bytes(muestras))
    if WINDOWS:
        import winsound
        winsound.PlaySound(t.name, winsound.SND_FILENAME)
    else:
        subprocess.run(["paplay", t.name], check=False, stderr=subprocess.DEVNULL)
    os.unlink(t.name)


def _oido_por_api(cli: Cliente, accion: str) -> int:
    activo = bool((cli.estado().get("servicios") or {}).get("oido"))
    encender = not activo if accion == "alternar" else accion == "on"
    if accion != "estado":
        r = cli.post("/api/servicio", {"nombre": "oido", "accion": "iniciar" if encender else "detener", "abrir": False},
                     timeout=60).get("resultado") or ""
        if r not in ("escuchando", "apagado"):
            print(rojo("No pude: ") + r)
            return 1
        activo = r == "escuchando"
        _tono((880, 1320) if activo else (660, 440))
    print((verde("●") + " Escuchando (di \"Klem, ...\")") if activo else (tenue("○") + " Apagado"))
    return 0


def cmd_oido(cli: Cliente, a) -> int:
    """Control por voz (servicio klem-oido): on/off lo dejan asi tambien al reiniciar el PC."""
    if WINDOWS:                                  # ahi lo maneja el orquestador, no un servicio del sistema
        return _oido_por_api(cli, a.accion)
    activo = subprocess.run(["systemctl", "--user", "is-active", "--quiet", "klem-oido"]).returncode == 0
    if a.accion == "estado":
        print((verde("●") + " Escuchando (di \"Klem, ...\")") if activo else (tenue("○") + " Apagado"))
        return 0
    encender = not activo if a.accion == "alternar" else a.accion in ("on", "encender", "activar")
    if encender:
        with contextlib.suppress(Exception):                  # sin habla (Whisper+Kokoro) no entiende ni contesta
            cli.post("/api/servicio", {"nombre": "habla", "accion": "iniciar", "abrir": False})
    r = subprocess.run(["systemctl", "--user", "enable" if encender else "disable", "--now", "klem-oido"],
                       capture_output=True, text=True)
    if r.returncode:
        print(rojo("No pude: ") + r.stderr.strip())
        return 1
    _tono((880, 1320) if encender else (660, 440))
    print((verde("●") + " Control por voz encendido") if encender else (tenue("○") + " Control por voz apagado"))
    return 0


# ---------------------------------------------------------------- arrancar / apagar
def _quien(puerto: int) -> str:
    return ", ".join(f"{n} (proceso {p})" for n, p in plataforma.quien_escucha(puerto)) or "no pude ver cual"


def _iniciar_windows(cli: Cliente, aqui: bool) -> int:
    import klem_windows as kw
    if aqui:
        return subprocess.call(kw.argumentos(), cwd=str(KLEM))
    if plataforma.puerto_abierto(plataforma.PUERTO):
        print(rojo(f"El puerto {plataforma.PUERTO} lo usa otro programa: ") + _quien(plataforma.PUERTO)
              + "\nSi es Basalt: agregalo con  klem basalt adoptar  y cierralo. Klem usa ese mismo puerto y desde ahi lo abre solo."
              + f"\nSi es otra cosa: cierralo, o cambia ORQ_PUERTO en {plataforma.carpeta_config() / 'entorno'}")
        return 1
    kw.lanzar()
    for _ in range(80):
        if cli.vivo():
            print(verde("●") + " Orquestador corriendo en " + cli.url + tenue("   (klem abrir · klem tui · klem estado)"))
            return 0
        time.sleep(0.5)
    print(rojo("No respondio en 40 s.") + f" Lo ultimo de {kw.LOG}:\n" + kw.final_del_log())
    return 1


def _detener_windows(cli: Cliente) -> int:
    import klem_windows as kw
    kw.REGISTROS.mkdir(parents=True, exist_ok=True)
    kw.PARAR.touch()                                                # aunque este caido: el vigia no lo vuelve a abrir
    duenos = [p for _, p in plataforma.quien_escucha(plataforma.PUERTO)]
    if not cli.vivo() and not any(kw.de_klem(p) for p in duenos):
        print("Klem no estaba corriendo" + (f" (el puerto {plataforma.PUERTO} lo usa {_quien(plataforma.PUERTO)})" if duenos else ""))
        return 0
    try:
        cli.post("/api/apagar", {"guardar": True}, timeout=40)      # guarda antes la memoria del modelo
    except (SinOrquestador, RuntimeError, OSError):
        pass
    except Exception:                                               # se cerro antes de terminar de contestar
        pass
    fin = time.time() + 10
    while plataforma.puerto_abierto(plataforma.PUERTO) and time.time() < fin:
        time.sleep(0.3)
    for _, pid in plataforma.quien_escucha(plataforma.PUERTO):      # colgado: se cierra solo si es el nuestro
        if kw.de_klem(pid):
            plataforma.cerrar_programa(kw.de_klem(pid), forzar=True)
    print("Orquestador detenido")
    return 0


def _systemd() -> bool:
    return shutil.which("systemctl") is not None and \
        (Path.home() / ".config" / "systemd" / "user" / "klem.service").exists()


def cmd_iniciar(cli: Cliente, a) -> int:
    if cli.vivo():
        print(verde("●") + " El orquestador ya esta corriendo en " + cli.url)
        return 0
    if WINDOWS:
        return _iniciar_windows(cli, a.aqui)
    if a.aqui or not _systemd():
        py = KLEM / ".venv" / "bin" / "python"
        os.execv(str(py if py.exists() else sys.executable),
                 [str(py if py.exists() else sys.executable), str(KLEM / "orquestador" / "orquestador.py")])
    subprocess.run(["systemctl", "--user", "start", "klem"], check=True)
    for _ in range(60):
        if cli.vivo():
            print(verde("●") + " Orquestador corriendo en " + cli.url + tenue("   (klem tui · klem estado)"))
            return 0
        time.sleep(0.5)
    print(rojo("No respondio en 30 s.") + " Mira: journalctl --user -u klem -e")
    return 1


def cmd_detener(cli: Cliente, a) -> int:
    if WINDOWS:
        return _detener_windows(cli)
    if _systemd():
        subprocess.run(["systemctl", "--user", "stop", "klem"], check=False)
    elif cli.vivo():
        cli.post("/api/apagar", {"todo": True})
    print("Orquestador detenido")
    return 0


def cmd_reiniciar(cli: Cliente, a) -> int:
    if _systemd():
        subprocess.run(["systemctl", "--user", "restart", "klem"], check=False)
        time.sleep(1)
        a.aqui = False
        return cmd_iniciar(cli, a)
    cmd_detener(cli, a)
    time.sleep(2)
    a.aqui = False
    return cmd_iniciar(cli, a)


def cmd_autoarranque(cli: Cliente, a) -> int:
    if WINDOWS:
        import klem_windows as kw
        activo = kw.al_inicio(None if a.accion == "estado" else a.accion == "on")
    else:
        if not _systemd():
            raise SystemExit("Falta el servicio: corre  bash linux/instalar.sh")
        if a.accion != "estado":
            subprocess.run(["systemctl", "--user", "enable" if a.accion == "on" else "disable", "klem"], check=False)
        activo = subprocess.run(["systemctl", "--user", "is-enabled", "--quiet", "klem"]).returncode == 0
    print("Klem " + ("arranca solo al iniciar sesion" if activo else "no arranca solo (klem iniciar)"))
    return 0


def cmd_red(cli: Cliente, a) -> int:
    """Abre o cierra Klem a la red de la casa. Nunca queda abierto sin clave."""
    import secrets
    ruta = KLEM / "orquestador" / "orquestador.json"
    cfg = json.loads(ruta.read_text(encoding="utf-8-sig")) if ruta.exists() else {}
    if a.accion in ("on", "off", "clave"):
        if a.accion != "clave":
            cfg["accesoRed"] = a.accion == "on"
        if a.accion == "clave" or (cfg.get("accesoRed") and not cfg.get("claveRed")):
            cfg["claveRed"] = secrets.token_urlsafe(12)
        tmp = ruta.with_suffix(".tmp-klem")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        plataforma.reemplazar(tmp, ruta)
    if not cfg.get("accesoRed"):
        print("Red cerrada: solo se entra desde este PC." + (tenue("  (klem reiniciar para aplicar)") if a.accion != "estado" else ""))
        return 0
    print("Red abierta con clave. En el celular, en la misma wifi, abre una vez:")
    print(f"  http://{plataforma.ip_local() or 'IP-DE-ESTE-PC'}:{plataforma.PUERTO}/app?clave={cfg.get('claveRed') or '(sin clave: klem red clave)'}")
    if a.accion != "estado":
        print(tenue("klem reiniciar para aplicar") + (tenue(". Si Windows pregunta por el firewall, permite solo redes privadas.")
                                                       if WINDOWS else ""))
    return 0


def cmd_respaldar(cli: Cliente, a) -> int:
    if WINDOWS:
        args = [sys.executable, "-X", "utf8", str(KLEM / "windows" / "respaldar.py")]
    else:
        args = ["bash", str(KLEM / "linux" / "respaldar.sh")]
    return subprocess.call(args + (["--activar"] if a.activar else []))


def cmd_abrir(cli: Cliente, a) -> int:
    import webbrowser
    webbrowser.open(f"{cli.url}/app")
    return 0


def cmd_tui(cli: Cliente, a) -> int:
    try:
        from tui import correr
    except ImportError as e:
        raise SystemExit(f"Falta textual ({e}). Instala:  pip install textual   (o corre {'windows/instalar.cmd' if WINDOWS else 'linux/instalar.sh'})")
    return correr(cli, a.modelo)


SHELL_BASH = r'''# Klem Orchestrator: Ctrl+G convierte lo que escribiste en un comando (no lo corre: lo revisas y das Enter)
__klem_cmd() {
  local desc="$READLINE_LINE"
  [ -z "$desc" ] && return
  READLINE_LINE="$(klem cmd --solo "$desc" 2>/dev/null)"
  READLINE_POINT=${#READLINE_LINE}
}
bind -x '"\C-g": __klem_cmd'
# "ia pregunta" pregunta rapido.  "explicar make test" corre ESE comando y explica su salida o su error.
ia () { klem ask --rapido "$*"; }
explicar () { "$@" 2>&1 | tail -80 | klem ask --rapido "Corri: $*. Explica el resultado o el error y como arreglarlo."; }
'''

SHELL_ZSH = r'''# Klem Orchestrator: Ctrl+G convierte lo que escribiste en un comando (no lo corre: lo revisas y das Enter)
__klem_cmd() {
  [[ -z "$BUFFER" ]] && return
  BUFFER="$(klem cmd --solo "$BUFFER" 2>/dev/null)"
  CURSOR=${#BUFFER}
}
zle -N __klem_cmd
bindkey '^G' __klem_cmd
ia () { klem ask --rapido "$*"; }
explicar () { "$@" 2>&1 | tail -80 | klem ask --rapido "Corri: $*. Explica el resultado o el error y como arreglarlo."; }
'''


SHELL_POWERSHELL = r'''# Klem Orchestrator: Ctrl+G convierte lo que escribiste en un comando (no lo corre: lo revisas y das Enter)
Set-PSReadLineKeyHandler -Chord 'Ctrl+g' -ScriptBlock {
  $linea = $null; $cursor = $null
  [Microsoft.PowerShell.PSConsoleReadLine]::GetBufferState([ref]$linea, [ref]$cursor)
  if (-not $linea) { return }
  $nueva = (klem cmd --solo $linea 2>$null) -join ' '
  if ($nueva) { [Microsoft.PowerShell.PSConsoleReadLine]::Replace(0, $linea.Length, $nueva) }
}
# "ia pregunta" pregunta rapido.  "explicar npm test" corre ESE comando y explica su salida o su error.
function ia { klem ask --rapido ($args -join ' ') }
function explicar {
  $c = $args -join ' '
  Invoke-Expression "$c 2>&1" | Select-Object -Last 80 | Out-String | klem ask --rapido "Corri: $c. Explica el resultado o el error y como arreglarlo."
}
'''


def cmd_shell(cli: Cliente, a) -> int:
    if a.shell == "powershell":
        print(SHELL_POWERSHELL, end="")
        if sys.stdout.isatty():
            print(tenue("\n# Para activarlo agrega a tu perfil (notepad $PROFILE):   klem shell powershell | Out-String | Invoke-Expression"),
                  file=sys.stderr)
        return 0
    print(SHELL_ZSH if a.shell == "zsh" else SHELL_BASH, end="")
    if sys.stdout.isatty():
        print(tenue(f"\n# Para activarlo agrega a ~/.{a.shell}rc:   eval \"$(klem shell {a.shell})\""), file=sys.stderr)
    return 0


# ---------------------------------------------------------------- main
GUIONES = {"medir": "medir.py", "strata": "strata_klem.py", "basalt": "basalt_klem.py", "trabajos": "trabajos.py", "esperas": "esperas_klem.py",
           "comparar": "comparar.py", "optimizar": "optimizar.py"}


def armar_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="klem", description="Klem Orchestrator desde la terminal",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n\n")[1])
    sub = p.add_subparsers(dest="comando")

    s = sub.add_parser("estado", help="modelo, VRAM, RAM, servicios y eventos")
    s.add_argument("-n", type=int, default=6, help="cuantos eventos mostrar")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_estado)
    sub.add_parser("modelos", help="modelos y roles").set_defaults(fn=cmd_modelos)
    s = sub.add_parser("cargar", help="cargar un modelo (rol, id o parte del nombre)")
    s.add_argument("modelo")
    s.set_defaults(fn=cmd_cargar)
    sub.add_parser("descargar", help="sacar el modelo de la tarjeta").set_defaults(fn=cmd_descargar)

    for nombre, ayuda in (("ask", "pregunta rapida (acepta tuberia)"), ("preguntar", "igual que ask")):
        s = sub.add_parser(nombre, help=ayuda)
        s.add_argument("pregunta", nargs="*")
        s.add_argument("-m", "--modelo", default=os.environ.get("KLEM_MODELO", "auto"))
        s.add_argument("-r", "--rapido", action="store_true", help="sin pensar (mas rapido)")
        s.add_argument("-p", "--pensamiento", action="store_true", help="mostrar el razonamiento")
        s.add_argument("-s", "--sistema", default="", help="mensaje de sistema")
        s.set_defaults(fn=cmd_ask)

    s = sub.add_parser("cmd", help="sugiere un comando de shell")
    s.add_argument("descripcion", nargs="*")
    s.add_argument("-m", "--modelo", default=os.environ.get("KLEM_MODELO", "chat"))
    s.add_argument("--solo", action="store_true", help="imprime solo el comando (para la integracion con la shell)")
    s.set_defaults(fn=cmd_cmd)

    s = sub.add_parser("chat", help="conversacion en la terminal")
    s.add_argument("-m", "--modelo", default=os.environ.get("KLEM_MODELO", "auto"))
    s.add_argument("--id", default="", help="seguir una conversacion guardada")
    s.add_argument("-u", "--ultimo", action="store_true", help="seguir la ultima conversacion")
    s.set_defaults(fn=cmd_chat)

    s = sub.add_parser("tui", help="pantalla completa interactiva")
    s.add_argument("-m", "--modelo", default=os.environ.get("KLEM_MODELO", "auto"))
    s.set_defaults(fn=cmd_tui)

    for nombre, fn, ayuda in (("log", cmd_log, "log del modelo"), ("eventos", cmd_eventos, "eventos del orquestador")):
        s = sub.add_parser(nombre, help=ayuda)
        s.add_argument("-f", action="store_true", help="seguir mostrando")
        s.add_argument("-n", type=int, default=60)
        s.set_defaults(fn=fn)
    s = sub.add_parser("errores", help="ultimas N lineas de registros/errores.log")
    s.add_argument("-n", type=int, default=30, help="cuantas ultimas lineas mostrar (por defecto 30)")
    s.set_defaults(fn=cmd_errores)
    sub.add_parser("cola", help="cola de la noche").set_defaults(fn=cmd_cola)
    s = sub.add_parser("servicio", help="iniciar/detener comfyui, voz, habla, freevideo, openwebui, loralab")
    s.add_argument("nombre")
    s.add_argument("accion", choices=["on", "off", "iniciar", "detener"])
    s.set_defaults(fn=cmd_servicio)

    s = sub.add_parser("oido", help="control por voz (palabra clave Klem): on, off, alternar, estado")
    s.add_argument("accion", nargs="?", default="estado", choices=["on", "off", "alternar", "estado"])
    s.set_defaults(fn=cmd_oido)

    s = sub.add_parser("iniciar", help="arrancar el orquestador")
    s.add_argument("--aqui", action="store_true", help="en esta terminal (Ctrl+C lo cierra)")
    s.set_defaults(fn=cmd_iniciar)
    sub.add_parser("detener", help="apagar el orquestador y lo que abrio").set_defaults(fn=cmd_detener)
    sub.add_parser("apagar", help="igual que detener").set_defaults(fn=cmd_detener)
    s = sub.add_parser("reiniciar", help="reiniciar el orquestador")
    s.set_defaults(fn=cmd_reiniciar, aqui=False)
    sub.add_parser("abrir", help="abrir la app en el navegador").set_defaults(fn=cmd_abrir)
    s = sub.add_parser("autoarranque", help="abrirlo solo al iniciar sesion: on, off, estado")
    s.add_argument("accion", nargs="?", default="estado", choices=["on", "off", "estado"])
    s.set_defaults(fn=cmd_autoarranque)
    s = sub.add_parser("red", help="acceso desde la wifi: on, off, clave (una nueva), estado")
    s.add_argument("accion", nargs="?", default="estado", choices=["on", "off", "clave", "estado"])
    s.set_defaults(fn=cmd_red)
    s = sub.add_parser("respaldar", help="respaldo de chats, memoria y configuraciones")
    s.add_argument("--activar", action="store_true", help="ademas, uno automatico cada dia")
    s.set_defaults(fn=cmd_respaldar)
    s = sub.add_parser("medir", help="velocidad, carga y memoria de un modelo, para comparar antes y despues")
    sub.add_parser("strata", help="usar en Klem el modelo que tienes en Strata: detectar, adoptar, afinar, principal, volver")
    sub.add_parser("basalt", help="lo mismo con el modelo que tienes en Basalt")
    sub.add_parser("esperas", help="cuanto esperas por semana y en que; exportar a CSV o SQLite")
    sub.add_parser("trabajos", help="una sola fila para la tarjeta: unir tu gpu.py a Klem y ver cuanto se gana")
    sub.add_parser("comparar", help="comparar modelos a ciegas con las preguntas de pruebas/")
    sub.add_parser("optimizar", help="afinar un modelo de llama.cpp midiendo")
    s = sub.add_parser("shell", help="integracion con bash/zsh/powershell")
    s.add_argument("shell", choices=["bash", "zsh", "powershell"], nargs="?", default="powershell" if WINDOWS else Path(os.environ.get("SHELL", "bash")).name
                   if Path(os.environ.get("SHELL", "bash")).name in ("bash", "zsh") else "bash")
    s.set_defaults(fn=cmd_shell)
    return p


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] and argv[0] in GUIONES:          # sus opciones las lee el guion
        return subprocess.call([sys.executable, "-X", "utf8", str(KLEM / "motor" / GUIONES[argv[0]]), *argv[1:]])
    p = armar_parser()
    a = p.parse_args(argv)
    if not getattr(a, "fn", None):
        a = p.parse_args(["estado"])
    cli = Cliente()
    try:
        return a.fn(cli, a) or 0
    except SinOrquestador as e:
        print(rojo(str(e)) + tenue("   ·  arrancalo con: klem iniciar"), file=sys.stderr)
        return 2
    except RuntimeError as e:
        print(rojo(f"Error: {e}"), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print()
        return 130


if __name__ == "__main__":
    sys.exit(main())
