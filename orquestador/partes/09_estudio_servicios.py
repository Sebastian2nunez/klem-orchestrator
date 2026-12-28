"""Parte de orquestador.py: API del Estudio, entrenar, servicios externos (iniciar/detener) y apagar.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

@app.get("/api/estudio/trabajo/{tid}")
async def api_estudio_trabajo(tid: str):
    t = next((x for x in estudio_trabajos if x["id"] == tid), None)
    return t or JSONResponse({"error": "no existe"}, status_code=404)


@app.post("/api/estudio/trabajo/{tid}/detener")
async def api_estudio_detener(tid: str):
    """Detiene un trabajo del Estudio (video H3, musica): interrumpe FreeVideo y ComfyUI. Lo ya hecho se pierde."""
    t = next((x for x in estudio_trabajos if x["id"] == tid), None)
    if not t:
        return JSONResponse({"error": "no existe"}, status_code=404)
    if t.get("estado") not in ("en cola", "trabajando"):
        return {"ok": False, "mensaje": "Ese trabajo ya termino"}
    t["detener"] = True
    t["mensaje"] = "Deteniendo..."
    async with httpx.AsyncClient(timeout=10) as cli:
        for puerto in (PUERTO_FREEVIDEO, PUERTO_COMFY):
            if puerto_abierto(puerto):
                for ruta, cuerpo in (("/queue", {"clear": True}), ("/interrupt", {})):
                    try:
                        await cli.post(f"http://127.0.0.1:{puerto}{ruta}", json=cuerpo)
                    except Exception:
                        pass
        cid = t.get("cadena")
        if cid and puerto_abierto(PUERTO_FREEVIDEO):           # video largo por partes
            for ruta in (f"/freevideo/chain/{cid}/cancel", f"/freevideo/chain/{cid}/stop"):
                try:
                    if (await cli.post(f"http://127.0.0.1:{PUERTO_FREEVIDEO}{ruta}", json={})).status_code < 400:
                        break
                except Exception:
                    pass
    gestor.evento(f"Estudio: detenido {t.get('texto', '')[:60]}")
    return {"ok": True}


@app.get("/api/h3/disponible")
async def api_h3_disponible():
    return {"instalado": h3_instalado(), "encendido": puerto_abierto(PUERTO_FREEVIDEO)}


def _nucleo_comfy():
    import importlib.util
    import types
    ruta = AQUI / "comfy_nucleo.py"
    spec = importlib.util.spec_from_file_location("comfy_nucleo_estudio", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    v = types.SimpleNamespace(
        carpeta_workflows=str(KLEM / "comfy-workflows"), comfy_url=f"http://127.0.0.1:{PUERTO_COMFY}",
        orquestador_url=f"http://127.0.0.1:{PUERTO}", workflow_por_defecto="", editor_por_defecto="",
        liberar_tarjeta_despues=True, liberar_ram_despues=True, maximo_por_mensaje=999, modo_ram="auto",
        recargar_modelo_al_terminar=True, modo_mostrar="archivo", minutos_maximos=15)
    return mod.Nucleo(v)


@app.post("/api/estudio/{tipo}")
async def api_estudio(tipo: str, request: Request):
    d = await request.json()
    if tipo not in ("video", "musica", "voz"):
        return JSONResponse({"error": "tipo desconocido"}, status_code=404)
    if tipo == "voz":
        disenar = d.get("accion") == "disenar"
        trabajo = {"id": uuid.uuid4().hex[:8], "tipo": "voz", "hora": ahora(), "estado": "en cola",
                   "texto": (f"Nueva voz '{d.get('nombre', '')}': {d.get('descripcion', '')}" if disenar
                             else f"[{d.get('voz') or 'voz'}] {d.get('texto', '')}")[:200], "archivos": [], "mensaje": ""}
        estudio_trabajos.insert(0, trabajo)

        async def correr_voz():
            trabajo["estado"] = "trabajando"

            def aviso(texto):
                trabajo["mensaje"] = texto
            try:
                if disenar:
                    r = await pedir_voz("/voces/disenar", {"nombre": d.get("nombre"), "descripcion": d.get("descripcion"),
                                                           "idioma": d.get("idioma", "es")}, aviso)
                    trabajo["archivos"].append({"nombre": r["archivo_muestra"], "url": f"/voz/archivo/{r['archivo_muestra']}"})
                    trabajo["mensaje"] = f"voz '{r['nombre']}' guardada: ya puedes usarla"
                else:
                    segs = segmentos_narracion(str(d.get("texto") or ""), str(d.get("voz") or ""))
                    for x in segs:
                        if x["voz"] == str(d.get("voz") or "") and not x.get("estilo"):
                            x["estilo"] = d.get("estilo", "")
                    r = await pedir_voz("/tts", {"segmentos": segs, "idioma": d.get("idioma", "es")}, aviso)
                    trabajo["archivos"].append({"nombre": r["archivo"], "url": f"/voz/archivo/{r['archivo']}"})
                    trabajo["mensaje"] = f"{r['segundos']} s de audio"
                trabajo["estado"] = "listo"
            except Exception as e:
                trabajo["estado"], trabajo["mensaje"] = ("detenido", "Lo detuviste") if trabajo.get("detener") \
                    else ("error", str(e)[:400])
            gestor.evento(f"Estudio: voz {trabajo['estado']}")
        asyncio.create_task(correr_voz())
        del estudio_trabajos[30:]
        return {"ok": True, "trabajo": trabajo}
    if tipo == "video" and str(d.get("motor", "")).lower() in ("h3", "minimax"):
        remaster = str(d.get("remasterizar") or "")
        trabajo = {"id": uuid.uuid4().hex[:8], "tipo": tipo, "hora": ahora(), "estado": "en cola",
                   "texto": ("[H3 remasterizar] " + str(d.get("titulo") or remaster.split("/")[-1])) if remaster
                   else ("[H3 borrador] " if d.get("borrador") else "[H3] ") + (d.get("prompt") or "")[:200],
                   "archivos": [], "mensaje": "", "vr180": bool(d.get("vr180"))}
        estudio_trabajos.insert(0, trabajo)
        img = b""
        if d.get("imagen_b64"):
            try:
                img = base64.b64decode(str(d["imagen_b64"]).split(",", 1)[-1])
            except Exception:
                img = b""
        vid = b""
        if d.get("video_b64"):
            try:
                vid = base64.b64decode(str(d["video_b64"]).split(",", 1)[-1])
            except Exception:
                vid = b""
        if vid:
            trabajo["texto"] = "[H3 cambio de personaje] " + (d.get("reemplazar") or d.get("prompt") or "")[:180]

        async def correr_h3():
            trabajo["estado"] = "trabajando"

            def aviso(texto):
                trabajo["mensaje"] = texto
            try:
                esc = d.get("escenas") or []
                if isinstance(esc, str):
                    esc = [x for x in re.split(r"\n|\|", esc) if x.strip()]
                narracion = str(d.get("narracion") or "").strip()
                previo_modelo = gestor.modelo
                r = await generar_h3(str(d.get("prompt", "")), float(d.get("segundos", 5)), str(d.get("calidad", "normal")),
                                     img, str(d.get("orientacion") or ""), aviso, esc,
                                     voz_ref=str(d.get("voz_personajes") or "").strip(), recargar=not narracion,
                                     loras=d.get("loras") or [], vr180=bool(d.get("vr180")), video_ref=vid,
                                     video_nombre=str(d.get("video_nombre") or "video.mp4"),
                                     reemplazar=str(d.get("reemplazar") or ""),
                                     borrador=bool(d.get("borrador")), remasterizar=remaster,
                                     pasos_refinado=int(d.get("pasos_refinado") or 0))
                if narracion:
                    try:
                        r = await narrar_video(r, narracion, str(d.get("voz_narrador") or ""), str(d.get("idioma") or "es"),
                                               float(d.get("volumen_fondo", 0.35)), aviso)
                    finally:
                        if previo_modelo and gestor.modelo is None:
                            asyncio.create_task(api_cargar_interno(previo_modelo))
                trabajo["archivos"].append({"nombre": r["nombre"], "url": r["url"], "remaster": r.get("remaster", "")})
                trabajo["estado"], trabajo["mensaje"] = "listo", f"{r['detalle']}; total {r['segundos']} s"
            except Exception as e:
                trabajo["estado"], trabajo["mensaje"] = ("detenido", "Lo detuviste") if trabajo.get("detener") \
                    else ("error", str(e)[:400])
                pm = locals().get("previo_modelo")
                if pm and gestor.modelo is None:
                    asyncio.create_task(api_cargar_interno(pm))
            gestor.evento(f"Estudio: video H3 {trabajo['estado']}")
        asyncio.create_task(correr_h3())
        del estudio_trabajos[30:]
        return {"ok": True, "trabajo": trabajo}
    if not puerto_abierto(PUERTO_COMFY):
        res = await asyncio.to_thread(iniciar_servicio, "comfyui")
        gestor.evento(f"comfyui: {res} (para el Estudio)")
    trabajo = {"id": uuid.uuid4().hex[:8], "tipo": tipo, "hora": ahora(), "estado": "en cola",
               "texto": (d.get("prompt") or d.get("estilo") or "")[:200], "archivos": [], "mensaje": ""}
    estudio_trabajos.insert(0, trabajo)

    async def correr():
        for _ in range(90):                    # esperar a que ComfyUI responda (arranque)
            if puerto_abierto(PUERTO_COMFY):
                break
            await asyncio.sleep(2)
        n = _nucleo_comfy()

        async def emisor(ev):
            if ev.get("type") == "status":
                trabajo["mensaje"] = (ev.get("data") or {}).get("description", "")
        trabajo["estado"] = "trabajando"
        try:
            if tipo == "video":
                r = await n.generar_video(str(d.get("prompt", "")), int(d.get("segundos", 5)), str(d.get("calidad", "rapida")),
                                          False, None, emisor, bool(d.get("turbo", True)), bool(d.get("escalar", False)),
                                          str(d.get("imagen") or ""), str(d.get("orientacion") or ""))
            else:
                r = await n.generar_musica(str(d.get("estilo", "")), str(d.get("letra", "")), int(d.get("segundos", 60)),
                                           str(d.get("idioma", "es")), int(d.get("bpm", 120)), str(d.get("tonalidad", "C major")),
                                           None, emisor)
            ok = r.startswith("TAREA COMPLETADA")
            trabajo["estado"] = "listo" if ok else "error"
            trabajo["mensaje"] = trabajo["mensaje"] if ok else r[:400]
            for im in getattr(n, "ultimos", []) or []:
                q = urlencode({"filename": im["filename"], "subfolder": im.get("subfolder", ""), "type": im.get("type", "output")})
                trabajo["archivos"].append({"nombre": im["filename"], "url": f"/comfy/view?{q}"})
        except Exception as e:
            trabajo["estado"], trabajo["mensaje"] = ("detenido", "Lo detuviste") if trabajo.get("detener") \
                else ("error", repr(e)[:400])
        gestor.evento(f"Estudio: {tipo} {trabajo['estado']}")
    asyncio.create_task(correr())
    del estudio_trabajos[30:]
    return {"ok": True, "trabajo": trabajo}


@app.post("/api/entrenar/preparar")
async def api_entrenar_preparar():
    """Deja la tarjeta libre para entrenar: descarga el modelo de texto, apaga ComfyUI e inicia LoRAlab."""
    async with gestor.turno:
        await gestor.descargar()
    await asyncio.to_thread(detener_servicio, "comfyui")
    res = await asyncio.to_thread(iniciar_servicio, "loralab")
    gestor.evento(f"Entrenar: tarjeta libre, LoRAlab {res}")
    return {"ok": not res.startswith("LoRAlab no"), "resultado": res}


@app.post("/api/descargar")
async def api_descargar():
    async with gestor.turno:
        await gestor.descargar()
    return {"ok": True}


TERMINALES = (("cosmic-term", "--"), ("xfce4-terminal", "-x"), ("gnome-terminal", "--"), ("konsole", "-e"), ("x-terminal-emulator", "-e"),
              ("kitty", "--"), ("alacritty", "-e"), ("xterm", "-e"))     # -x/-- : el resto son los argumentos, sin comillas


def hay_escritorio(env: dict) -> bool:
    if WINDOWS:
        return plataforma.hay_sesion_grafica()
    return bool(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))


def abrir_terminal_usuario(comando: str, cwd: Path, motivo: str) -> Path | None:
    """Abre una terminal en el escritorio con el comando a la vista. Solo corre si el usuario aprieta Enter (y pone su
    contrasena si es sudo: nunca pasa por la app ni por el modelo). Deja la salida y el codigo en la carpeta que
    devuelve; None si no hay escritorio (celular, sin pantalla) o terminal."""
    import shlex
    if WINDOWS:
        return _terminal_windows(comando, cwd, motivo)
    term = next(((t, e) for t, e in TERMINALES if shutil.which(t)), None)
    # 02-11: el servicio arranca antes que la sesion: mirar solo os.environ decia "no hay escritorio" con el PC en uso
    env = entorno_grafico()
    if not term or not hay_escritorio(env):
        return None
    d = LOGDIR / "terminal" / uuid.uuid4().hex[:10]
    d.mkdir(parents=True)
    q = shlex.quote
    salida, codigo = q(str(d / "salida.txt")), q(str(d / "codigo"))
    (d / "correr.sh").write_text(f"""#!/usr/bin/env bash
trap '[ -f {codigo} ] || echo cancelado > {codigo}' EXIT     # cerrar la ventana o Ctrl+C = cancelado
cd {q(str(cwd))} || exit 1
printf '\\n  Klem Orchestrator te pide correr esto en el PC (%s):\\n\\n    %s\\n\\n' {q(motivo)} {q(comando)}
read -r -p "  Enter para ejecutarlo (si usa sudo te pide tu contrasena) o Ctrl+C para cancelar... " _ || exit
echo
( {comando} ) 2>&1 | tee {salida}
echo "${{PIPESTATUS[0]}}" > {codigo}
echo
read -r -p "  Listo. Enter para cerrar esta ventana " _
""", encoding="utf-8")
    aparte = ["systemd-run", "--user", "--scope", "--quiet", "--"] if shutil.which("systemd-run") else []
    popen_libre([*aparte, term[0], term[1], "bash", str(d / "correr.sh")], cwd=str(cwd), env=env,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return d


def _terminal_windows(comando: str, cwd: Path, motivo: str) -> Path | None:
    """Lo mismo en Windows: una ventana de PowerShell con el comando a la vista. Si pide ser administrador, el permiso lo
    pregunta Windows (UAC). El comando va en su propio archivo: nada de lo que traiga se mezcla con este guion."""
    if not plataforma.hay_sesion_grafica():
        return None
    d = LOGDIR / "terminal" / uuid.uuid4().hex[:10]
    d.mkdir(parents=True)
    q = lambda x: "'" + str(x).replace("'", "''") + "'"
    (d / "comando.ps1").write_text(comando + "\n", encoding="utf-8-sig")           # con BOM: PowerShell 5.1 lee tildes
    (d / "correr.ps1").write_text(f"""$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Set-Location -LiteralPath {q(cwd)}
Write-Host "`n  Klem Orchestrator te pide correr esto en el PC ($({q(motivo)})):`n"
Get-Content -LiteralPath {q(d / 'comando.ps1')} -Encoding UTF8 | ForEach-Object {{ Write-Host "    $_" }}
$r = Read-Host "`n  Enter para ejecutarlo o escribe n para cancelar"
if ($r) {{ Set-Content -LiteralPath {q(d / 'codigo')} cancelado; exit }}
$global:LASTEXITCODE = 0
& {q(d / 'comando.ps1')} 2>&1 | Tee-Object -Variable salida | Out-Host
$ok = $?; $cod = if ($LASTEXITCODE) {{ $LASTEXITCODE }} elseif ($ok) {{ 0 }} else {{ 1 }}
[IO.File]::WriteAllText({q(d / 'salida.txt')}, ($salida | Out-String))
Set-Content -LiteralPath {q(d / 'codigo')} $cod
Read-Host "`n  Listo. Enter para cerrar esta ventana"
""", encoding="utf-8-sig")
    pr = plataforma.popen_consola([plataforma.powershell(), "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                   str(d / "correr.ps1")], cwd=str(cwd))

    def al_cerrar_ventana():                     # cerrar la ventana sin correrlo = cancelado
        pr.wait()
        if not (d / "codigo").exists():
            (d / "codigo").write_text("cancelado", encoding="utf-8")
    import threading
    threading.Thread(target=al_cerrar_ventana, daemon=True).start()
    return d


def abrir_consola(script: str, *args: str) -> bool:
    """Abre un script del motor (optimizador, comparador) en una terminal visible, con el Python del orquestador.
    Sin escritorio lo corre en segundo plano y deja la salida en registros/<script>.log. Devuelve False si no pudo."""
    cmd = [plataforma.python_actual(), str(KLEM / script), *args]
    if WINDOWS and plataforma.hay_sesion_grafica():
        try:
            plataforma.popen_consola(cmd, cwd=str(KLEM))
            return True
        except OSError as e:
            gestor.evento(f"No pude abrir {script}: {e}")
            return False
    # en su propio scope de systemd: si el servicio del orquestador se reinicia, el optimizador sigue (si no, systemd lo
    # mata junto con todo el grupo del servicio, KillMode=control-group)
    aparte = ["systemd-run", "--user", "--scope", "--quiet", "--"] if shutil.which("systemd-run") else []
    term = next(((t, e) for t, e in TERMINALES if shutil.which(t)), None)
    env = entorno_grafico()
    if term and hay_escritorio(env):
        popen_libre([*aparte, term[0], term[1], *cmd], cwd=str(KLEM), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    try:
        log = open(LOGDIR / (Path(script).stem + ".log"), "w", encoding="utf-8", errors="replace")
        popen_libre([*aparte, *cmd] + (["--auto"] if "--auto" not in args else []), cwd=str(KLEM), stdout=log,
                    stderr=subprocess.STDOUT)
        gestor.evento(f"{Path(script).name}: sin terminal grafica, corre en segundo plano (registros/{Path(script).stem}.log)")
        return True
    except OSError as e:
        gestor.evento(f"No pude abrir {script}: {e}")
        return False


@app.post("/api/optimizar")
async def api_optimizar(request: Request):
    datos = await request.json()
    mid = datos.get("modelo")
    if not mid or mid not in {m["id"] for m in leer_modelos()}:
        return JSONResponse({"error": "modelo desconocido"}, status_code=404)
    aj = leer_config()["ajustes"].get(mid, {})
    # no esperar el turno: si un modelo estaba pensando, el boton parecia no hacer nada.
    # El optimizador mismo pide descargar el modelo antes de medir.
    extra = ["--auto"] if datos.get("auto") else []       # --auto: responde solo a las preguntas (lo usa el panel/IA)
    abrir_consola("motor/optimizar.py", "--modelo", str(mid), "--ctx", str(aj.get("ctx", 32768)), "--kv", aj.get("kv", "q8_0"),
                  *extra)
    gestor.evento(f"Optimizador abierto para {mid}")
    return {"ok": True}


@app.post("/api/comparar")
async def api_comparar(request: Request):
    """Abre el comparador. Opcional {categoria, modelos: "id1,id2", auto: true} para correrlo sin preguntas."""
    try:
        d = await request.json()
    except Exception:
        d = {}
    # sin ventana ni categoria no hay quien la elija: el comparador se cerraba solo y el modelo ya estaba descargado
    if not d.get("categoria") and not hay_escritorio(entorno_grafico()):
        return JSONResponse({"ok": False, "error": "No hay sesion grafica: abre el comparador desde el PC."}, status_code=409)
    async with gestor.turno:
        await gestor.descargar()
    extra = (["--categoria", str(d["categoria"])] if d.get("categoria") else []) + \
            (["--modelos", str(d["modelos"])] if d.get("modelos") else []) + (["--auto"] if d.get("auto") else [])
    ok = abrir_consola("motor/comparar.py", *extra)
    if ok:
        gestor.evento("Comparador abierto")
    return {"ok": ok}


# ---------------------------------------------------------------- servicios externos
def _comfy_windows() -> tuple[Path, Path, list[str]] | None:
    """(python, main.py, argumentos extra) del ComfyUI que haya en Windows: el de windows/instalar-extras.cmd comfyui, el
    portable (python_embeded) o la app de escritorio, que guarda el codigo en un lado y los modelos en otro."""
    base = COMFY_LINUX / "ComfyUI" if (COMFY_LINUX / "python_embeded").is_dir() else COMFY_LINUX
    if (base / "main.py").is_file():
        for py in (os.environ.get("ORQ_COMFY_PY"), python_de(base / ".venv"), python_de(base / "venv"),
                   COMFY_LINUX / "python_embeded" / "python.exe"):
            if py and Path(py).is_file():
                return Path(py), base / "main.py", []
    datos = Path(os.environ.get("APPDATA") or "") / "ComfyUI"
    suya = Path(str(leer_json(datos / "config.json", {}).get("basePath") or datos / "no-hay"))
    for programa in (Path(os.environ.get("LOCALAPPDATA") or "") / "Programs").glob("*omfy*"):
        principal = programa / "resources" / "ComfyUI" / "main.py"
        if principal.is_file() and python_de(suya / ".venv").is_file():
            extra = ["--base-directory", str(suya), "--user-directory", str(suya / "user"),
                     "--input-directory", str(suya / "input"), "--output-directory", str(suya / "output")]
            if (datos / "extra_models_config.yaml").is_file():
                extra += ["--extra-model-paths-config", str(datos / "extra_models_config.yaml")]
            return python_de(suya / ".venv"), principal, extra
    return None


def comando_comfy_local() -> tuple[list[str], str] | None:
    """Comando para arrancar el ComfyUI de ~/ia/ComfyUI (ORQ_COMFY_DIR), con sus modelos extra si hay yaml."""
    extra: list[str] = []
    if WINDOWS:
        hallado = _comfy_windows()
        if not hallado:
            return None
        py, main_py, extra = hallado
    else:
        py, main_py = python_de(COMFY_LINUX / ".venv"), COMFY_LINUX / "main.py"
        if not (py.exists() and main_py.exists()):
            return None
    args = [str(py), "-s", str(main_py), *extra]
    yaml = main_py.with_name("extra_model_paths.yaml")
    if yaml.exists():
        args += ["--extra-model-paths-config", str(yaml)]
    # SageAttention (si esta instalado en su venv): medido 23-10 en la RTX 5060, atencion 1,74x mas rapida.
    # "comfySage": false en orquestador.json lo apaga.
    if leer_config().get("comfySage", True) and _tiene_paquete(py, "sageattention"):
        args.append("--use-sage-attention")
    # ComfyUI no tiene clave y sus nodos corren codigo: solo sale a la red si se pide aparte con "comfyRed": true
    args += ["--listen", "0.0.0.0" if leer_config().get("comfyRed") else "127.0.0.1", "--port", str(PUERTO_COMFY)]
    return args, str(main_py.parent)


def _tiene_paquete(py: Path, nombre: str) -> bool:
    """Si el entorno de ese python trae un paquete, sin tener que abrirlo."""
    raiz = py.parent.parent
    return any(raiz.glob(f"lib/python3*/site-packages/{nombre}")) or any(raiz.glob(f"Lib/site-packages/{nombre}")) \
        or (py.parent / "Lib" / "site-packages" / nombre).is_dir()


def python_freevideo(base: Path) -> str:
    """Python con el que se arranca el ComfyUI de FreeVideo. Lo dice comfy-host.json (<base>/launcher/ en la instalacion
    de ./setup.sh, o <base>/FreeVideo-engine/launcher/). Si no hay, vale orquestador.json -> freevideoPython.
    En Linux se ignoran los python.exe (restos de una instalacion de Windows)."""
    for ruta in (base / "FreeVideo-engine" / "launcher" / "comfy-host.json", base / "launcher" / "comfy-host.json"):
        try:
            py = str(ruta_os(json.loads(ruta.read_text(encoding="utf-8")).get("python") or ""))
        except Exception:
            continue
        if py and Path(py).exists() and (WINDOWS or not py.lower().endswith(".exe")):
            return py
    return str(ruta_os(leer_config().get("freevideoPython") or ""))


def iniciar_servicio(nombre: str) -> str:
    if nombre != "openwebui" and globals().get("modo_estado", {}).get("modo") == "juego":
        return "bloqueado: modo juego activo (sal del modo para usar la tarjeta)"
    if nombre == "openwebui":
        if puerto_abierto(PUERTO_WEBUI):
            return "ya estaba"
        exe = OPENWEBUI_EXE if Path(OPENWEBUI_EXE).exists() else shutil.which("open-webui")
        if not exe:
            return f"no encuentro open-webui ({plataforma.instalador('openwebui', True)})"
        # Carpeta fija (Klem Orchestrator): ahi guarda su clave de sesion; si cambia, te cierra la sesion
        # Open WebUI no necesita la tarjeta (sus embeddings van bien en la CPU): sin esto reserva ~100 MB de VRAM
        entorno = dict(os.environ, CUDA_VISIBLE_DEVICES="-1", USE_CUDA_DOCKER="false")
        if os.environ.get("KLEM_WEBUI_DATA"):
            entorno["DATA_DIR"] = os.environ["KLEM_WEBUI_DATA"]
        servicios["openwebui"] = popen_hijo(
            [exe, "serve", "--port", str(PUERTO_WEBUI)], cwd=str(KLEM), env=entorno,
            stdout=open(LOGDIR / "openwebui.log", "w", encoding="utf-8", errors="replace"), stderr=subprocess.STDOUT)
        return "iniciando"
    if nombre == "comfyui":
        if puerto_abierto(PUERTO_COMFY):
            return "ya estaba"
        directo = comando_comfy_local()
        if not directo:
            return f"no encuentro ComfyUI en {COMFY_LINUX} ({plataforma.instalador('comfyui', True)})"
        args, cwd = directo
        servicios["comfyui"] = popen_hijo(
            args, cwd=cwd,
            stdout=open(LOGDIR / "comfyui.log", "w", encoding="utf-8", errors="replace"), stderr=subprocess.STDOUT)
        return "iniciando"
    if nombre == "loralab":
        if puerto_abierto(PUERTO_LORALAB):
            return "ya estaba"
        base = carpeta_ia("loralabDir", "LoRAlab")
        py = python_servicio("loralab", base)
        if not py.exists():
            return f"LoRAlab no esta instalado (falta {py}): sigue el instalador de LoRAlab en {base}"
        servicios["loralab"] = popen_hijo(
            [str(py), str(base / "scripts" / "launcher.py")], cwd=str(base),
            stdout=open(LOGDIR / "loralab.log", "w", encoding="utf-8", errors="replace"), stderr=subprocess.STDOUT)
        return "iniciando"
    if nombre == "voz":
        if puerto_abierto(PUERTO_VOZ):
            return "ya estaba"
        base = voz_dir()
        py = python_servicio("voz", base)
        if not py.exists() or not (base / "servidor_voz.py").exists():
            return f"La voz no esta instalada en {base} (corre: {plataforma.instalador('voz', True)})"
        nuevo = KLEM / "servicios" / "servidor_voz.py"       # igual que habla: la copia del disco de datos quedaba vieja
        try:
            if nuevo.is_file() and nuevo.read_bytes() != (base / "servidor_voz.py").read_bytes():
                shutil.copy2(nuevo, base / "servidor_voz.py")
        except OSError:
            pass
        servicios["voz"] = popen_hijo(
            [str(py), str(base / "servidor_voz.py")], cwd=str(base), env=dict(os.environ, HF_HOME=str(base / "hf")),
            stdout=open(LOGDIR / "voz.log", "w", encoding="utf-8", errors="replace"), stderr=subprocess.STDOUT)
        return "iniciando"
    if nombre == "habla":
        if puerto_abierto(PUERTO_HABLA):
            return "ya estaba"
        base = habla_dir()
        py = python_servicio("habla", base)
        if not py.exists() or not (base / "servidor_habla.py").exists():
            return f"La voz para conversar no esta instalada en {base} (corre: {plataforma.instalador('habla', True)})"
        nuevo = KLEM / "servicios" / "servidor_habla.py"     # la copia de /mnt/d/IA/habla quedaba vieja tras cada arreglo
        try:
            if nuevo.is_file() and nuevo.read_bytes() != (base / "servidor_habla.py").read_bytes():
                shutil.copy2(nuevo, base / "servidor_habla.py")
        except OSError:
            pass
        servicios["habla"] = popen_hijo(
            [str(py), str(base / "servidor_habla.py")], cwd=str(base),
            env=dict(os.environ, CUDA_VISIBLE_DEVICES="-1", HF_HOME=str(base / "hf"),
                     HABLA_VOZ=str(leer_config().get("hablaVoz", "ef_dora")),
                     HABLA_WHISPER=str(leer_config().get("hablaWhisper", "large-v3-turbo"))),
            stdout=open(LOGDIR / "habla.log", "w", encoding="utf-8", errors="replace"), stderr=subprocess.STDOUT)
        return "iniciando"
    if nombre == "freevideo":
        if puerto_abierto(PUERTO_FREEVIDEO):
            return "ya estaba"
        base = carpeta_ia("freevideoDir", "FreeVideo")
        py = python_freevideo(base)
        if not py or not Path(py).exists():
            return (f"FreeVideo no esta instalado en {base} ({plataforma.instalador('freevideo', True)}, "
                    "o pon freevideoPython en orquestador.json)")
        servicios["freevideo"] = popen_hijo(
            [py, "-u", "-B", str(base / "ComfyUI" / "main.py"), "--listen", "127.0.0.1", "--port", str(PUERTO_FREEVIDEO),
             "--disable-auto-launch", "--disable-all-custom-nodes", "--whitelist-custom-nodes", "FreeVideo"],
            cwd=str(base / "ComfyUI"),
            stdout=open(LOGDIR / "freevideo.log", "w", encoding="utf-8", errors="replace"), stderr=subprocess.STDOUT)
        return "iniciando"
    return "desconocido"


# nombre -> (puerto, nombres de proceso que se pueden cerrar en ese puerto, puertos extra)
PUERTOS_SERVICIO = {
    "habla": (PUERTO_HABLA, ("python",), ()),
    "voz": (PUERTO_VOZ, ("python",), ()),
    "freevideo": (PUERTO_FREEVIDEO, ("python",), ()),
    "openwebui": (PUERTO_WEBUI, ("python", "open-webui"), ()),
    "comfyui": (PUERTO_COMFY, ("python", "comfy"), ()),
    "loralab": (PUERTO_LORALAB, ("python",), (5000,)),     # 5000: el entrenador que abrio el lanzador
}


def detener_servicio(nombre: str) -> str:
    if nombre not in PUERTOS_SERVICIO:
        return "desconocido"
    puerto, procesos, extra = PUERTOS_SERVICIO[nombre]
    p = servicios.pop(nombre, None)
    if p:
        matar_arbol(p)
    for pu in (puerto, *extra):
        matar_por_puerto(pu, procesos)
    return "detenido"


@app.post("/api/servicio")
async def api_servicio(request: Request):
    datos = await request.json()
    nombre, accion = datos.get("nombre"), datos.get("accion")
    if accion == "iniciar":
        res = await asyncio.to_thread(iniciar_servicio, nombre)
        if nombre == "comfyui" and res == "iniciando" and "comfyui" in servicios and datos.get("abrir", True):
            asyncio.create_task(abrir_cuando_responda(f"http://127.0.0.1:{PUERTO_COMFY}", PUERTO_COMFY))
    else:
        res = await asyncio.to_thread(detener_servicio, nombre)
    gestor.evento(f"{nombre}: {res}")
    return {"ok": True, "resultado": res}


@app.get("/api/log")
async def api_log():
    return {"lineas": gestor.leer_log(120)}


@app.post("/api/apagar")
async def api_apagar(request: Request = None):
    """Apaga sin esperar a nadie: aunque un modelo este pensando, se cierra todo al tiro. {"guardar": true} (klem detener)
    guarda antes la memoria del modelo, como hace systemd en Linux: al volver no relee la conversacion."""
    try:
        guardar = bool((await request.json()).get("guardar"))
    except Exception:
        guardar = False
    gestor.evento("Apagando el orquestador")
    autopiloto.parar = True
    if guardar and gestor.proc is not None and not gestor.turno.locked():
        try:
            await asyncio.wait_for(gestor._guardar_memoria(), 18)
        except Exception as e:
            gestor.evento(f"No pude guardar la memoria al cerrar: {type(e).__name__} {e}")

    def matar_todo():
        if gestor.proc is not None:
            matar_arbol(gestor.proc)
        matar_por_puerto(PUERTO_MODELO, ("llama", "python", "strata", "basalt"))
        # se cierra todo lo que abrio el orquestador (nada lo cierra solo al salir si no corre con systemd)
        for n in ("openwebui", "comfyui", "freevideo", "voz", "habla", "loralab"):
            try:
                detener_servicio(n)
            except Exception:
                pass
    try:          # un proceso colgado puede tardar en morir: no se espera mas de 8 s
        await asyncio.wait_for(asyncio.to_thread(matar_todo), 8)
    except Exception:
        pass
    if modo_estado.get("modo") != "normal":      # devolver los programas cerrados y el perfil de energia
        try:
            await salir_de_modo(modo_estado["modo"])
        except Exception:
            pass

    async def salir():
        await asyncio.sleep(0.5)
        os._exit(0)
    asyncio.create_task(salir())
    return {"ok": True}
