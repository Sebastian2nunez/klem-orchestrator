"""Parte de orquestador.py: despues de instalar un modelo (parte 29): afinarlo, compararlo, novedades y limpieza.

01-11: el usuario pidio que PREGUNTE si quiere afinar cada modelo; nada pesado corre sin su si.
- Cabecera remota (la usa la parte 29): con un pedido parcial a Hugging Face se sabe si es MoE, su contexto y si algun
  llama-server lo entiende, ANTES de bajar GB.
- Afinar y comparar: al instalar pregunta con una aprobacion (app y celular). Con un si entra a la cola de la noche
  (tipos "afinar" y "comparar", parte 12): motor/optimizar.py y motor/comparar.py contra el constructor. Nunca cambia roles.
- Novedades ("vigiaModelos", cada 7 dias): compara lo mas bajado de "vigiaConsultas" con lo ya visto y avisa. No baja nada.
- Limpieza ("limpiezaModelos", cada 7 dias): ofrece borrar UN modelo sin uso hace "limpiezaDias" (30), de 5 GB o mas, que
  se pueda volver a bajar (esta en modelos-descarga.json). Solo borra con un si; si dicen no, no pregunta por 90 dias.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""
import io
import struct

CURADOR_ESTADO = LOGDIR / "curador_modelos.json"
COLA_TIPOS = (*COLA_TIPOS, "afinar", "comparar")
_tareas_curador: set = set()
_saben_arq: dict = {}


def _en_fondo(coro) -> asyncio.Task:
    t = asyncio.create_task(coro)
    _tareas_curador.add(t)
    t.add_done_callback(_tareas_curador.discard)
    return t


# ---------------------------------------------------------------- cabecera del GGUF sin bajarlo
def leer_cabecera_gguf(datos: bytes) -> dict:
    """Los metadatos simples del inicio de un GGUF. Tolera que este cortado o sea basura: devuelve lo que alcanzo."""
    fmt = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
    h, salida = io.BytesIO(datos), {}
    if h.read(4) != b"GGUF":
        return salida
    try:
        h.read(4 + 8)
        (n,) = struct.unpack("<Q", h.read(8))
        for _ in range(min(n, 500)):
            (lk,) = struct.unpack("<Q", h.read(8))
            if lk > 4096:
                break
            clave = h.read(lk).decode("utf-8", "replace")
            if clave.startswith("tokenizer."):
                break
            (tipo,) = struct.unpack("<I", h.read(4))
            if tipo in fmt:
                f = fmt[tipo]
                salida[clave] = struct.unpack(f, h.read(struct.calcsize(f)))[0]
            elif tipo == 8:
                (ls,) = struct.unpack("<Q", h.read(8))
                if ls > 1 << 20:
                    break
                salida[clave] = h.read(ls).decode("utf-8", "replace")
            elif tipo == 9:
                (ti,) = struct.unpack("<I", h.read(4))
                (cant,) = struct.unpack("<Q", h.read(8))
                if ti == 8:
                    for _ in range(cant):
                        (ls,) = struct.unpack("<Q", h.read(8))
                        h.seek(ls, 1)
                elif ti in fmt:
                    h.seek(struct.calcsize(fmt[ti]) * cant, 1)
                else:
                    break
            else:
                break
    except (struct.error, OverflowError, ValueError, MemoryError):
        pass
    return salida


def leer_plantilla_gguf(ruta: Path) -> str:
    """tokenizer.chat_template de un GGUF local (va despues del tokenizador: hay que saltarse sus listas)."""
    fmt = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
    try:
        with open(ruta, "rb") as h:
            if h.read(4) != b"GGUF":
                return ""
            h.read(4 + 8)
            (n,) = struct.unpack("<Q", h.read(8))
            for _ in range(min(n, 2000)):
                (lk,) = struct.unpack("<Q", h.read(8))
                if lk > 4096:
                    return ""
                clave = h.read(lk).decode("utf-8", "replace")
                (tipo,) = struct.unpack("<I", h.read(4))
                if tipo == 8:
                    (ls,) = struct.unpack("<Q", h.read(8))
                    if clave == "tokenizer.chat_template":
                        return h.read(min(ls, 1 << 20)).decode("utf-8", "replace")
                    h.seek(ls, 1)
                elif tipo == 9:
                    (ti,) = struct.unpack("<I", h.read(4))
                    (cant,) = struct.unpack("<Q", h.read(8))
                    if ti == 8:
                        for _ in range(cant):
                            (ls,) = struct.unpack("<Q", h.read(8))
                            h.seek(ls, 1)
                    elif ti in fmt:
                        h.seek(fmt[ti] * cant, 1)
                    else:
                        return ""
                elif tipo in fmt:
                    h.seek(fmt[tipo], 1)
                else:
                    return ""
    except (OSError, struct.error, OverflowError, MemoryError, ValueError):
        pass
    return ""


def piensa_segun_plantilla(ruta: Path, por_defecto: bool) -> bool:
    """Si el modelo razona lo dice su plantilla; el nombre ("coder", "instruct") solo se usa si no trae plantilla."""
    t = leer_plantilla_gguf(ruta)
    return bool(re.search(r"<think>|enable_thinking|reasoning_content", t)) if t else por_defecto


async def cabecera_remota(repo: str, ruta: str) -> dict:
    """{} si no se pudo: nunca frena una instalacion por eso."""
    try:
        async with _cliente_hf() as cli:
            r = await cli.get(f"{HF_BASE}/{repo}/resolve/main/{quote(ruta)}", headers={"Range": "bytes=0-4194303"})
        return leer_cabecera_gguf(r.content[:1 << 22]) if r.status_code in (200, 206) else {}
    except httpx.HTTPError:
        return {}


def expertos_de(cab: dict) -> int:
    return next((int(v) for k, v in cab.items() if k.endswith(".expert_count") and isinstance(v, int)), 0)


def contexto_de(cab: dict) -> int:
    return next((int(v) for k, v in cab.items() if k.endswith(".context_length") and isinstance(v, int)), 0)


def _sabe_arquitectura(exe: str, arq: str) -> bool | None:
    """Si el llama-server trae esa arquitectura (el nombre esta en su libllama.so). None = no se puede saber."""
    lib = Path(exe).parent / "libllama.so"
    try:
        marca = lib.stat().st_mtime
        clave = (str(lib), marca)
        if clave not in _saben_arq:
            _saben_arq[clave] = lib.read_bytes()
        # sin \0 delante: el enlazador junta cadenas que terminan igual ("rwkv6qwen2" guarda tambien "qwen2") y buscando
        # con \0 rechazaba qwen2. Solo se usa para no bajar lo imposible: si pasa algo raro, lo ve la prueba de la parte 31.
        return arq.encode() + b"\0" in _saben_arq[clave]
    except OSError:
        return None


def binario_para(arq: str) -> tuple[bool, str]:
    """(se puede usar, "binario" que hay que anotarle). Prism es el por defecto; mainline si solo el la conoce."""
    if not arq:
        return True, ""
    prism, oficial = _sabe_arquitectura(LLAMA_EXE, arq), _sabe_arquitectura(LLAMA_MAINLINE, arq)
    if prism is None and oficial is None:
        return True, ""
    if prism:
        return True, ""
    if oficial:
        return True, "mainline"
    return prism is None or oficial is None, ""


# ---------------------------------------------------------------- estado guardado
def _curador() -> dict:
    return leer_json(CURADOR_ESTADO, {})


def _guardar_curador(d: dict) -> None:
    CURADOR_ESTADO.parent.mkdir(parents=True, exist_ok=True)
    escribir_json(CURADOR_ESTADO, d)


async def _esperar_respuesta(aid: str, segundos: float = 3500, paso: float = 20) -> str:
    fin = time.time() + segundos
    while time.time() < fin:
        ap = avisos.APROBACIONES.get(aid)
        if not ap:
            return "no"
        if ap["estado"] != "pendiente":
            return ap["estado"]
        await asyncio.sleep(paso)
    return "sin respuesta"


# ---------------------------------------------------------------- afinar y comparar
def encolar_afinado(mid: str, nombre: str) -> None:
    cola.agregar("afinar", {"modelo": mid}, f"Afinar {nombre}"[:120])
    cola.agregar("comparar", {"modelo": mid}, f"Comparar {nombre} con el constructor"[:120])


async def preguntar_afinar(mid: str, nombre: str) -> None:
    ap = avisos.nueva_aprobacion(f"Afinar {nombre}?", f"{nombre} ya esta instalado (id {mid}). Si apruebas, esta noche la "
                                 "cola lo afina y lo compara con el constructor (usa la tarjeta unas horas). No cambia roles.")
    if await _esperar_respuesta(ap["id"]) == "si":
        encolar_afinado(mid, nombre)
        gestor.evento(f"{nombre}: queda en la cola de la noche para afinar y comparar")


def _archivo_resultado(categoria: str, mid: str) -> Path:
    return KLEM / "pruebas" / categoria / "resultados" / (re.sub(r"[^A-Za-z0-9.\-]", "_", mid) + ".json")


def resumen_resultado(f: Path) -> dict:
    """t/s y verificaciones automaticas de un resultado del comparador."""
    o = leer_json(f, {}) if f.exists() else {}
    rr = o.get("respuestas") or []
    tps = [r["tps"] for r in rr if r.get("tps")]
    bien = total = 0
    for r in rr:
        m = re.search(r"\*\*Verificacion automatica:\*\* (\d+)/(\d+)", str(r.get("texto") or ""))
        if m:
            bien, total = bien + int(m.group(1)), total + int(m.group(2))
    return {"tps": round(sum(tps) / len(tps), 1) if tps else 0, "bien": bien, "total": total}


def texto_comparacion(categoria: str, mid: str, rival: str) -> str:
    a, b = resumen_resultado(_archivo_resultado(categoria, mid)), resumen_resultado(_archivo_resultado(categoria, rival))
    return (f"{mid}: {a['tps']} t/s, {a['bien']}/{a['total']} verificaciones · {rival}: {b['tps']} t/s, "
            f"{b['bien']}/{b['total']}. Respuestas a ciegas en pruebas/{categoria}/respuestas-ciegas.md")


async def trabajo_motor(it: dict, d: dict) -> None:
    """Lo corre la cola de la noche (parte 12). Sin ventana y esperando: la cola sigue con lo suyo al terminar."""
    mid = str(d.get("modelo") or "")
    if mid not in {m["id"] for m in leer_modelos()}:
        raise RuntimeError(f"ya no esta el modelo {mid}")
    categoria, rival = str(leer_config().get("comparaCategoria") or "programador-dificil"), ""   # con tests ocultos: da un puntaje
    if it["tipo"] == "afinar":
        aj = leer_config()["ajustes"].get(mid, {})
        args = ["motor/optimizar.py", "--modelo", mid, "--ctx", str(aj.get("ctx", 32768)), "--kv", aj.get("kv", "q8_0"), "--auto"]
    else:
        rival = str((gestor.resolver("constructor") or {}).get("id") or "")
        ids = [mid] + ([rival] if rival and rival != mid and not _archivo_resultado(categoria, rival).exists() else [])
        args = ["motor/comparar.py", "--categoria", categoria, "--modelos", ",".join(ids), "--auto"]
    inicio = time.time()
    log = LOGDIR / f"cola-{it['tipo']}-{it['id']}.log"
    with open(log, "w", encoding="utf-8", errors="replace") as salida:
        pr = await asyncio.create_subprocess_exec(plataforma.python_actual(), *[str(KLEM / args[0]), *args[1:]], cwd=str(KLEM),
                                                  stdout=salida, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    limite = time.time() + 6 * 3600
    while pr.returncode is None:
        cola.propio_hasta = time.time()          # la actividad del modelo es nuestra, no del usuario
        if time.time() > limite:
            pr.kill()
            await pr.wait()
            raise TimeoutError(f"paso de 6 horas (ver {log.name})")
        try:
            await asyncio.wait_for(pr.wait(), 15)
        except asyncio.TimeoutError:
            pass
    if pr.returncode:
        raise RuntimeError(f"termino con error {pr.returncode} (ver {log.name})")
    res = _archivo_resultado(categoria, mid)
    if rival and not (res.exists() and res.stat().st_mtime >= inicio):      # el comparador sale bien aunque el modelo no cargue
        raise RuntimeError(f"el modelo no cargo o no dio resultados (ver {log.name})")
    it["mensaje"] = texto_comparacion(categoria, mid, rival) if rival else f"Afinado (detalle en {log.name})"
    if rival and rival != mid and conviene_cambiar(categoria, mid, rival):      # parte 31: lo pregunta de dia
        anotar_propuesta(mid, "constructor", it["mensaje"])


# ---------------------------------------------------------------- novedades
async def buscar_novedades(guardar: bool = True) -> list[dict]:
    """Repos GGUF que entraron a lo mas bajado. La primera vez solo memoriza lo que hay, para no avisar de todo."""
    cfg = leer_config()
    est = _curador()
    vistos = set(est.get("vistos") or [])
    primera = not vistos
    instalados = {str(m.get("archivo", "")) for m in leer_modelos()}
    encontrados: dict[str, dict] = {}
    async with _cliente_hf() as cli:
        for q in cfg.get("vigiaConsultas") or ["coder", "qwen", "bonsai"]:
            r = await cli.get(f"{HF_BASE}/api/models", params={"search": q, "filter": "gguf", "sort": "downloads",
                                                               "direction": -1, "limit": 20})
            r.raise_for_status()
            for x in r.json():
                if x.get("id"):
                    encontrados[x["id"]] = x
    nuevos = [x for i, x in encontrados.items() if i not in vistos and not x.get("gated")
              and not any(i.replace("/", "__") in a for a in instalados)]
    nuevos.sort(key=lambda x: -int(x.get("downloads") or 0))
    salida = []
    if not primera:
        tope = float(cfg.get("modelosMaxGB", 36)) * 1e9
        for x in nuevos[:12]:
            try:
                modelos, _ = agrupar_gguf(await _arbol_hf(x["id"]))
            except httpx.HTTPError:
                continue
            if modelos and modelos[0]["bytes"] <= tope:
                salida.append({"id": x["id"], "descargas": int(x.get("downloads") or 0), "gb": round(modelos[0]["bytes"] / 1e9, 1)})
            if len(salida) == 5:
                break
    if guardar:
        est["vistos"] = sorted(vistos | set(encontrados))
        est["novedades"] = salida or est.get("novedades") or []
        _guardar_curador(est)
    return salida


# ---------------------------------------------------------------- limpieza
def candidato_limpieza(ahora_s: float | None = None) -> dict | None:
    """El modelo mas pesado y sin usar que se pueda volver a bajar. Nunca uno de un rol o el cargado."""
    ahora_s = ahora_s or time.time()
    cfg = leer_config()
    dias = float(cfg.get("limpiezaDias", 30))
    roles = {str(v) for v in (cfg.get("roles") or {}).values()}
    cargado = getattr(gestor, "modelo", None)
    if isinstance(cargado, dict):
        roles.add(str(cargado.get("id")))
    raiz = carpeta_ia("carpetaModelos", "modelos-llm").resolve()
    manifiesto = {x.get("destino") for x in leer_json(KLEM / "modelos-descarga.json", {}).get("modelos", [])}
    rechazados = _curador().get("rechazados") or {}
    uso = _uso()
    mejor = None
    for m in leer_modelos():
        if m["id"] in roles or m.get("motor") == "strata" or ahora_s - float(rechazados.get(m["id"], 0)) < 90 * 86400:
            continue
        f = Path(m["archivo"])
        try:
            real = f.resolve()
            rel = real.relative_to(raiz.parent).as_posix()
            real.relative_to(raiz)
            est = real.stat()
        except (ValueError, OSError):
            continue
        ultimo = max([float(x) for x in uso.get(m["id"]) or []] + [est.st_mtime])
        if rel in manifiesto and est.st_size >= 5e9 and ahora_s - ultimo >= dias * 86400 and not RX_PARTE_GGUF.search(f.name):
            if not mejor or est.st_size > mejor["bytes"]:
                mejor = {"id": m["id"], "nombre": m.get("nombre", m["id"]), "archivo": str(real), "bytes": est.st_size,
                         "dias": int((ahora_s - ultimo) / 86400)}
    return mejor


def borrar_modelo(c: dict) -> None:
    """Solo el archivo principal: los datos de modelos.json quedan (si se vuelve a bajar, conserva sus ajustes). Lo
    vuelve a mirar todo por si cambio mientras se esperaba la respuesta (ej. ahora tiene un rol)."""
    actual = candidato_limpieza()
    if not actual or actual["id"] != c["id"] or actual["archivo"] != c["archivo"]:
        raise RuntimeError("cambio mientras esperaba la respuesta; no lo borro")
    Path(c["archivo"]).unlink()


async def preguntar_limpieza() -> None:
    c = await asyncio.to_thread(candidato_limpieza)
    if not c:
        return
    gb = c["bytes"] / 1e9
    ap = avisos.nueva_aprobacion(f"Borrar {c['nombre']}?", f"Lleva {c['dias']} dias sin usarse y ocupa {gb:.1f} GB. Se puede "
                                 "volver a bajar con linux/descargar-modelos.sh. Si rechazas, no pregunto por 90 dias.")
    if await _esperar_respuesta(ap["id"]) == "si":
        await asyncio.to_thread(borrar_modelo, c)
        gestor.evento(f"Borrado {c['nombre']}: {gb:.1f} GB libres mas")
    else:
        est = _curador()
        est.setdefault("rechazados", {})[c["id"]] = time.time()
        _guardar_curador(est)


# ---------------------------------------------------------------- revision semanal
async def retomar_instalaciones() -> None:
    """Lo que estaba bajando cuando se reinicio el orquestador sigue solo (reanuda los .parcial)."""
    for x in (_curador().get("instalando") or {}).values():
        try:
            r = await _instalar(x["repo"], x["archivo"])
            gestor.evento(f"Retomo la instalacion de {x['archivo']}: {r[:120]}")
        except Exception as e:
            gestor.evento(f"No pude retomar {x.get('archivo')}: {e}")


def _anotar_instalando(clave: str, datos: dict | None) -> None:
    est = _curador()
    pendientes = est.setdefault("instalando", {})
    if datos:
        pendientes[clave] = datos
    else:
        pendientes.pop(clave, None)
    _guardar_curador(est)


async def bucle_curador() -> None:
    await retomar_instalaciones()
    while True:
        await asyncio.sleep(600)
        try:
            revisar_propuestas()
            cfg, est = leer_config(), _curador()
            if time.time() - float(est.get("ultimaRevision", 0)) < 7 * 86400:
                continue
            est["ultimaRevision"] = time.time()
            _guardar_curador(est)
            if cfg.get("vigiaModelos", True):
                nuevos = await buscar_novedades()
                if nuevos:
                    texto = "\n".join(f"{x['id']} (desde {x['gb']} GB, {x['descargas']} descargas)" for x in nuevos)
                    gestor.evento("Modelos nuevos para mirar: " + ", ".join(x["id"] for x in nuevos))
                    await avisos.avisar("Klem Orchestrator: modelos nuevos", texto, 2, "sparkles")
            if cfg.get("limpiezaModelos", True):
                _en_fondo(preguntar_limpieza())
        except asyncio.CancelledError:
            raise
        except Exception as e:
            gestor.evento(f"Revision de modelos: {e}")


_al_iniciar_sin_curador = al_iniciar


async def al_iniciar():                            # noqa: F811
    await _al_iniciar_sin_curador()
    _en_fondo(bucle_curador())
