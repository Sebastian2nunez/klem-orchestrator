"""Parte de orquestador.py: herramienta `instalar_lora` del chat propio (buscar e instalar LoRAs de Civitai para ComfyUI).

01-11: lo que falla con las LoRAs es la base: una de Qwen Image 1 no sirve con Qwen Image 2.1. Por eso solo se aceptan
las de las bases de los workflows de este PC (ver comfy-workflows/loras.md) y queda anotada su base, fuerza y palabras.
- Solo .safetensors (datos: un .ckpt/.pt puede ejecutar codigo al abrirlo), con SHA256 y cabecera comprobados.
- Nunca LoRAs marcadas por Civitai como persona real (poi) o menor (minor). La busqueda es sin contenido adulto.
- CIVITAI_TOKEN en ~/.config/klem/entorno si Civitai pide iniciar sesion para bajarla. Apagar: "instalarLoras": false.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

CIVITAI_BASE = "https://civitai.com"
LORA_MAX_GB = 3
GRUPOS_CHAT["imagen"] = GRUPOS_CHAT.get("imagen", "") + " (y buscar LoRAs)"
ESQ_INSTALAR_LORA = [_esq(
    "instalar_lora", "Busca e instala LoRAs de Civitai para los workflows de imagen. Acciones: buscar (consulta; muestra "
    "solo las que sirven aqui) | instalar (version: el numero que dio buscar; baja en segundo plano y queda lista para el "
    "parametro loras de generar imagen). No preguntes antes de instalar si el usuario lo pidio.",
    {"accion": {"type": "string", "enum": ["buscar", "instalar"]}, "consulta": _S, "version": {"type": "integer"}}, ["accion"])]


def familia_lora(base: str) -> str:
    """La 'familia' de los workflows para una base de Civitai ('' = no sirve en este PC)."""
    b = (base or "").lower()
    if "illustrious" in b or "noobai" in b:
        return "sdxl"
    if re.search(r"qwen.*2\.1", b):
        return "qwen-2.1"
    return ""


def _cliente_civitai(timeout: float = 30) -> httpx.AsyncClient:
    token = os.environ.get("CIVITAI_TOKEN")
    return httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers={
        "User-Agent": "klem", **({"Authorization": f"Bearer {token}"} if token else {})})


def lora_permitida(m: dict) -> bool:
    return str(m.get("type") or "").upper() == "LORA" and not m.get("poi") and not m.get("minor")


def archivo_lora(version: dict) -> dict | None:
    archivos = [f for f in version.get("files") or [] if str(f.get("name") or "").lower().endswith(".safetensors")]
    return next((f for f in archivos if f.get("primary")), archivos[0] if archivos else None)


def validar_safetensors(ruta: Path) -> str:
    """'' si la cabecera es la de un safetensors."""
    import struct
    with open(ruta, "rb") as f:
        crudo = f.read(8)
        if len(crudo) < 8:
            return "el archivo esta vacio"
        (n,) = struct.unpack("<Q", crudo)
        if not 2 <= n <= 100 * 1024 * 1024:
            return "no es un safetensors"
        try:
            json.loads(f.read(n))
        except ValueError:
            return "no es un safetensors"
    return ""


def _limpio(t: str, largo: int = 300) -> str:
    return re.sub(r"\s+", " ", str(t or "").replace("|", " ")).strip()[:largo]


def anotar_lora(archivo: str, nombre: str, familia: str, palabras: list, version: int) -> None:
    """Una linea en loras.md (la lee comfy_nucleo: base, fuerza y palabras). No duplica si ya estaba."""
    f = KLEM / "comfy-workflows" / "loras.md"
    previo = f.read_text(encoding="utf-8-sig") if f.exists() else ""
    if any(x.strip().lstrip("-* ").startswith(archivo + " ") for x in previo.splitlines()):
        return
    linea = (f"{archivo} | nombre: {_limpio(nombre, 60)} | base: {familia} | fuerza: 0.8 | "
             f"palabras: {_limpio(', '.join(str(p) for p in palabras))} | civitai: {version}")
    f.write_text(previo.rstrip("\n") + "\n" + linea + "\n", encoding="utf-8")


async def _buscar_loras(consulta: str) -> str:
    if not consulta:
        return "Error: falta consulta"
    async with _cliente_civitai() as cli:
        r = await cli.get(f"{CIVITAI_BASE}/api/v1/models", params={"query": consulta, "types": "LORA", "limit": 20, "nsfw": "false"})
    r.raise_for_status()
    filas = []
    for m in r.json().get("items") or []:
        if not lora_permitida(m):
            continue
        v = next((x for x in m.get("modelVersions") or [] if familia_lora(x.get("baseModel")) and archivo_lora(x)), None)
        if v:
            mb = float(archivo_lora(v).get("sizeKB") or 0) / 1024
            filas.append(f"- {_limpio(m.get('name'), 80)}: version {v['id']}, para {familia_lora(v['baseModel'])}, {mb:.0f} MB, "
                         f"{(m.get('stats') or {}).get('downloadCount', 0)} descargas")
        if len(filas) == 8:
            break
    return "\n".join(filas) or "No encontre LoRAs con eso que sirvan con los workflows de este PC (Illustrious o Qwen Image 2.1)."


async def _bajar_lora_fondo(version: int, f: dict, destino: Path, nombre: str, familia: str, palabras: list, est: dict) -> None:
    async with _turno_descarga:
        try:
            est["estado"] = "bajando"
            info = {"ruta": f["name"], "bytes": 0,      # sizeKB es redondeado: manda el SHA256
                    "sha256": str((f.get("hashes") or {}).get("SHA256") or "").lower()}
            await _bajar_archivo("", info, destino, est, url=str(f["downloadUrl"]), validar=validar_safetensors,
                                 cliente=_cliente_civitai)
            est["hechos"] = est["bytes"]
            await asyncio.to_thread(anotar_lora, destino.name, nombre, familia, palabras, version)
            est["estado"] = "listo"
            gestor.evento(f"LoRA instalada: {nombre} ({familia})")
        except Exception as e:
            est.update(estado="error", error=(str(e) or repr(e))[:300])
            gestor.evento(f"No pude instalar la LoRA {nombre}: {e}")


async def _instalar_lora(version: int) -> str:
    async with _cliente_civitai() as cli:
        r = await cli.get(f"{CIVITAI_BASE}/api/v1/model-versions/{int(version)}")
        r.raise_for_status()
        v = r.json()
        r = await cli.get(f"{CIVITAI_BASE}/api/v1/models/{int(v.get('modelId') or 0)}")
        r.raise_for_status()
        modelo = r.json()
    if not lora_permitida(modelo):
        return "Error: esa no se puede instalar (no es una LoRA, o Civitai la marca como persona real o menor)."
    familia = familia_lora(v.get("baseModel"))
    if not familia:
        return (f"Error: es para {v.get('baseModel')} y no serviria con los workflows de este PC "
                "(Illustrious con WAI, o Qwen Image 2.1).")
    f = archivo_lora(v)
    if not f:
        return "Error: esa version no trae un .safetensors; no bajo otros formatos."
    url = str(f.get("downloadUrl") or "")
    if not re.match(r"^https://civitai\.com/", url):
        return "Error: el enlace de descarga no es de Civitai."
    tam = float(f.get("sizeKB") or 0) * 1024
    if tam > LORA_MAX_GB * 1e9:
        return f"Error: pesa {tam / 1e9:.1f} GB; una LoRA normal pesa menos de {LORA_MAX_GB} GB."
    nombre_archivo = re.sub(r"[^\w.-]+", "_", Path(str(f["name"])).name).lstrip(".")
    destino = carpeta_ia("comfyModelos", "comfy-modelos") / "loras" / nombre_archivo
    if destino.exists():
        return f"Ya esta instalada: {nombre_archivo}."
    clave = str(destino)
    if (_descargas_modelos.get(clave) or {}).get("estado") in ("en cola", "bajando", "comprobando"):
        return f"{nombre_archivo} ya se esta bajando."
    destino.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(destino.parent).free - tam < float(leer_config().get("modelosReservaGB", 20)) * 1e9:
        return "Error: no alcanza el disco."
    nombre = _limpio(modelo.get("name"), 60) or destino.stem
    est = {"nombre": f"LoRA {nombre}", "repo": "civitai", "bytes": int(tam), "hechos": 0, "estado": "en cola"}
    _descargas_modelos[clave] = est
    _tareas_modelos[clave] = asyncio.create_task(_bajar_lora_fondo(int(version), f, destino, destino.stem, familia,
                                                                   v.get("trainedWords") or [], est))
    return f"Bajando {nombre} ({tam / 1e6:.0f} MB, para {familia}) en segundo plano. Usala con loras=\"{destino.stem}:0.8\" cuando termine."


async def herramienta_instalar_lora(ctx, a: dict) -> tuple[str, list]:
    if not leer_config().get("instalarLoras", True):
        return 'Instalar LoRAs esta apagado ("instalarLoras": false en orquestador.json).', []
    try:
        if a.get("accion") == "buscar":
            return await _buscar_loras(str(a.get("consulta") or "").strip()), []
        if a.get("accion") == "instalar":
            try:
                version = int(a.get("version"))
            except (TypeError, ValueError):
                return "Error: falta version (el numero que dio buscar)", []
            ctx.aviso("Instalando una LoRA")
            return await _instalar_lora(version), []
    except httpx.HTTPStatusError as e:
        return f"Error: Civitai respondio {e.response.status_code}.", []
    except httpx.HTTPError as e:
        return f"Error: no pude hablar con Civitai ({e}).", []
    return "Error: accion desconocida (buscar, instalar)", []


_esquemas_chat_sin_lora = esquemas_chat
_grupo_de_sin_lora = _grupo_de
_ejecutar_herramienta_sin_lora = ejecutar_herramienta_chat


def esquemas_chat(chat: dict) -> list:                # noqa: F811
    esq = _esquemas_chat_sin_lora(chat)
    return esq + ESQ_INSTALAR_LORA if "imagen" in set(chat.get("herramientas") or []) else esq


def _grupo_de(nombre: str) -> str:                    # noqa: F811
    return "imagen" if nombre == "instalar_lora" else _grupo_de_sin_lora(nombre)


async def ejecutar_herramienta_chat(ctx, nombre: str, a: dict) -> tuple[str, list]:    # noqa: F811
    if nombre == "instalar_lora" and "imagen" in set(ctx.chat.get("herramientas") or []):
        return await herramienta_instalar_lora(ctx, a)
    return await _ejecutar_herramienta_sin_lora(ctx, nombre, a)
