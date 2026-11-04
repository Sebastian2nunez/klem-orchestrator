"""Parte de orquestador.py: Voz (Qwen3-TTS), habla (Whisper/Kokoro) y Galeria.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

# ---------------------------------------------------------------- Voz (Qwen3-TTS)
VOCES_PREDEFINIDAS = ["Vivian", "Serena", "Uncle_Fu", "Dylan", "Eric", "Ryan", "Aiden", "Ono_Anna", "Sohee"]
EXT_AUDIO = (".wav", ".flac", ".ogg", ".mp3")


def habla_dir() -> Path:
    return carpeta_ia("hablaDir", "habla")


@app.api_route("/v1/audio/{ruta:path}", methods=["GET", "POST"])
async def puerta_habla(ruta: str, request: Request):
    """Voz para conversar (como la API de OpenAI): la app u Open WebUI mandan aqui el microfono (transcriptions)
    y piden leer en voz alta (speech). Corre en la CPU, asi no toca la tarjeta del modelo de texto."""
    if not puerto_abierto(PUERTO_HABLA):
        res = await asyncio.to_thread(iniciar_servicio, "habla")
        if res.startswith("La voz"):
            return JSONResponse({"error": {"message": res}}, status_code=503)
        for _ in range(60):
            if puerto_abierto(PUERTO_HABLA):
                break
            await asyncio.sleep(1)
    try:
        async with httpx.AsyncClient(timeout=180) as cli:
            r = await cli.request(request.method, f"http://127.0.0.1:{PUERTO_HABLA}/v1/audio/{ruta}",
                                  content=await request.body(),
                                  headers={k: v for k, v in request.headers.items() if k.lower() == "content-type"})
    except Exception as e:
        return JSONResponse({"error": {"message": f"la voz no responde: {e}"}}, status_code=502)
    return Response(content=r.content, status_code=r.status_code, media_type=r.headers.get("content-type", "").split(";")[0])


def voz_dir() -> Path:
    return carpeta_ia("vozDir", "voz")


@app.api_route("/voz/{ruta:path}", methods=["GET", "POST"])
async def puerta_voz(ruta: str, request: Request):
    """Archivos de voz generados (y muestras de voces) a traves del orquestador. Sin el servidor, lee del disco."""
    if request.method == "GET" and ruta.startswith("archivo/"):
        nombre = Path(ruta.split("/", 1)[1]).name
        for d in (voz_dir() / "salidas", voz_dir() / "voces"):
            if (d / nombre).exists():
                return FileResponse(d / nombre)
        return JSONResponse({"error": "no existe"}, status_code=404)
    url = f"http://127.0.0.1:{PUERTO_VOZ}/{ruta}"
    try:
        async with httpx.AsyncClient(timeout=120) as cli:
            r = await cli.request(request.method, url, content=await request.body(),
                                  headers={k: v for k, v in request.headers.items() if k.lower() == "content-type"})
    except Exception as e:
        return JSONResponse({"error": f"el servidor de voz no responde: {e}"}, status_code=502)
    return Response(content=r.content, status_code=r.status_code, media_type=r.headers.get("content-type", "").split(";")[0])


@app.get("/api/voz/voces")
async def api_voz_voces():
    d = voz_dir() / "voces"
    propias = []
    if d.exists():
        for f in sorted(d.iterdir()):
            if f.suffix.lower() in EXT_AUDIO:
                info = leer_json(d / f"{f.stem}.json", {})
                propias.append({"nombre": f.stem, "texto": bool(info.get("texto")), "descripcion": info.get("descripcion", ""),
                                "muestra": f"/voz/archivo/{f.name}"})
    instalada = python_servicio("voz", voz_dir()).exists() and (voz_dir() / "servidor_voz.py").exists()
    return {"instalada": instalada, "predefinidas": VOCES_PREDEFINIDAS, "propias": propias}


@app.post("/api/voz/leer")
async def api_voz_leer(request: Request):
    """Lee un texto del chat con Qwen3-TTS (la voz del Estudio) y devuelve la URL del audio. Usa la tarjeta grafica:
    descarga el modelo de texto un momento y lo vuelve a cargar, igual que 'Generar voz'."""
    d = await request.json()
    texto = " ".join(str(d.get("texto") or "").split())[:3000]
    if not texto:
        return JSONResponse({"error": "Falta el texto."}, status_code=400)
    segs = segmentos_narracion(texto, str(d.get("voz") or ""))
    try:
        r = await pedir_voz("/tts", {"segmentos": segs, "idioma": str(d.get("idioma") or "es")})
    except Exception as e:
        return JSONResponse({"error": str(e)[:300]}, status_code=503)
    return {"url": f"/voz/archivo/{r['archivo']}", "segundos": r.get("segundos")}


@app.post("/api/voz/subir")
async def api_voz_subir(request: Request):
    """Guarda una voz para clonar: audio (data URL base64), nombre y, si se sabe, el texto exacto que dice."""
    d = await request.json()
    nombre = re.sub(r"[^\w\- ]", "", str(d.get("nombre") or "")).strip().replace(" ", "_")[:40]
    if not nombre or nombre in VOCES_PREDEFINIDAS:
        return JSONResponse({"error": "elige otro nombre para la voz"}, status_code=400)
    dato = str(d.get("audio_b64") or "")
    tipo = dato.split(";", 1)[0].split(":", 1)[-1].lower() if dato.startswith("data:") else ""
    ext = {"audio/wav": ".wav", "audio/x-wav": ".wav", "audio/wave": ".wav", "audio/mpeg": ".mp3", "audio/mp3": ".mp3",
           "audio/ogg": ".ogg", "audio/flac": ".flac", "audio/x-flac": ".flac"}.get(tipo)
    if not ext:
        return JSONResponse({"error": f"formato no soportado ({tipo or 'desconocido'}): usa WAV, MP3, OGG o FLAC"},
                            status_code=400)
    carpeta = voz_dir() / "voces"
    carpeta.mkdir(parents=True, exist_ok=True)
    otras = [f for f in carpeta.glob(f"{nombre}.*") if f.suffix.lower() in EXT_AUDIO and f.suffix.lower() != ext]
    if otras:
        return JSONResponse({"error": f"ya existe una voz '{nombre}' en otro formato; usa otro nombre"}, status_code=400)
    try:
        datos = base64.b64decode(dato.split(",", 1)[-1])
    except Exception:
        return JSONResponse({"error": "audio danado"}, status_code=400)
    (carpeta / f"{nombre}{ext}").write_bytes(datos)
    escribir_json(carpeta / f"{nombre}.json", {"texto": str(d.get("texto") or "").strip(), "descripcion": "clonada"})
    gestor.evento(f"Voz guardada: {nombre}")
    return {"ok": True, "nombre": nombre}


reposo_voz: dict = {"ultimo": 0.0, "previo": None, "en_uso": 0}
ESPERA_VOZ = 45


async def liberar_voz() -> None:
    """Cierra el servidor de voz: aunque descargue el modelo, Python+CUDA siguen ocupando ~0,5 GB de VRAM.
    Volver a abrirlo tarda unos segundos."""
    if puerto_abierto(PUERTO_VOZ):
        await asyncio.to_thread(detener_servicio, "voz")


async def liberar_freevideo() -> None:
    """FreeVideo abierto guarda ~0,5 GB de VRAM y varios GB de RAM aunque no genere. Se cierra al volver al
    modelo de texto, salvo que 'mantenerFreeVideo' este activo en la configuracion (videos seguidos mas rapidos)."""
    if puerto_abierto(PUERTO_FREEVIDEO) and not leer_config().get("mantenerFreeVideo"):
        await asyncio.to_thread(detener_servicio, "freevideo")


async def _reposo_voz() -> None:
    await asyncio.sleep(ESPERA_VOZ + 1)
    # hay una voz trabajando o hubo otra despues: esa se encarga. Antes solo se miraba la hora en que TERMINO la ultima,
    # y una voz de mas de 45 s era apagada a la mitad por la tarea de la voz anterior.
    if reposo_voz["en_uso"] or time.monotonic() - reposo_voz["ultimo"] < ESPERA_VOZ:
        return
    previo, reposo_voz["previo"] = reposo_voz["previo"], None
    await liberar_voz()
    if previo and gestor.modelo is None:
        await api_cargar_interno(previo)


async def pedir_voz(ruta: str, cuerpo: dict, aviso=lambda t: None) -> dict:
    """Usa el servidor de voz con la tarjeta libre: descarga el modelo de texto y lo vuelve a cargar al final."""
    reposo_voz["en_uso"] += 1
    reposo_voz["ultimo"] = time.monotonic()
    try:
        await gestor.turno.tomar("voz")
    except BaseException:
        reposo_voz["en_uso"] -= 1
        raise
    previo = gestor.modelo or reposo_voz.get("previo")
    try:
        aviso("Liberando la tarjeta...")
        if previo:
            await gestor.descargar()
        for puerto in (PUERTO_COMFY, PUERTO_FREEVIDEO):
            if puerto_abierto(puerto):
                try:
                    async with httpx.AsyncClient(timeout=15) as cli:
                        await cli.post(f"http://127.0.0.1:{puerto}/free", json={"unload_models": True, "free_memory": False})
                except Exception:
                    pass
        if not puerto_abierto(PUERTO_VOZ):
            aviso("Iniciando el servidor de voz...")
            res = await asyncio.to_thread(iniciar_servicio, "voz")
            if res.startswith("La voz no"):
                raise RuntimeError(res)
            for _ in range(120):
                if puerto_abierto(PUERTO_VOZ):
                    break
                await asyncio.sleep(2)
            else:
                raise RuntimeError("el servidor de voz no arranco (mira orquestador/registros/voz.log)")
        aviso("Generando la voz...")
        async with httpx.AsyncClient(timeout=httpx.Timeout(1800, connect=10)) as cli:
            r = await cli.post(f"http://127.0.0.1:{PUERTO_VOZ}{ruta}", json=cuerpo)
            if r.status_code != 200:
                try:
                    det = r.json().get("detail") or r.text
                except Exception:
                    det = r.text
                raise RuntimeError(str(det)[:300])
            res = r.json()
        return res
    finally:
        gestor.turno.soltar()
        # la voz queda cargada un rato (otra frase seguida sale al tiro); despues se libera y vuelve el modelo de texto
        reposo_voz["en_uso"] -= 1
        reposo_voz["ultimo"] = time.monotonic()
        if previo:
            reposo_voz["previo"] = previo
        asyncio.create_task(_reposo_voz())


def parsear_voces_personajes(txt: str) -> list:
    """'Alicia=voz_a, Bruno=voz_b' o 'voz_a' -> [(personaje o '', voz)]. Solo voces guardadas."""
    out = []
    for parte in re.split(r"[,;\n]", txt or ""):
        parte = parte.strip()
        if not parte:
            continue
        if "=" in parte or ":" in parte:
            personaje, voz = re.split(r"[=:]", parte, maxsplit=1)
            out.append((personaje.strip(), voz.strip()))
        else:
            out.append(("", parte))
    return out[:6]


def segmentos_narracion(texto: str, voz_defecto: str) -> list:
    """Lineas 'voz: texto' usan esa voz (guardada o predefinida); el resto, la del narrador. 'voz (emocion): texto'
    o 'voz@emocion: texto' le pone estilo (en las clonadas elige la muestra goku_latino@grito)."""
    conocidas = {v.lower(): v for v in VOCES_PREDEFINIDAS}
    d = voz_dir() / "voces"
    if d.exists():
        conocidas.update({f.stem.lower(): f.stem for f in d.iterdir() if f.suffix.lower() in EXT_AUDIO and "@" not in f.stem})
    segs = []
    for linea in (texto or "").splitlines():
        if not linea.strip():
            continue
        m = re.match(r"^\s*\[?([\w\-]+)(?:\s*(?:@|\()\s*([^):\]]+?)\s*\)?)?\]?\s*:\s*(.+)$", linea)
        if m and m.group(1).lower() in conocidas:
            segs.append({"texto": m.group(3).strip(), "voz": conocidas[m.group(1).lower()]})
            if m.group(2):
                segs[-1]["estilo"] = m.group(2).strip()
        elif segs and segs[-1].get("_libre"):
            segs[-1]["texto"] += " " + linea.strip()
        else:
            segs.append({"texto": linea.strip(), "voz": voz_defecto, "_libre": True})
    for x in segs:
        x.pop("_libre", None)
    return segs


async def narrar_video(r: dict, texto: str, voz: str, idioma: str, volumen_fondo: float, aviso) -> dict:
    """Genera la narracion con la voz elegida y la pone sobre el video (el sonido original queda de fondo)."""
    from urllib.parse import parse_qsl, urlsplit
    q = dict(parse_qsl(urlsplit(r["url"]).query))
    video = carpeta_ia("freevideoDir", "FreeVideo") / "ComfyUI" / "output" / q.get("subfolder", "") / q["filename"]
    aviso("Grabando la narracion...")
    n = await pedir_voz("/tts", {"segmentos": segmentos_narracion(texto, voz), "idioma": idioma}, aviso)
    aviso("Uniendo la narracion con el video...")
    async with httpx.AsyncClient(timeout=600) as cli:
        m = await cli.post(f"http://127.0.0.1:{PUERTO_VOZ}/mezclar",
                           json={"video": str(video), "voz": n["archivo"], "volumen_fondo": volumen_fondo})
    if m.status_code != 200:
        raise RuntimeError("no pude unir la narracion: " + m.text[:300])
    archivo = m.json()["archivo"]
    return dict(r, nombre=archivo, url=f"/voz/archivo/{archivo}", detalle=r["detalle"] + f", narrado ({n['segundos']} s de voz)")


# ---------------------------------------------------------------- Galeria: todo lo generado
EXT_GALERIA = {".glb": "3d", ".png": "imagen", ".jpg": "imagen", ".jpeg": "imagen", ".webp": "imagen", ".mp4": "video", ".webm": "video",
               ".wav": "audio", ".mp3": "audio", ".flac": "audio", ".ogg": "audio"}
GALERIA_JSON = LOGDIR / "galeria.json"
_galeria = {"t": 0.0, "items": []}
_registrados: set = set()


def raices_galeria() -> dict:
    r = {"comfy": COMFY_LINUX / "output"}
    r["h3"] = carpeta_ia("freevideoDir", "FreeVideo") / "ComfyUI" / "output"
    r["voz"] = voz_dir() / "salidas"
    r["medios"] = carpeta_ia("mediosDir", "medios")
    return {k: v for k, v in r.items() if v and v.exists()}


def clave_de_url(url: str) -> str:
    """'/comfy/view?...' '/h3/view?...' '/voz/archivo/x' -> 'raiz/ruta' de la galeria."""
    from urllib.parse import parse_qsl, urlsplit
    u = urlsplit(url or "")
    if u.path.startswith("/voz/archivo/"):
        return "voz/" + u.path.rsplit("/", 1)[-1]
    q = dict(parse_qsl(u.query))
    raiz = "h3" if u.path.startswith("/h3/") else "comfy"
    if q.get("type", "output") != "output" or not q.get("filename"):
        return ""
    return f"{raiz}/" + (q["subfolder"].strip("/") + "/" if q.get("subfolder") else "") + q["filename"]


def registrar_trabajos_listos() -> None:
    """Guarda el texto (prompt) de lo que salio del Estudio o del chat, para mostrarlo en la galeria."""
    nuevos = [t for t in estudio_trabajos if t.get("estado") == "listo" and t["id"] not in _registrados and t.get("archivos")]
    if not nuevos:
        return
    datos = leer_json(GALERIA_JSON, {})
    for t in nuevos:
        _registrados.add(t["id"])
        for a in t["archivos"]:
            k = clave_de_url(a.get("url", ""))
            if k:
                datos[k] = {"texto": t.get("texto", ""), "tipo": t.get("tipo", ""), "hora": t.get("hora", "")}
    escribir_json(GALERIA_JSON, datos)


def escanear_galeria() -> list:
    if time.time() - _galeria["t"] < 15:
        return _galeria["items"]
    items = []
    for raiz, d in raices_galeria().items():
        for f in d.rglob("*"):
            tipo = EXT_GALERIA.get(f.suffix.lower())
            if not tipo or f.name.startswith("_") or "_papelera" in f.parts or "_tmp" in f.parts or "_subidos" in f.parts or not f.is_file():
                continue
            if raiz == "h3" and ("preview" in f.name.lower() or f.parent.name == "chains"):
                continue
            try:
                st = f.stat()
            except OSError:
                continue
            items.append({"raiz": raiz, "ruta": f.relative_to(d).as_posix(), "tipo": tipo, "nombre": f.name,
                          "fecha": st.st_mtime, "tamano": st.st_size})
    items.sort(key=lambda x: -x["fecha"])
    _galeria.update(t=time.time(), items=items)
    return items


def _archivo_galeria(raiz: str, ruta: str) -> Path | None:
    base = raices_galeria().get(raiz)
    if not base:
        return None
    f = (base / ruta).resolve()
    try:
        f.relative_to(base.resolve())
    except ValueError:
        return None
    return f if f.is_file() else None


@app.get("/api/galeria")
async def api_galeria(tipo: str = "", q: str = "", desde: int = 0, cuantos: int = 60, dias: float = 0):
    registrar_trabajos_listos()
    items = await asyncio.to_thread(escanear_galeria)
    textos = leer_json(GALERIA_JSON, {})
    q = (q or "").lower().strip()
    sal = []
    for it in items:
        if tipo and it["tipo"] != tipo:
            continue
        if dias and it["fecha"] < time.time() - dias * 86400:
            continue
        txt = (textos.get(f"{it['raiz']}/{it['ruta']}") or {}).get("texto", "")
        if q and q not in it["nombre"].lower() and q not in txt.lower():
            continue
        sal.append(dict(it, texto=txt, url=f"/galeria/{it['raiz']}/{it['ruta']}"))
    return {"total": len(sal), "items": sal[desde:desde + max(1, min(200, cuantos))]}


@app.post("/api/galeria/borrar")
async def api_galeria_borrar(request: Request):
    """Mueve archivos de la galeria a <carpeta>/_papelera (se puede recuperar; el usuario la vacia cuando quiera).
    Acepta {raiz, ruta} o {items: [{raiz, ruta}, ...]} para borrar varios de una vez."""
    d = await request.json()
    pedidos = d.get("items") if isinstance(d.get("items"), list) else [d]
    movidos, fallidos = 0, []
    for p in pedidos:
        raiz, ruta = str((p or {}).get("raiz", "")), str((p or {}).get("ruta", ""))
        f = _archivo_galeria(raiz, ruta)
        if not f:
            fallidos.append(ruta)
            continue
        papelera = raices_galeria()[raiz] / "_papelera"
        papelera.mkdir(exist_ok=True)
        destino = papelera / f.name
        if destino.exists():
            destino = papelera / f"{f.stem}_{time.time_ns()}{f.suffix}"
        shutil.move(str(f), str(destino))
        movidos += 1
    _galeria["t"] = 0.0
    if not movidos:
        return JSONResponse({"error": "no existe", "fallidos": fallidos}, status_code=404)
    return {"ok": True, "movidos": movidos, "fallidos": fallidos}


@app.get("/api/galeria/info")
async def api_galeria_info(raiz: str, ruta: str):
    """Prompt de una imagen de ComfyUI (va guardado dentro del PNG)."""
    texto = (leer_json(GALERIA_JSON, {}).get(f"{raiz}/{ruta}") or {}).get("texto", "")
    f = _archivo_galeria(raiz, ruta)
    if not texto and f and f.suffix.lower() == ".png":
        try:
            from PIL import Image
            info = Image.open(f).info
            wf = json.loads(info.get("prompt") or "{}")
            textos = [str(n["inputs"].get(k)) for n in wf.values() if isinstance(n, dict)
                      and "encode" in str(n.get("class_type", "")).lower() for k in ("text", "prompt")
                      if isinstance(n.get("inputs", {}).get(k), str)]
            texto = max(textos, key=len) if textos else ""
        except Exception:
            pass
    borrador = False                     # borrador de FreeVideo (primera pasada): se puede remasterizar
    if f and raiz == "h3" and f.suffix.lower() == ".mp4":
        req = leer_json(f.parent / "comfy-request.json", {})
        borrador = isinstance(req, dict) and req.get("preview") is True and req.get("status") == "complete"
        if not texto:
            try:
                texto = (f.parent / "prompt.txt").read_text(encoding="utf-8")[:4000]
            except Exception:
                pass
    return {"texto": texto, "borrador": borrador}


@app.get("/calc/{ruta:path}")
async def calc_archivo(ruta: str):
    """Archivos que crea la herramienta Python del chat (Excel, CSV...), para descargarlos desde el chat o el celular."""
    base = carpeta_ia("calcDir", "calc/trabajo").resolve()
    f = (base / ruta).resolve()
    try:
        f.relative_to(base)
    except ValueError:
        return JSONResponse({"error": "no"}, status_code=404)
    if not f.is_file():
        return JSONResponse({"error": "no existe"}, status_code=404)
    return FileResponse(f, filename=f.name)


@app.get("/galeria/{raiz}/{ruta:path}")
async def galeria_archivo(raiz: str, ruta: str, mini: int = 0):
    f = _archivo_galeria(raiz, ruta)
    if not f:
        return JSONResponse({"error": "no existe"}, status_code=404)
    if mini and EXT_GALERIA.get(f.suffix.lower()) == "imagen":
        try:
            import hashlib
            from PIL import Image
            cache = LOGDIR / "miniaturas"
            cache.mkdir(exist_ok=True)
            m = cache / (hashlib.md5(f"{f}{f.stat().st_mtime}".encode()).hexdigest() + ".jpg")
            if not m.exists():
                def hacer():
                    im = Image.open(f)
                    im.thumbnail((360, 360))
                    im.convert("RGB").save(m, "JPEG", quality=82)
                await asyncio.to_thread(hacer)
            return FileResponse(m, headers={"Cache-Control": "max-age=86400"})
        except Exception:
            pass
    return FileResponse(f, headers={"Cache-Control": "max-age=3600"})
