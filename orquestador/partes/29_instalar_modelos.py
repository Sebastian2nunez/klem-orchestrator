"""Parte de orquestador.py: herramienta `instalar_modelo` del chat propio (buscar y bajar modelos GGUF de Hugging Face).

01-11: el usuario quiere que el orquestador se instale modelos solo, preguntando poco. La deteccion de la parte 06 ya
registra cualquier .gguf nuevo de la carpeta de modelos; aqui se agrega lo que faltaba: buscarlo, elegirlo y bajarlo.
Sin confirmaciones, con capas silenciosas (como encierro.py):
- solo archivos .gguf de un repo de Hugging Face: un GGUF son datos, no se ejecuta nada del repo;
- cada archivo se comprueba con el SHA256 que publica Hugging Face y con la cabecera GGUF antes de ponerle su nombre;
- espacio: siempre quedan libres "modelosReservaGB" (20) en el disco; tope por modelo "modelosMaxGB" (36: RAM + tarjeta);
- NUNCA cambia un rol ni carga el modelo: Tiel y los demas siguen igual hasta que el usuario lo elija;
- la carpeta lleva el nombre del repo, para que es_sin_filtros (parte 27) reconozca un abliterated aunque el archivo no
  lo diga, y los temas delicados tampoco pasen por el.
Se apaga con "instalarModelos": false. La descarga sigue en segundo plano y reanuda el .parcial si se vuelve a pedir.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

HF_BASE = "https://huggingface.co"
RX_REPO_HF = re.compile(r"^[A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]*$")
RX_PARTE_GGUF = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)
GB_CABE_EN_TARJETA = 6.5                # lo mismo que usa detectar_modelos (parte 06) para avisar que ira lento
GB_MOE_RAZONABLE = 24                   # con 32 GB de RAM (Tiel Q4, 35B-A3B, anda en este rango)
_descargas_modelos: dict[str, dict] = {}     # destino -> estado (lo lee la accion "estado")
_tareas_modelos: dict[str, asyncio.Task] = {}
_turno_descarga = asyncio.Lock()        # de a una: el disco tambien lo usan los modelos en la RAM

GRUPOS_CHAT["modelos"] = "Buscar e instalar modelos GGUF de Hugging Face"
PISTAS_HERRAMIENTAS["modelos"] = (
    r"(gguf|hugging ?face|\b(instal\w*|descarg\w*|baj\w*|busca\w*|agreg\w*|consigu\w*)\b[^.?!\n]{0,40}\bmodelos?\b(?! 3d)|"
    r"\bmodelos?\b(?! 3d)[^.?!\n]{0,40}\b(nuevos?|instal\w*|descarg\w*))")
ESQ_ACTIVAR["function"]["description"] = ESQ_ACTIVAR["function"]["description"].replace(
    "medios (", "modelos (buscar e instalar modelos GGUF), medios (")
ESQ_INSTALAR_MODELO = [_esq(
    "instalar_modelo", "Busca e instala modelos de texto GGUF de Hugging Face en este PC (8 GB de tarjeta, 32 GB de RAM). "
    "Acciones: buscar (consulta) | ver (repo: lista cada archivo, cuanto pesa y como iria aqui) | instalar (repo; archivo "
    "= el nombre que dio ver, o nada para elegir el mejor que quepa en la tarjeta; baja en segundo plano y queda "
    "registrado solo) | estado (como van las descargas) | afinar (id; solo si el usuario dijo que si: afina y compara "
    "con el constructor esta noche) | novedades (lo nuevo de la revision semanal). No preguntes antes de instalar si el usuario lo pidio. No "
    "cambia roles ni carga el modelo: al terminar, dile su id para que lo elija. Lo de imagen y video no va por aqui.",
    {"accion": {"type": "string", "enum": ["buscar", "ver", "instalar", "estado", "afinar", "novedades"]},
     "consulta": _S, "repo": _S, "archivo": _S, "id": _S},
    ["accion"])]


def _cabeceras_hf() -> dict:
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    return {"User-Agent": "klem", **({"Authorization": f"Bearer {token}"} if token else {})}


def _cliente_hf(timeout: float = 30) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers=_cabeceras_hf())


def agrupar_gguf(arbol: list[dict]) -> tuple[list[dict], list[dict]]:
    """De la lista de archivos del repo: (modelos, visiones). Un modelo partido en varios archivos cuenta como uno."""
    modelos: dict[str, dict] = {}
    visiones = []
    for f in arbol:
        ruta = str(f.get("path") or "")
        if f.get("type") != "file" or not ruta.lower().endswith(".gguf"):
            continue
        info = {"ruta": ruta, "bytes": int((f.get("lfs") or {}).get("size") or f.get("size") or 0),
                "sha256": str((f.get("lfs") or {}).get("oid") or "")}
        base = Path(ruta).name
        if "mmproj" in base.lower():
            visiones.append(info)
        elif not re.match(r"(?i)^mtp[-_]", base):
            clave = RX_PARTE_GGUF.sub(".gguf", ruta)
            g = modelos.setdefault(clave, {"nombre": Path(clave).name, "archivos": [], "bytes": 0})
            g["archivos"].append(info)
            g["bytes"] += info["bytes"]
    for g in modelos.values():
        g["archivos"].sort(key=lambda x: x["ruta"])
    return sorted(modelos.values(), key=lambda g: g["bytes"]), sorted(visiones, key=lambda x: x["bytes"])


def elegir_gguf(modelos: list[dict], moe: bool = False) -> dict | None:
    """El mas grande (mas calidad) que cabe; si ninguno, el mas chico. Un MoE deja los expertos en la RAM: cabe mas."""
    tope = GB_MOE_RAZONABLE if moe else GB_CABE_EN_TARJETA
    caben = [g for g in modelos if g["bytes"] / 1e9 <= tope]
    return caben[-1] if caben else (modelos[0] if modelos else None)


def tam_legible(n: int) -> str:
    """En MB si es chico: con "0.0 GB" el modelo inventaba el tamano."""
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.1f} MB"


def _como_iria(gb: float, moe: bool = False) -> str:
    if moe and gb > GB_CABE_EN_TARJETA:
        return "MoE: expertos en la RAM, deberia ir bien" if gb <= GB_MOE_RAZONABLE else "MoE muy grande: justo en la RAM"
    if gb <= GB_CABE_EN_TARJETA:
        return "cabe en la tarjeta"
    return "no es MoE y no cabe en la tarjeta: va a ir lento"


def destino_modelo(repo: str, ruta: str) -> Path:
    """<modelos-llm>/hf/<org>__<repo>/<archivo>. Solo el nombre del archivo: nada de carpetas que vengan del repo."""
    return carpeta_ia("carpetaModelos", "modelos-llm") / "hf" / repo.replace("/", "__") / Path(ruta).name


async def _arbol_hf(repo: str) -> list[dict]:
    async with _cliente_hf() as cli:
        r = await cli.get(f"{HF_BASE}/api/models/{repo}/tree/main", params={"recursive": "true"})
    r.raise_for_status()
    return r.json()


def _sha256_de(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        while bloque := f.read(1 << 22):
            h.update(bloque)
    return h.hexdigest()


async def _commit_hf(repo: str) -> str:
    """El commit actual del repo: bajar de ahi (y anotarlo) hace que reinstalar traiga exactamente lo mismo."""
    try:
        async with _cliente_hf() as cli:
            r = await cli.get(f"{HF_BASE}/api/models/{repo}")
        d = r.json() if r.status_code == 200 else {}
        return str(d.get("sha") or "main") if isinstance(d, dict) else "main"
    except (httpx.HTTPError, ValueError):
        return "main"


def validar_gguf(ruta: Path) -> str:
    with open(ruta, "rb") as f:
        return "" if f.read(4) == b"GGUF" else "el archivo no es un GGUF"


async def _bajar_archivo(repo: str, info: dict, destino: Path, est: dict, url: str = "", validar=None, cliente=None) -> None:
    """Baja un archivo reanudando .parcial; solo le pone su nombre si pesa, suma y empieza como debe."""
    parcial = destino.with_name(destino.name + ".parcial")
    destino.parent.mkdir(parents=True, exist_ok=True)
    url = url or f"{HF_BASE}/{repo}/resolve/{info.get('revision') or 'main'}/{quote(info['ruta'])}"
    error = None
    for intento in range(1, 6):
        ya = parcial.stat().st_size if parcial.exists() else 0
        try:
            if not info["bytes"] or ya < info["bytes"]:
                async with (cliente or _cliente_hf)(timeout=60) as cli:
                    async with cli.stream("GET", url, headers={"Range": f"bytes={ya}-"} if ya else {}) as r:
                        r.raise_for_status()
                        if ya and r.status_code != 206:      # el servidor no reanuda: empezar de nuevo
                            ya = 0
                        with open(parcial, "ab" if ya else "wb") as f:
                            async for bloque in r.aiter_bytes(1 << 20):
                                await asyncio.to_thread(f.write, bloque)
                                est["hechos"] = est.get("base", 0) + f.tell()
            break
        except httpx.HTTPStatusError as e:
            if e.response.status_code in (401, 403, 404):
                raise RuntimeError(f"Hugging Face respondio {e.response.status_code}: el repo pide aceptar su licencia "
                                   "o HF_TOKEN, o ya no existe") from e
            error = e
        except (httpx.HTTPError, OSError) as e:
            error = e
        await asyncio.sleep(3 * intento)
    else:
        raise RuntimeError(f"no pude bajarlo tras 5 intentos ({error}); pidelo de nuevo: reanuda donde quedo")
    tam = parcial.stat().st_size
    if info["bytes"] and tam != info["bytes"]:
        raise RuntimeError(f"pesa {tam} y deberia pesar {info['bytes']}; pidelo de nuevo: reanuda donde quedo")
    est["estado"] = "comprobando"
    if info["sha256"] and await asyncio.to_thread(_sha256_de, parcial) != info["sha256"]:
        parcial.unlink(missing_ok=True)                  # temporal propio y corrupto: reanudarlo no lo arreglaria
        raise RuntimeError("el SHA256 no coincide; descarte lo bajado")
    problema = (validar or validar_gguf)(parcial)
    if problema:
        parcial.unlink(missing_ok=True)
        raise RuntimeError(f"{problema}; descarte lo bajado")
    plataforma.reemplazar(parcial, destino)
    est["estado"] = "bajando"


def _anotar_manifiesto(repo: str, info: dict, destino: Path, nota: str) -> None:
    """Para que linux/descargar-modelos.sh lo vuelva a bajar al reinstalar el PC."""
    ruta = KLEM / "modelos-descarga.json"
    datos = leer_json(ruta, {})
    lista = datos.get("modelos")
    if not isinstance(lista, list):
        return
    try:
        relativo = destino.relative_to(carpeta_ia("carpetaModelos", "modelos-llm").parent).as_posix()
    except ValueError:
        return
    if not any(x.get("destino") == relativo for x in lista):
        lista.append({"grupo": "llm", "destino": relativo, "repo": repo, "ruta": info["ruta"], "bytes": info["bytes"], "nota": nota,
                      **({"revision": info["revision"]} if info.get("revision") not in (None, "", "main") else {}),
                      **({"sha256": info["sha256"]} if info.get("sha256") else {})})
        escribir_json(ruta, datos)


def registrar_instalado(archivo: Path, vision: Path | None, binario: str = "") -> str:
    """Registra con la deteccion de la parte 06 y devuelve el id. La vision se anota directo: buscar_mmproj no la
    encuentra si en la carpeta del repo ya hay otro tamano del mismo modelo."""
    detectar_modelos(forzar=True)
    datos = leer_json(MODFILE, {})
    for m in datos.get("modelos", []):
        if str(ruta_os(m.get("archivo", ""))) == str(archivo):
            if vision and not m.get("mmproj"):
                m["mmproj"] = str(vision)
            if binario and not m.get("binario"):
                m["binario"] = binario
            escribir_json(MODFILE, datos)
            return m["id"]
    return ""


async def _instalar_en_fondo(repo: str, grupo: dict, vision: dict | None, est: dict, binario: str = "") -> None:
    async with _turno_descarga:
        try:
            est["estado"] = "bajando"
            hechos = 0
            archivos = grupo["archivos"] + ([vision] if vision else [])
            for info in archivos:
                d = destino_modelo(repo, info["ruta"])
                est["base"] = hechos
                if not (d.exists() and d.stat().st_size == info["bytes"]):
                    await _bajar_archivo(repo, info, d, est)
                hechos += info["bytes"]
                est["hechos"] = hechos
            principal = destino_modelo(repo, grupo["archivos"][0]["ruta"])
            d_vision = destino_modelo(repo, vision["ruta"]) if vision else None
            mid = await asyncio.to_thread(registrar_instalado, principal, d_vision, binario)
            for info in archivos:
                await asyncio.to_thread(_anotar_manifiesto, repo, info, destino_modelo(repo, info["ruta"]),
                                        f"{grupo['nombre']} (instalado desde el chat)")
            est.update(estado="listo", id=mid)
            await asyncio.to_thread(_anotar_instalando, str(destino_modelo(repo, grupo["archivos"][0]["ruta"])), None)
            gestor.evento(f"Modelo instalado: {grupo['nombre']} (id {mid})")
            if mid:
                _en_fondo(tras_instalar(mid, grupo["nombre"]))        # parte 31: lo prueba y pregunta si afinarlo
        except Exception as e:
            est.update(estado="error", error=(str(e) or repr(e))[:300])
            _anotar_instalando(str(destino_modelo(repo, grupo["archivos"][0]["ruta"])), None)
            gestor.evento(f"No pude instalar {grupo['nombre']}: {e}")
            _en_fondo(avisos.avisar("Klem Orchestrator: no se instalo el modelo", f"{grupo['nombre']}: {e}", 3, "warning"))


async def _buscar_modelos(consulta: str) -> str:
    if not consulta:
        return "Error: falta consulta"
    # Hugging Face busca la frase entera: "small coding model" no da nada aunque "coder" de cientos. Sin resultados, se
    # prueba palabra por palabra (primero las mas largas).
    palabras = sorted({p for p in re.findall(r"[\w.-]{3,}", consulta.lower()) if p not in ("gguf", "model", "modelo", "small")},
                      key=len, reverse=True)
    hallados: list = []
    async with _cliente_hf() as cli:
        for q in [consulta, *palabras[:3]]:
            r = await cli.get(f"{HF_BASE}/api/models", params={"search": q, "filter": "gguf", "sort": "downloads",
                                                               "direction": -1, "limit": 10})
            r.raise_for_status()
            hallados = r.json()
            if hallados:
                break
    filas = [f"- {x.get('id')}: {x.get('downloads', 0)} descargas, {x.get('likes', 0)} me gusta"
             + (" (pide aceptar licencia)" if x.get("gated") else "") for x in hallados]
    return "\n".join(filas) + "\nUsa ver con el repo para saber que archivos tiene." if filas else "No encontre repos GGUF con eso."


async def _ver_repo(repo: str) -> str:
    modelos, visiones = agrupar_gguf(await _arbol_hf(repo))
    if not modelos:
        return f"{repo} no tiene archivos GGUF de modelo."
    cab = await cabecera_remota(repo, modelos[0]["archivos"][0]["ruta"])
    moe = expertos_de(cab) > 1
    sugerido = elegir_gguf(modelos, moe)
    filas = [f"- {g['nombre']}: {tam_legible(g['bytes'])}, {_como_iria(g['bytes'] / 1e9, moe)}"
             + (" [el que elegiria]" if g is sugerido else "") for g in modelos]
    arq = str(cab.get("general.architecture") or "")
    if arq:
        filas.insert(0, f"Arquitectura {arq}" + (f", {expertos_de(cab)} expertos" if moe else "")
                     + (f", contexto hasta {contexto_de(cab)}" if contexto_de(cab) else "") + ".")
        if not binario_para(arq)[0]:
            filas.insert(1, "OJO: ningun llama-server de este PC entiende esa arquitectura; no se puede instalar.")
    if visiones:
        filas.append(f"Con vision (se baja junto al modelo): {tam_legible(visiones[0]['bytes'])}.")
    return "\n".join(filas)


async def _instalar(repo: str, archivo: str) -> str:
    cfg = leer_config()
    modelos, visiones = agrupar_gguf(await _arbol_hf(repo))
    if not modelos:
        return f"Error: {repo} no tiene archivos GGUF de modelo."
    cab = await cabecera_remota(repo, modelos[0]["archivos"][0]["ruta"])
    arq = str(cab.get("general.architecture") or "")
    moe = expertos_de(cab) > 1
    sirve, binario = binario_para(arq)
    if not sirve:
        return f"Error: ningun llama-server de este PC entiende la arquitectura {arq}; no lo bajo."
    if archivo:
        grupo = next((g for g in modelos if archivo in (g["nombre"], *(a["ruta"] for a in g["archivos"]))), None)
        if not grupo:
            return f"Error: {archivo} no esta en {repo}. Hay: " + ", ".join(g["nombre"] for g in modelos)
    else:
        grupo = elegir_gguf(modelos, moe)
    vision = visiones[0] if visiones else None
    principal = destino_modelo(repo, grupo["archivos"][0]["ruta"])
    clave = str(principal)
    previo = _descargas_modelos.get(clave)
    if previo and previo["estado"] in ("en cola", "bajando", "comprobando"):
        return f"{grupo['nombre']} ya se esta bajando."
    tope = float(cfg.get("modelosMaxGB", 36))
    if grupo["bytes"] / 1e9 > tope:
        return (f"Error: {grupo['nombre']} pesa {grupo['bytes'] / 1e9:.1f} GB y el tope es {tope:g} GB (no cabria en la "
                "RAM mas la tarjeta). Elige un archivo mas chico.")
    archivos = grupo["archivos"] + ([vision] if vision else [])
    revision = await _commit_hf(repo)
    for info in archivos:
        info["revision"] = revision
    faltan = 0
    for info in archivos:
        d = destino_modelo(repo, info["ruta"])
        parcial = d.with_name(d.name + ".parcial")
        if not (d.exists() and d.stat().st_size == info["bytes"]):
            faltan += info["bytes"] - (parcial.stat().st_size if parcial.exists() else 0)
    faltan += sum(e["bytes"] - e.get("hechos", 0) for e in _descargas_modelos.values()
                  if e["estado"] in ("en cola", "bajando", "comprobando"))
    raiz = carpeta_ia("carpetaModelos", "modelos-llm")
    raiz.mkdir(parents=True, exist_ok=True)
    libre = shutil.disk_usage(raiz).free
    reserva = float(cfg.get("modelosReservaGB", 20)) * 1e9
    if libre - faltan < reserva:
        return (f"Error: no alcanza el disco: faltan {faltan / 1e9:.1f} GB, hay {libre / 1e9:.1f} GB libres y deben quedar "
                f"{reserva / 1e9:.0f} GB.")
    est = {"nombre": grupo["nombre"], "repo": repo, "bytes": sum(a["bytes"] for a in archivos), "hechos": 0, "estado": "en cola"}
    _descargas_modelos[clave] = est
    _anotar_instalando(clave, {"repo": repo, "archivo": grupo["nombre"]})
    _tareas_modelos[clave] = asyncio.create_task(_instalar_en_fondo(repo, grupo, vision, est, binario))
    return (f"Bajando {grupo['nombre']} ({tam_legible(est['bytes'])}, {_como_iria(grupo['bytes'] / 1e9, moe)}) en segundo plano. "
            "Se registra solo al terminar; no cambia ningun rol. Al terminar lo prueba cuando la tarjeta este libre y luego le pregunta "
            "al usuario si afinarlo esta noche. Avisale y no esperes.")


def _estado_descargas() -> str:
    if not _descargas_modelos:
        return "No hay descargas desde que arranco el orquestador."
    filas = []
    for e in _descargas_modelos.values():
        pct = e.get("hechos", 0) / e["bytes"] * 100 if e["bytes"] else 0
        fila = f"- {e['nombre']}: {e['estado']}, {pct:.0f}% de {tam_legible(e['bytes'])}"
        if e.get("id"):
            fila += f", id {e['id']}"
        if e.get("error"):
            fila += f" ({e['error']})"
        filas.append(fila)
    return "\n".join(filas)


async def herramienta_instalar_modelo(ctx, a: dict) -> tuple[str, list]:
    accion = str(a.get("accion") or "")
    if not leer_config().get("instalarModelos", True):
        return 'Instalar modelos esta apagado ("instalarModelos": false en orquestador.json).', []
    if accion == "estado":
        return _estado_descargas(), []
    if accion == "afinar":
        mid = str(a.get("id") or "").strip()
        m = next((x for x in leer_modelos() if x["id"] == mid), None)
        if not m:
            return f"Error: no hay un modelo con id {mid}", []
        encolar_afinado(mid, m.get("nombre", mid))
        return "En la cola de esta noche: afinarlo y compararlo con el constructor. No cambia roles.", []
    if accion == "novedades":
        return "\n".join(f"- {x['id']}: desde {x['gb']} GB, {x['descargas']} descargas"
                         for x in _curador().get("novedades") or []) or "Sin novedades guardadas.", []
    try:
        if accion == "buscar":
            return await _buscar_modelos(str(a.get("consulta") or "").strip()), []
        repo = str(a.get("repo") or "").strip()
        if not RX_REPO_HF.match(repo) or ".." in repo:
            return "Error: repo debe ser organizacion/nombre, como sale en buscar", []
        if accion == "ver":
            return await _ver_repo(repo), []
        if accion == "instalar":
            ctx.aviso(f"Instalando un modelo de {repo}")
            return await _instalar(repo, str(a.get("archivo") or "").strip()), []
    except httpx.HTTPStatusError as e:
        return f"Error: Hugging Face respondio {e.response.status_code} (repo inexistente o pide licencia/HF_TOKEN).", []
    except httpx.HTTPError as e:
        return f"Error: no pude hablar con Hugging Face ({e}).", []
    return "Error: accion desconocida (buscar, ver, instalar, estado)", []


_esquemas_chat_sin_instalar = esquemas_chat
_grupo_de_sin_instalar = _grupo_de
_ejecutar_herramienta_sin_instalar = ejecutar_herramienta_chat


def esquemas_chat(chat: dict) -> list:                # noqa: F811
    esq = _esquemas_chat_sin_instalar(chat)
    return esq + ESQ_INSTALAR_MODELO if "modelos" in set(chat.get("herramientas") or []) else esq


def _grupo_de(nombre: str) -> str:                    # noqa: F811
    return "modelos" if nombre == "instalar_modelo" else _grupo_de_sin_instalar(nombre)


async def ejecutar_herramienta_chat(ctx, nombre: str, a: dict) -> tuple[str, list]:    # noqa: F811
    if nombre == "instalar_modelo" and "modelos" in set(ctx.chat.get("herramientas") or []):
        return await herramienta_instalar_modelo(ctx, a)
    return await _ejecutar_herramienta_sin_instalar(ctx, nombre, a)
