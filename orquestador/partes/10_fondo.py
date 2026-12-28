"""Parte de orquestador.py: Medios y avisos (modulos aparte), revision de configuracion, tareas de fondo y main().

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

# ---------------------------------------------------------------- Medios (medios.py): convertir, recortar, voz, 3D
@contextlib.asynccontextmanager
async def tarjeta_libre(motivo: str):
    """Toma el turno y saca el modelo de texto de la tarjeta; al terminar lo vuelve a cargar."""
    await gestor.turno.tomar(motivo)
    previo = gestor.modelo
    try:
        if previo:
            gestor.evento(f"{motivo}: descargo {previo['nombre']}")
            await gestor.descargar()
            if globals().get("calentar_despues"):
                calentar_despues(previo, f"para volver despues de {motivo}")    # parte 18
        yield
    finally:
        gestor.turno.soltar()
        if previo:
            asyncio.create_task(api_cargar_interno(previo))


async def asegurar_comfy(limite: int = 180) -> None:
    if not puerto_abierto(PUERTO_COMFY):
        res = await asyncio.to_thread(iniciar_servicio, "comfyui")
        gestor.evento(f"comfyui: {res} (pedido por Medios)")
    async with httpx.AsyncClient(timeout=5) as cli:
        for _ in range(limite // 2):
            try:
                if (await cli.get(f"http://127.0.0.1:{PUERTO_COMFY}/system_stats")).status_code == 200:
                    return
            except Exception:
                pass
            await asyncio.sleep(2)
    raise RuntimeError("ComfyUI no arranco (mira orquestador/registros/comfyui.log)")


def guardar_config(cambios: dict) -> None:
    """Mezcla 'cambios' en orquestador.json sin tocar lo demas."""
    cfg = leer_json(CONFIG, {})
    cfg.update(cambios)
    escribir_json(CONFIG, cfg)


import avisos  # noqa: E402
avisos.instalar(app, leer_config=leer_config, guardar_config=guardar_config, evento=lambda t: gestor.evento(t))
import medios  # noqa: E402  (vive junto a este archivo)
medios.instalar(app, leer_config=leer_config, ffmpeg=ffmpeg_exe, voz_dir=voz_dir, pedir_voz=pedir_voz,
                voces_predefinidas=VOCES_PREDEFINIDAS, evento=lambda t: gestor.evento(t), klem=KLEM,
                url_transcribir=f"http://127.0.0.1:{PUERTO}/v1/audio/transcriptions",
                url_chat=f"http://127.0.0.1:{PUERTO}/v1/chat/completions",
                comfy_url=f"http://127.0.0.1:{PUERTO_COMFY}", tarjeta_libre=tarjeta_libre, asegurar_comfy=asegurar_comfy,
                archivo_galeria=_archivo_galeria, carpeta_ia=carpeta_ia,
                python_servicio=python_servicio)


# ---------------------------------------------------------------- tareas de fondo
async def vigilante():
    """Descarga el modelo tras X minutos sin uso (si esta activado) y detecta caidas."""
    while True:
        await asyncio.sleep(10)
        try:
            colgado = gestor.proc is not None and gestor.proc.poll() is None and gestor.estado == "listo" \
                and not gestor.cambio.locked() and not gestor.turno.locked() and not puerto_abierto(PUERTO_MODELO)
            vigilante.colgado = (getattr(vigilante, "colgado", 0) + 1) if colgado else 0
            revisar_turno_perdido()
            if vigilante.colgado >= 2:            # 20 s sin atender el puerto: se libera para que el proximo pedido lo recargue
                vigilante.colgado = 0
                gestor.evento(f"{gestor.modelo['nombre'] if gestor.modelo else 'El modelo'} se colgo (no atiende); lo cierro")
                await gestor.descargar()
            if gestor.proc is not None and gestor.proc.poll() is not None and gestor.estado == "listo" \
                    and not gestor.cambio.locked():
                gestor.estado, gestor.detalle = "error", "el modelo se cerro solo"
                gestor.evento(f"{gestor.modelo['nombre'] if gestor.modelo else 'El modelo'} se cerro solo")
                try:
                    with open(LOGDIR / "errores.log", "a", encoding="utf-8") as fe:
                        fe.write(f"\n[{ahora()}] {gestor.modelo['nombre'] if gestor.modelo else 'modelo'} se cerro solo\n"
                                 + diagnostico_modelo())
                except Exception:
                    pass
                gestor.proc, gestor.modelo = None, None
            minutos = float(leer_config().get("descargarTrasMinutos") or 0)
            if minutos > 0 and gestor.estado == "listo" and not gestor.turno.locked() and \
                    time.time() - gestor.ultimo_uso > minutos * 60:
                gestor.evento(f"Sin uso por {minutos:g} min: libero la tarjeta")
                await gestor.descargar()
        except Exception:
            pass


def revisar_turno_perdido() -> None:
    """Red de seguridad: si la tarea que tenia el turno termino sin soltarlo (un caso de cancelacion que se escapo), la
    cola quedaba trabada hasta reiniciar. No mira el tiempo (un video H3 o SeedVR2 lo tiene horas con razon): solo si
    el dueno ya no existe, en dos revisiones seguidas."""
    t = gestor.turno
    perdido = t.perdido()
    previo = getattr(revisar_turno_perdido, "visto", None)
    revisar_turno_perdido.visto = t.tarea if perdido else None
    if not perdido or previo is not t.tarea:
        return
    revisar_turno_perdido.visto = None
    texto = (f"Turno perdido: lo tenia '{t.motivo or '?'}' desde hace {time.time() - t.desde:.0f} s y esa tarea termino "
             f"sin soltarlo ({len(t.cola)} esperando). Lo suelto")
    gestor.evento(texto)
    try:
        with open(LOGDIR / "errores.log", "a", encoding="utf-8") as fe:
            fe.write(f"\n[{ahora()}] {texto}. Tarea: {t.tarea!r}\n")
    except Exception:
        pass
    try:
        asyncio.get_running_loop().create_task(avisos.avisar("Klem Orchestrator: turno trabado", texto, 4, "warning"))
    except Exception:
        pass
    t.soltar()


@app.post("/unload")
async def descargar_como_basalt():
    """La ruta con que otros programas le piden la tarjeta a Basalt o Strata en el 8080: con Klem en ese puerto siguen andando.
    Como ahi, el modelo vuelve solo con el proximo pedido."""
    if (prestamo_visible() or {}).get("corre") and not gestor.modelo:      # parte 41: ya esta libre, y el turno lo tiene el trabajo
        return {"ok": True, "loaded": False}
    return {**await api_descargar(), "loaded": False}


AVISOS_CONFIG: list = []


def aviso_respaldo(carpeta: Path | None = None, dias: int = 3) -> list:
    """Si el respaldo diario deja de funcionar, nadie se entera hasta que hace falta."""
    carpeta = carpeta or plataforma.respaldos()
    if not carpeta.parent.is_dir():              # sin el disco de datos ya hay otros avisos
        return []
    hechos = sorted(carpeta.glob("20??-??-??_????/chats.sqlite3"), key=lambda f: f.parent.name)
    if not hechos:
        return [f"No hay respaldos de los chats en {carpeta}: corre "
                + ("klem respaldar --activar" if WINDOWS else "bash linux/respaldar.sh --activar")]
    edad = (time.time() - hechos[-1].stat().st_mtime) / 86400
    return [f"El ultimo respaldo de los chats tiene {edad:.0f} dias: revisa "
            + ("la tarea 'Klem respaldo' del Programador de tareas" if WINDOWS else "systemctl --user status klem-respaldo")] if edad > dias else []


def revisar_configuracion() -> list:
    """Problemas de configuracion que conviene saber al arrancar (se ven en el panel y en /api/estado)."""
    out = []
    try:
        modelos = leer_modelos()
    except Exception as e:
        return [f"modelos.json no se puede leer: {e}"]
    ids = {m["id"] for m in modelos}
    if not Path(LLAMA_EXE).exists():
        out.append(f"No existe llama-server: {LLAMA_EXE}")
    out.extend(aviso_respaldo())
    if any(m.get("binarioRapido") for m in modelos) and not Path(LLAMA_RAPIDO).exists():
        out.append(f"Hay modelos con binarioRapido pero no existe {LLAMA_RAPIDO} (usaran el normal)")
    for m in modelos:
        if strata.externo(m):
            out += [f"{m.get('nombre', m['id'])}: {x}" for x in [strata.problema(m)] if x]
            continue
        if not Path(ruta_os(m.get("archivo", ""))).exists():
            out.append(f"{m.get('nombre', m['id'])}: no existe el archivo {m.get('archivo')}")
        for k in ("mmproj", "mtp"):
            if m.get(k) and not Path(ruta_os(m[k])).exists():
                out.append(f"{m.get('nombre', m['id'])}: no existe {k} {m[k]}")
    for rol, mid in leer_config()["roles"].items():
        if mid not in ids:
            out.append(f"El rol '{rol}' apunta a '{mid}', que no esta en este PC: contesta otro. Elige uno en Sistema")
    if not ffmpeg_exe():
        out.append("No encuentro ffmpeg (Medios no podra convertir ni recortar): "
                   + ("winget install Gyan.FFmpeg" if WINDOWS else "sudo apt install ffmpeg"))
    try:
        for disco in sorted({str(HOME), *(str(v) for v in DISCOS.values()), *([str(IA_BASE)] if WINDOWS else [])}):
            if Path(disco).exists():
                libre = shutil.disk_usage(disco).free / 2**30
                if libre < 15:
                    out.append(f"Queda poco espacio en {disco} ({libre:.0f} GB libres)")
    except Exception:
        pass
    return out


async def al_iniciar():
    global gestor, BUCLE
    BUCLE = asyncio.get_running_loop()
    gestor = Gestor()
    cargar_recortes()
    gestor.evento("Orquestador iniciado")
    try:
        AVISOS_CONFIG[:] = await asyncio.to_thread(revisar_configuracion)
        for a in AVISOS_CONFIG:
            gestor.evento("Revisar: " + a)
    except Exception as e:
        gestor.evento(f"No pude revisar la configuracion: {e}")
    cfg = leer_config()
    crudo = leer_json(CONFIG, {})
    propios = set(seccion_propia(crudo))          # no subir lo de la seccion "linux" / "windows" a lo comun
    escribir_json(CONFIG, dict(crudo, **{k: cfg[k] for k in ("roles", "ajustes", "autoarranque", "descargarTrasMinutos",
                  "abrirPanel", "accesoRed", "consultas") if k not in propios}))   # conserva claveRed, mediosDir, etc.
    for nombre, activo in cfg["autoarranque"].items():
        if activo:
            res = await asyncio.to_thread(iniciar_servicio, nombre)
            gestor.evento(f"{nombre}: {res}")
    asyncio.create_task(vigilante())
    if (habla_dir() / "servidor_habla.py").exists() and cfg.get("hablaAuto", True):
        gestor.evento("habla: " + await asyncio.to_thread(iniciar_servicio, "habla"))   # CPU: no molesta a la tarjeta
    if cfg.get("abrirPanel") and not os.environ.get("ORQ_SIN_NAVEGADOR"):
        abrir_app()


async def al_cerrar():
    """Al apagar el orquestador se cierran el modelo y los servicios que abrio (si corre como servicio de systemd,
    lo que quede lo cierra KillMode=mixed). Antes se guarda su memoria: con KillMode=control-group systemd
    le mandaba la senal tambien a llama-server y moria antes de poder guardar."""
    if gestor and gestor.proc:
        try:                                     # systemd da 30 s para cerrar: si tarda mas, se relee y listo
            await asyncio.wait_for(gestor._guardar_memoria(), 18)
        except Exception as e:
            gestor.evento(f"No pude guardar la memoria al cerrar: {type(e).__name__} {e}")
        await asyncio.to_thread(matar_arbol, gestor.proc)
    for nombre, proc in list(servicios.items()):
        await asyncio.to_thread(matar_arbol, proc)
        servicios.pop(nombre, None)


def preparar_red() -> str:
    """La direccion donde escuchar. Abierto a la red pide siempre una clave: si falta, se crea. Antes venia abierto y sin
    clave, y cualquiera en la wifi podia usar el chat, los archivos y la terminal (28-12)."""
    if not leer_config().get("accesoRed"):
        return "127.0.0.1"
    if not _clave_red():
        import secrets
        guardar_config({"claveRed": secrets.token_urlsafe(12)})
        print("Abierto a la red: cree una clave. Para ver la direccion del celular:  klem red")
    return "0.0.0.0"


def main() -> None:
    if puerto_abierto(PUERTO):
        # Algo ya usa el puerto: si es el orquestador, solo se abre el panel
        try:
            if httpx.get(f"http://127.0.0.1:{PUERTO}/api/estado", timeout=3).status_code == 200:
                print("El orquestador ya estaba corriendo; abro la app.")
                abrir_app()
                return
        except Exception:
            pass
        print(f"El puerto {PUERTO} lo usa otro programa: "
              + (", ".join(f"{n} (pid {p})" for n, p in plataforma.quien_escucha(PUERTO)) or "no pude ver cual"))
        if sys.stdin and sys.stdin.isatty():
            input("Enter para cerrar")
        sys.exit(1)
    print(f"Orquestador IA en http://localhost:{PUERTO}  (API: http://localhost:{PUERTO}/v1)")
    print("Para apagar: Ctrl+C, el boton del panel o 'klem detener'.")
    direccion = preparar_red()
    if direccion != "127.0.0.1" and plataforma.ip_local():
        print(f"Desde el celular (misma wifi): http://{plataforma.ip_local()}:{PUERTO}  (con la clave: klem red)")
    # timeout_graceful_shutdown: la app deja abiertas las respuestas en vivo del chat (SSE con latido cada 15 s) y uvicorn
    # esperaba que se cerraran para siempre: systemd lo mataba a los 30 s sin cerrar bien llama-server ni ComfyUI (26-10)
    uvicorn.run(app, host=direccion, port=PUERTO, log_level="warning", timeout_graceful_shutdown=5)
