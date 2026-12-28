"""Parte de orquestador.py: Estudio: video con MiniMax H3 (FreeVideo).

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

# ---------------------------------------------------------------- Estudio: video y musica desde la app
estudio_trabajos: list[dict] = []


# ---------------------------------------------------------------- MiniMax H3 (FreeVideo)
@app.get("/api/h3/loras")
async def api_h3_loras():
    return {"loras": h3_loras(), "carpeta": str(h3_loras_dir())}


@app.api_route("/h3/{ruta:path}", methods=["GET", "POST"])
async def puerta_h3(ruta: str, request: Request):
    """Acceso a FreeVideo a traves del orquestador (ver videos, subir imagenes)."""
    url = f"http://127.0.0.1:{PUERTO_FREEVIDEO}/{ruta}" + (f"?{request.url.query}" if request.url.query else "")
    cab = {k: v for k, v in request.headers.items() if k.lower() in ("content-type", "accept", "range")}
    try:
        async with httpx.AsyncClient(timeout=300) as cli:
            r = await cli.request(request.method, url, content=await request.body(), headers=cab)
    except Exception as e:
        return JSONResponse({"error": f"FreeVideo no responde: {e}"}, status_code=502)
    tipo = r.headers.get("content-type", "application/octet-stream")
    return Response(content=r.content, status_code=r.status_code, media_type=tipo.split(";")[0],
                    headers={"Cache-Control": "no-cache"})


H3_TAMANOS = {"rapida": (960, 544, True), "normal": (1344, 768, True), "media": (1344, 768, True),
              "alta": (1344, 768, False)}


H3_VR180 = ("vr180sbs Stereoscopic VR180 video shown side by side: the left half is the left-eye view and the right "
            "half is the right-eye view of the same 180-degree scene, nearly identical with a slight horizontal offset. ")


def h3_loras_dir() -> Path:
    return carpeta_ia("freevideoDir", "FreeVideo") / "ComfyUI" / "models" / "loras"


def h3_loras() -> list[str]:
    """LoRAs que ve FreeVideo (nombres relativos a models/loras, con / como ComfyUI)."""
    d = h3_loras_dir()
    if not d.exists():
        return []
    return sorted(f.relative_to(d).as_posix() for f in d.rglob("*.safetensors"))


def h3_lora_de(clave: str) -> str:
    """Busca una LoRA por parte del nombre (ej. 'vr180', 'character_swap')."""
    hallados = [n for n in h3_loras() if clave.lower() in n.lower()]
    hallados.sort(key=lambda n: ("v1.5" not in n, n))          # la version nueva primero
    return hallados[0] if hallados else ""


def ffmpeg_exe() -> str:
    return plataforma.buscar_programa("ffmpeg")


def h3_a_vr180(url: str) -> tuple[str, str]:
    """El LoRA VR180 entrega 21:9 apretado: lo estira a 2:1 y lo nombra *_180_LR.mp4 para que el visor del Quest
    lo reconozca como VR180 3D lado a lado. Devuelve (nombre, url)."""
    from urllib.parse import parse_qs, urlparse
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    base = carpeta_ia("freevideoDir", "FreeVideo") / "ComfyUI" / "output"
    origen = base / q.get("subfolder", "") / q["filename"]
    destino = origen.with_name(origen.stem + "_180_LR.mp4")
    ff = ffmpeg_exe()
    if not ff or not origen.exists():
        return q["filename"], url
    r = subprocess.run([ff, "-y", "-loglevel", "error", "-i", str(origen), "-vf", "scale=iw:iw/2:flags=lanczos,setsar=1",
                        "-c:v", "libx264", "-crf", "16", "-preset", "medium", "-c:a", "copy", str(destino)],
                       capture_output=True, text=True)
    if r.returncode != 0 or not destino.exists():
        return q["filename"], url
    q2 = urlencode({"filename": destino.name, "subfolder": q.get("subfolder", ""), "type": "output"})
    return destino.name, f"/h3/view?{q2}"


def resumen_motor_h3(carpeta: Path, nombre: str = "video.mp4") -> str:
    """Una linea con lo que dice el informe del motor (video.engine.json): tiempo por paso de cada pasada, cuantos
    bloques del modelo quedaron fijos en la RAM, cuanto se leyo del disco por paso y la atencion usada.
    Sirve para ver si liberar RAM, mover el modelo de disco o bajar pasos de verdad ayuda (medido 19-10:
    borrador 384x672 5 s = 8 pasos de 14,5 s, 25/50 bloques fijos, ~1,7 GB del disco por paso, sage2)."""
    f = carpeta / (Path(nombre).stem + ".engine.json")
    if not f.is_file():
        f = next(iter(sorted(carpeta.glob("*.engine.json"))), None)
    d = leer_json(f, {}) if f else {}
    if not d:
        return ""
    partes = []
    for i, ps in enumerate(d.get("sampling_passes") or [], 1):
        pasos = [x for x in ps.get("step_seconds") or [] if x]
        if pasos:
            partes.append(f"{i}a pasada {len(pasos)}×{sum(pasos) / len(pasos):.1f} s")
    of = d.get("offload") or {}
    fijos = of.get("pinned_layer_count")
    if fijos is not None:
        total = (fijos or 0) + int(of.get("streamed_layer_count") or 0)
        partes.append(f"bloques fijos en RAM {fijos}/{total or 50}")
    disco = [((m.get("process_delta") or {}).get("read_bytes") or 0) for m in (d.get("sampling_memory") or {}).get("steps") or []]
    if disco:
        partes.append(f"disco {sum(disco[1:] or disco) / max(1, len(disco[1:] or disco)) / 2**30:.1f} GB/paso")
    at = (d.get("config") or {}).get("attention")
    if at:
        partes.append(f"atencion {at}")
    if d.get("load_seconds"):
        partes.append(f"carga {d['load_seconds']:.0f} s")
    if d.get("decode_save_seconds"):
        partes.append(f"decodificar {d['decode_save_seconds']:.0f} s")
    ram = ((((d.get("first_pass_policy") or {}).get("profile") or {}).get("policy") or {}).get("hardware") or {}).get("ram_available")
    if ram:
        partes.append(f"RAM libre al empezar {ram / 2**30:.1f} GB")
    return "Motor H3: " + " · ".join(partes) if partes else ""


# Despues de un video no se recarga el modelo de texto al tiro: si viene otro video (cola de la noche, varios
# borradores), FreeVideo sigue abierto y caliente (antes se cerraba para dejar entrar al modelo y se volvia a abrir
# para el siguiente: ~30 s de carga + recargar el modelo cada vez). Si el chat lo necesita antes, lo carga solo.
reposo_h3 = {"ultimo": 0.0, "previo": None}


async def _reposo_h3() -> None:
    espera = float(leer_config().get("h3EsperaRecarga", 90))
    await asyncio.sleep(espera + 1)
    if time.monotonic() - reposo_h3["ultimo"] < espera:
        return                                  # hubo otro video despues: esa tarea se encarga
    previo, reposo_h3["previo"] = reposo_h3["previo"], None
    if not previo or gestor.modelo is not None or gestor.turno.locked():
        return                                  # ya hay modelo cargado (lo pidio el chat) o algo esta trabajando
    try:
        await api_cargar_interno(previo)
    except Exception:
        pass
    if gestor.modelo is None and puerto_abierto(PUERTO_FREEVIDEO):
        await asyncio.to_thread(detener_servicio, "freevideo")      # no cupo junto a FreeVideo: se cierra y reintenta
        await asyncio.sleep(3)
        await api_cargar_interno(previo)


def h3_instalado() -> bool:
    base = carpeta_ia("freevideoDir", "FreeVideo")
    py = python_freevideo(base)
    return bool(py) and Path(py).exists() and (base / "ComfyUI" / "main.py").exists()


def _repartir_escenas(escenas: list, n: int, prompt: str) -> list[str]:
    """Una descripcion por parte del video largo. 'prompt' es lo comun (personajes, lugar, estilo)."""
    es = [str(e).strip() for e in (escenas or []) if str(e).strip()]
    if not es:
        return [prompt if not i else f"{prompt}\n\n(Part {i + 1} of {n}: continue the action naturally from the "
                "previous part; do not restart the story.)" for i in range(n)]
    if len(es) > n:
        grupos = [[] for _ in range(n)]
        for i, e in enumerate(es):
            grupos[i * n // len(es)].append(e)
        es = [" ".join(g) for g in grupos]
    elif len(es) < n:
        es = [es[i * len(es) // n] for i in range(n)]
    comun = (prompt or "").strip()
    return [f"{comun}\n\n{e}" if comun and comun not in e else e for e in es]


async def _video_largo_h3(cli, base: str, grafo: dict, segundos: float, prompt: str, escenas, aviso, t0: float,
                          tam: str) -> dict:
    """Video largo con las cadenas de FreeVideo: lo parte en bloques de hasta 15 s que continuan uno a otro
    (con la voz y el sonido empalmados) y al final los une en un solo MP4."""
    from pathlib import PurePosixPath
    rp = await cli.post(f"{base}/freevideo/chain/plan", json={"seconds": segundos})
    if rp.status_code != 200:
        raise RuntimeError("FreeVideo no pudo planear el video largo: " + rp.text[:200])
    n = len(rp.json()["plan"]["blocks"])
    cuerpo = {"node": "1", "prompt": grafo, "seconds": segundos, "texts": _repartir_escenas(escenas or [], n, prompt),
              "seed": grafo["1"]["inputs"]["seed"], "join": True, "client_id": "orquestador"}
    rc = await cli.post(f"{base}/freevideo/chain", json=cuerpo)
    if rc.status_code != 200:
        raise RuntimeError("FreeVideo rechazo el video largo: " + rc.text[:300])
    cid = rc.json()["chain"]["id"]
    detalle = f"{tam}, {segundos:g} s en {n} partes"
    gestor.evento(f"Video largo H3 en marcha ({detalle})")
    fin, ch = time.monotonic() + 8 * 3600, {}
    while time.monotonic() < fin:
        await asyncio.sleep(5)
        try:
            ch = (await cli.get(f"{base}/freevideo/chain/{cid}")).json().get("chain") or {}
        except Exception:
            continue
        if ch.get("state") not in ("queued", "running", "cancelling") and ch.get("output_state") != "joining":
            break
        hechos = sum(1 for b in ch.get("blocks", []) if b.get("state") == "done")
        aviso("Video largo: " + ("uniendo las partes" if ch.get("output_state") == "joining"
                                 else f"parte {min(hechos + 1, n)} de {n}") + f" · {int(time.monotonic() - t0) // 60} min")
    if ch.get("state") != "done" or not ch.get("output"):
        err = ch.get("output_error") or next((b.get("error") for b in ch.get("blocks", []) if b.get("error")), None) \
            or ch.get("state") or "se acabo el tiempo"
        raise RuntimeError(f"El video largo fallo: {err}")
    ruta = str(ch["output"]).replace("\\", "/")
    if "/output/" in ruta:
        ruta = ruta.split("/output/", 1)[1]
    pp = PurePosixPath(ruta)
    q = urlencode({"filename": pp.name, "subfolder": "" if str(pp.parent) == "." else str(pp.parent), "type": "output"})
    try:
        await cli.post(f"{base}/free", json={"unload_models": True, "free_memory": False})
    except Exception:
        pass
    return {"nombre": pp.name, "url": f"/h3/view?{q}", "segundos": int(time.monotonic() - t0), "detalle": detalle}


H3_FASES = {"Loading video VAE": "cargando el decodificador", "Decoding the video": "decodificando el video",
            "Decoding audio": "decodificando el audio", "Loading and decoding audio": "decodificando el audio",
            "Saving decoded video": "guardando el video", "Saving decoded audio": "guardando el audio",
            "Saving MP4 and audio": "guardando el MP4"}


def progreso_h3(desde: float) -> str:
    """Lee el registro del trabajo de FreeVideo que esta corriendo y dice en que va (paso, tiempo que falta)."""
    base = carpeta_ia("freevideoDir", "FreeVideo") / "ComfyUI" / "output" / "FreeVideo"
    try:
        dias = sorted((d for d in base.iterdir() if d.is_dir() and d.name[:2] == "20"), key=lambda d: d.name)[-2:]
        logs = [f for d in dias for j in d.iterdir() if j.is_dir() for f in [j / "video.engine.log"] if f.is_file()]
        logs = [f for f in logs if f.stat().st_mtime >= desde - 5]
        if not logs:
            return ""
        f = max(logs, key=lambda x: x.stat().st_mtime)
        with open(f, "rb") as fh:
            fh.seek(max(0, f.stat().st_size - 200_000))
            lineas = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return ""
    for l in reversed(lineas):
        if '"event"' not in l:
            continue
        try:
            e = json.loads(l)
        except ValueError:
            continue
        ev = e.get("event")
        if ev == "decode_progress" and e.get("total"):
            return f"decodificando el video {e.get('done', 0)}/{e['total']} cuadros"
        if ev == "decode_phase":
            return H3_FASES.get(e.get("phase", ""), str(e.get("phase", "")).lower())
        if ev in ("step", "sampling_progress", "sampling_start") and e.get("total"):
            tot = int(e["total"])
            pasada = "segunda pasada (alta)" if tot <= 4 else "primera pasada"
            hechos = int(e.get("completed_steps") or 0)
            txt = f"{pasada}: paso {min(hechos + (0 if ev == 'step' else 1), tot)} de {tot}"
            falta = e.get("remaining_seconds")
            if falta is None and e.get("estimated_step_seconds"):
                falta = e["estimated_step_seconds"] * (tot - hechos)
            if falta:
                txt += f" · faltan ~{max(1, round(falta / 60))} min" if falta >= 60 else f" · faltan ~{int(falta)} s"
            return txt
        if ev in ("loaded", "model_load_phase", "worker_start", "host_weights_pinned", "prepared_blocks"):
            return "cargando el modelo"
    return ""


async def generar_h3(prompt: str, segundos: float = 5, calidad: str = "normal", imagen: bytes = b"",
                     orientacion: str = "", aviso=lambda texto: None, escenas: list | None = None,
                     voz_ref: str = "", recargar: bool = True, loras: list | None = None, vr180: bool = False,
                     video_ref: bytes = b"", video_nombre: str = "video.mp4", reemplazar: str = "",
                     borrador: bool = False, remasterizar: str = "", pasos_refinado: int = 0) -> dict:
    """Genera un video con MiniMax H3 (FreeVideo). Descarga el modelo de texto y vacia ComfyUI mientras trabaja,
    y al terminar vuelve a cargar el modelo que estaba. Devuelve {nombre, url, segundos, detalle}.
    borrador=True: solo la primera pasada (resolucion chica, rapido); devuelve tambien 'remaster' (ruta del borrador).
    remasterizar='FreeVideo/.../x.mp4': hace SOLO la segunda pasada de ese borrador (mismo prompt, semilla e
    imagenes que tuvo el borrador: los demas parametros se ignoran).
    pasos_refinado: pasos de la 2a pasada (1-3; 0 = h3PasosRefinado de orquestador.json o 3). Es la parte cara:
    ~100 s por paso a 1344x768. Con 2 se ahorran ~1,5-2 min por video; comparar remasterizando el mismo borrador."""
    if not h3_instalado():
        raise RuntimeError("FreeVideo (MiniMax H3) no esta instalado")
    from io import BytesIO
    ancho, alto, dos_pasadas = H3_TAMANOS.get((calidad or "normal").lower(), H3_TAMANOS["normal"])
    if imagen and not orientacion and not video_ref:
        try:
            from PIL import Image
            w, h = Image.open(BytesIO(imagen)).size
            orientacion = "vertical" if h > w * 1.1 else "cuadrada" if h > w * 0.9 else "horizontal"
        except Exception:
            pass
    if orientacion == "vertical":
        ancho, alto = alto, ancho
    elif orientacion == "cuadrada":
        ancho = alto = (ancho + alto) // 2 // 32 * 32
    loras = [dict(l) for l in (loras or []) if isinstance(l, dict) and l.get("nombre")]
    if vr180:                                   # VR180 3D para el Quest: tamano nativo del LoRA (768p, 21:9)
        lv = h3_lora_de("vr180")
        if not lv:
            raise RuntimeError(f"Falta el LoRA VR180 (corre: {plataforma.instalador('loras-h3')})")
        if all(l["nombre"] != lv for l in loras):
            loras.append({"nombre": lv, "fuerza": 1.0})
        ancho, alto, orientacion = 1536, 672, ""
        prompt = H3_VR180 + prompt
        escenas = [H3_VR180 + str(e) for e in (escenas or []) if str(e).strip()]
    if video_ref:                               # cambiar a una persona del video por el personaje de la imagen
        ls = h3_lora_de("character_swap") or h3_lora_de("swap")
        if not ls:
            raise RuntimeError(f"Falta el LoRA de cambio de personaje (corre: {plataforma.instalador('loras-h3')})")
        if not imagen:
            raise RuntimeError("Para cambiar un personaje sube tambien la imagen del personaje nuevo")
        if all(l["nombre"] != ls for l in loras):
            loras.append({"nombre": ls, "fuerza": 1.0})
        quien = (reemplazar or "the main person").strip()
        prompt = (f"Replace {quien} in <Video 1> with the character in <Image 1>. Keep the face, hair, body and "
                  f"clothing of the character in <Image 1>, follow exactly the pose, motion, timing and camera of "
                  f"<Video 1>, and keep the rest of the scene, the lighting and the other people unchanged. "
                  + (prompt or "")).strip()
        segundos = min(float(segundos or 5), 15.0)
        try:                                    # mismo formato que el video original
            import tempfile
            with tempfile.NamedTemporaryFile(delete=False, suffix=Path(video_nombre or "v.mp4").suffix or ".mp4") as tmp:
                tmp.write(video_ref)
            info = (await asyncio.to_thread(
                subprocess.run, [ffmpeg_exe() or "ffmpeg", "-hide_banner", "-i", tmp.name], capture_output=True,
                text=True, errors="replace")).stderr
            Path(tmp.name).unlink(missing_ok=True)
            mm = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", info)
            vw, vh = int(mm.group(1)), int(mm.group(2))
            if re.search(r"rotat\w*\D{0,25}-?(90|270)", info):    # video del celular grabado de pie
                vw, vh = vh, vw
            if vh > vw * 1.1:
                ancho, alto = alto, ancho
            elif vh > vw * 0.9:
                ancho = alto = (ancho + alto) // 2 // 32 * 32
        except Exception:
            pass
    segundos = max(2.0, min(120.0, float(segundos or 5)))      # mas de 15 s: partes que continuan una a otra
    remasterizar = str(remasterizar or "").strip().replace("\\", "/")
    if remasterizar:                            # el borrador ya trae todo: prompt, semilla, tamano, imagenes, LoRAs
        imagen, video_ref, voz_ref, loras, escenas = b"", b"", "", [], []
        if ".." in remasterizar or not remasterizar.startswith("FreeVideo/"):
            raise RuntimeError("Eso no es un borrador de FreeVideo")
        # FreeVideo usa el prompt, tamano y semilla guardados en el borrador, pero ComfyUI igual valida que
        # vengan llenos: se copian del borrador para que no lo rechace.
        carpeta = (carpeta_ia("freevideoDir", "FreeVideo") / "ComfyUI" / "output" / remasterizar).parent
        req = leer_json(carpeta / "comfy-request.json", {})
        if not isinstance(req, dict) or req.get("preview") is not True or req.get("status") != "complete":
            raise RuntimeError("Ese video no es un borrador terminado (o ya no esta)")
        try:
            prompt = (carpeta / "prompt.txt").read_text(encoding="utf-8")
        except OSError:
            prompt = prompt or ""
        if not prompt.strip():
            raise RuntimeError("Al borrador le falta su prompt.txt")
        geo = req.get("geometry") or {}
        ancho, alto = int(geo.get("width") or ancho), int(geo.get("height") or alto)
        segundos = float(geo.get("requested_seconds") or geo.get("seconds") or segundos)
        dos_pasadas, borrador = True, False
    if borrador:
        if segundos > 15:
            raise RuntimeError("El borrador es para videos de hasta 15 s (los largos se hacen por partes, sin borrador)")
        if not dos_pasadas:
            ancho, alto, dos_pasadas = ancho, alto, True       # calidad "alta" no tiene borrador: usa dos pasadas
    base = f"http://127.0.0.1:{PUERTO_FREEVIDEO}"
    t0 = time.monotonic()
    await gestor.turno.tomar("freevideo")
    previo = gestor.modelo
    try:
        aviso("Liberando la tarjeta y la RAM...")
        if previo:
            gestor.evento(f"Video H3: descargo {previo['nombre']}")
            await gestor.descargar()
        if puerto_abierto(PUERTO_COMFY):          # ComfyUI normal: que suelte tarjeta y RAM (H3 usa ~16 GB de RAM)
            try:
                async with httpx.AsyncClient(timeout=15) as cli:
                    await cli.post(f"http://127.0.0.1:{PUERTO_COMFY}/free", json={"unload_models": True, "free_memory": True})
            except Exception:
                pass
        if not puerto_abierto(PUERTO_FREEVIDEO):
            aviso("Iniciando FreeVideo...")
            res = await asyncio.to_thread(iniciar_servicio, "freevideo")
            if res.startswith("FreeVideo no"):
                raise RuntimeError(res)
            for _ in range(150):
                if puerto_abierto(PUERTO_FREEVIDEO):
                    break
                await asyncio.sleep(2)
            else:
                raise RuntimeError("FreeVideo no arranco en 5 minutos (mira orquestador/registros/freevideo.log)")
            await asyncio.sleep(3)
        async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=10)) as cli:
            grafo = {"1": {"class_type": "FreeVideoGenerate", "inputs": {
                "text": prompt, "width": ancho, "height": alto, "seconds": segundos,
                "seed": int(req.get("seed")) if remasterizar and str(req.get("seed", "")).isdigit()
                        else int.from_bytes(os.urandom(4), "big"), "two_pass": dos_pasadas, "base_steps": 8,
                "refine_steps": max(1, min(3, int(pasos_refinado or leer_config().get("h3PasosRefinado", 3) or 3))),
                "force_regenerate": False, "preview": bool(borrador and not remasterizar), "refine_from": remasterizar,
                "continue_from": "", "frames": 0,
                "first_frame_reference": False, "voice_reference": False, "hide_tail": False}}}
            if imagen:
                r = await cli.post(f"{base}/upload/image", data={"overwrite": "true", "type": "input"},
                                   files={"image": (f"h3_{uuid.uuid4().hex[:8]}.png", imagen, "image/png")})
                r.raise_for_status()
                sub = r.json()
                grafo["2"] = {"class_type": "LoadImage",
                              "inputs": {"image": (sub["subfolder"] + "/" if sub.get("subfolder") else "") + sub["name"]}}
                grafo["1"]["inputs"]["first"] = ["2", 0]
            voces = parsear_voces_personajes(voz_ref)
            if voces and not video_ref:                            # personajes con voces guardadas (referencias de FreeVideo; experimental)
                filas, frases = [], []
                if imagen:                       # FreeVideo no mezcla "primer cuadro" con referencias: la imagen pasa a referencia
                    nombre_img = grafo["2"]["inputs"]["image"]
                    grafo.pop("2", None)
                    grafo["1"]["inputs"].pop("first", None)
                    filas.append({"file": nombre_img, "role": "reference"})
                    frases.append("The characters and the scene look exactly like <Image 1>.")
                for n, (personaje, voz) in enumerate(voces, 1):
                    archivo = next((f for f in (voz_dir() / "voces").glob(f"{voz}.*") if f.suffix.lower() in EXT_AUDIO), None)
                    if not archivo:
                        raise RuntimeError(f"no existe la voz '{voz}' (crea o clona una en el Estudio)")
                    r = await cli.post(f"{base}/upload/image", data={"overwrite": "true", "type": "input"},
                                       files={"image": (f"voz_{voz}{archivo.suffix.lower()}", archivo.read_bytes(),
                                                        "application/octet-stream")})
                    r.raise_for_status()
                    sub = r.json()
                    filas.append({"file": (sub["subfolder"] + "/" if sub.get("subfolder") else "") + sub["name"],
                                  "role": "reference"})
                    frases.append(f"{personaje} speaks with the voice of <Audio {n}> (same timbre and accent)." if personaje
                                  else f"The character who speaks uses the voice of <Audio {n}>.")
                grafo["4"] = {"class_type": "FreeVideoMedia", "inputs": {"assets": json.dumps(filas)}}
                grafo["1"]["inputs"]["media"] = ["4", 0]
                grafo["1"]["inputs"]["text"] = " ".join(frases) + "\n\n" + grafo["1"]["inputs"]["text"]
            if video_ref:                        # cambio de personaje: el video y la imagen van como referencias
                nombre_img = grafo["2"]["inputs"]["image"]
                grafo.pop("2", None)
                grafo["1"]["inputs"].pop("first", None)
                ext = Path(video_nombre or "video.mp4").suffix.lower() or ".mp4"
                r = await cli.post(f"{base}/upload/image", data={"overwrite": "true", "type": "input"},
                                   files={"image": (f"h3v_{uuid.uuid4().hex[:8]}{ext}", video_ref, "application/octet-stream")})
                r.raise_for_status()
                sub = r.json()
                filas = [{"file": (sub["subfolder"] + "/" if sub.get("subfolder") else "") + sub["name"], "role": "reference"},
                         {"file": nombre_img, "role": "reference"}]
                grafo["4"] = {"class_type": "FreeVideoMedia", "inputs": {"assets": json.dumps(filas)}}
                grafo["1"]["inputs"]["media"] = ["4", 0]
            if loras:
                disponibles = set(h3_loras())
                faltan = [l["nombre"] for l in loras if l["nombre"] not in disponibles]
                if faltan:
                    raise RuntimeError("No encuentro estas LoRAs en FreeVideo: " + ", ".join(faltan))
                grafo["5"] = {"class_type": "FreeVideoLoRAStack", "inputs": {"adapters": json.dumps(
                    [{"name": l["nombre"], "strength": float(l.get("fuerza", 1.0))} for l in loras])}}
                grafo["1"]["inputs"]["loras"] = ["5", 0]
            extra = (", cambio de personaje" if video_ref else "") + (", VR180" if vr180 else "") + \
                    (f", {len(loras)} LoRA" if loras else "")
            if segundos > 15:
                res = await _video_largo_h3(cli, base, grafo, segundos, prompt, escenas, aviso, t0,
                                            f"{ancho}x{alto}" + (", desde imagen" if imagen else "") + extra)
                if vr180:
                    aviso("Preparando el video para el Quest...")
                    res["nombre"], res["url"] = await asyncio.to_thread(h3_a_vr180, res["url"])
                return res
            r = await cli.post(f"{base}/prompt", json={"prompt": grafo, "client_id": "orquestador"})
            if r.status_code != 200:
                raise RuntimeError(f"FreeVideo rechazo el trabajo: {r.text[:300]}")
            pid = r.json()["prompt_id"]
            detalle = f"{ancho}x{alto}, {segundos:g} s" + (", desde imagen" if imagen and not video_ref else "") + \
                      ("" if dos_pasadas else ", una pasada") + extra
            if borrador:
                detalle = "BORRADOR (primera pasada, resolucion reducida), " + detalle
            if remasterizar:
                detalle = "remasterizado del borrador " + remasterizar.split("/")[-2][:8]
            gestor.evento(f"Video H3 en marcha ({detalle})")
            fin = time.monotonic() + 45 * 60
            inicio_reloj = time.time()
            h = None
            while time.monotonic() < fin:
                await asyncio.sleep(3)
                try:
                    h = (await cli.get(f"{base}/history/{pid}")).json().get(pid)
                except Exception:
                    continue
                st = (h or {}).get("status") or {}
                if h and (h.get("outputs") or st.get("completed") or st.get("status_str") == "error"):
                    break
                prog = await asyncio.to_thread(progreso_h3, inicio_reloj)
                que = "Remasterizando" if remasterizar else "Borrador" if borrador else "Generando con MiniMax H3"
                aviso(f"{que}: {prog} · {int(time.monotonic() - t0) // 60} min" if prog
                      else f"{que}... {int(time.monotonic() - t0)} s")
            st = (h or {}).get("status") or {}
            if st.get("status_str") == "error" or not h:
                msgs = [m[1].get("exception_message", "") for m in st.get("messages", []) if m and m[0] == "execution_error"]
                raise RuntimeError("FreeVideo fallo: " + (msgs[0][:300] if msgs else "se acabo el tiempo"))
            sal = (h.get("outputs") or {}).get("1") or {}
            vids = sal.get("images") or sal.get("videos") or []
            if not vids:
                raise RuntimeError("FreeVideo termino sin video")
            v = vids[0]
            try:
                carpeta_v = carpeta_ia("freevideoDir", "FreeVideo") / "ComfyUI" / "output" / str(v.get("subfolder", ""))
                linea = await asyncio.to_thread(resumen_motor_h3, carpeta_v, v["filename"])
                if linea:
                    gestor.evento(linea)
            except Exception as e:
                gestor.evento(f"No pude leer el informe del motor H3: {e}")
            resumen = (sal.get("freevideo_summary") or [{}])[0]
            q = urlencode({"filename": v["filename"], "subfolder": v.get("subfolder", ""), "type": v.get("type", "output")})
            try:                                 # que suelte la tarjeta para el modelo de texto
                await cli.post(f"{base}/free", json={"unload_models": True, "free_memory": False})
            except Exception:
                pass
        gen = resumen.get("sample_seconds")
        res = {"nombre": v["filename"], "url": f"/h3/view?{q}", "segundos": int(time.monotonic() - t0),
               "detalle": detalle + (f", generacion {int(gen)} s" if gen else "")}
        if borrador and not remasterizar:
            res["remaster"] = (v.get("subfolder", "").replace("\\", "/").strip("/") + "/" + v["filename"]).lstrip("/")
            return res                           # el borrador queda tal cual (VR180 se prepara al remasterizar)
        if vr180:
            aviso("Preparando el video para el Quest...")
            res["nombre"], res["url"] = await asyncio.to_thread(h3_a_vr180, res["url"])
        return res
    finally:
        gestor.turno.soltar()
        reposo_h3["ultimo"] = time.monotonic()
        if previo and recargar:
            reposo_h3["previo"] = previo
        if recargar and reposo_h3["previo"]:
            asyncio.create_task(_reposo_h3())
