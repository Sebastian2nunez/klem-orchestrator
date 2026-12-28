"""Parte de orquestador.py: seguimiento por pedido. Cada pedido a /v1 deja una linea en registros/pedidos.jsonl con lo
que tardo cada etapa (cola -> cargar modelo -> preparar -> primer token -> total), los tokens y si hubo recorte o
relectura. API /api/trazas (ultimos pedidos + medianas por etapa); se ve en el panel (/panel, "Pedidos").

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.
La parte 05 la llama con globals().get("guardar_traza"): sin esta parte el proxy anda igual."""

TRAZAS = LOGDIR / "pedidos.jsonl"
TRAZAS_MAX = 20 * 2**20                 # al pasar de 20 MB (meses: de aqui sale /esperas) se guarda como pedidos.anterior.jsonl y se empieza otro
ETAPAS = ("cola", "carga", "preparar", "primerToken", "generar", "total")


def _entre(t: dict, a: str, b: str) -> float | None:
    return round(t[b] - t[a], 2) if a in t and b in t else None


def fila_traza(reg: dict, t: dict) -> dict:
    fin = time.time()
    t = dict(t, _fin=fin)
    fila = {"inicio": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t.get("_llego", fin))), "fecha": time.strftime("%Y-%m-%d"), "hora": reg.get("hora"), "pide": reg.get("pide"), "modelo": reg.get("modelo"), "ruta": reg.get("ruta"),
            "estado": reg.get("estado"), "stream": t.get("_stream"), "mensajes": t.get("_msgs"),
            "herramientas": t.get("_tools"),
            "cola": _entre(t, "_llego", "_turno"), "carga": _entre(t, "_turno", "_cargado"),
            "preparar": _entre(t, "_cargado", "_listo"), "primerToken": _entre(t, "_listo", "_primer"),
            "generar": _entre(t, "_primer", "_fin"), "total": _entre(t, "_llego", "_fin")}
    for k in ("tokens", "ctx", "recorte", "releyo"):
        if reg.get(k) is not None:
            fila[k] = reg[k]
    if (fila["carga"] or 0) > 1:
        fila["causaCarga"] = t.get("_antes") or "desconocida"
    return fila


def causa_carga() -> str:
    """Que habia en la tarjeta al llegar el pedido: si despues hubo que cargar, esto dice por que (02-11)."""
    try:
        if gestor.modelo:
            return f"estaba {gestor.modelo['id']}"
        for e in gestor.eventos:
            if re.search(r"descarg|Modo juego|dejo de responder", str(e.get("texto"))):
                return f"sin modelo: {str(e['texto'])[:90]}"
        return "sin modelo: recien arrancado"
    except Exception:
        return "desconocida"


def guardar_traza(reg: dict, t: dict) -> None:
    if t.get("_guardada"):
        return
    t["_guardada"] = True
    guardar_fila(fila_traza(reg, t))


def guardar_fila(fila: dict) -> None:
    """Una linea en registros/pedidos.jsonl. Lo que no es chat (imagen, 3D, un trabajo de afuera) lleva "clase" (partes 41 y 42)."""
    linea = json.dumps(fila, ensure_ascii=False) + "\n"
    try:
        if TRAZAS.exists() and TRAZAS.stat().st_size > TRAZAS_MAX:
            plataforma.reemplazar(TRAZAS, TRAZAS.with_name("pedidos.anterior.jsonl"))
        with open(TRAZAS, "a", encoding="utf-8") as f:
            f.write(linea)
    except OSError:
        pass


def leer_trazas(n: int = 200) -> list[dict]:
    """Los ultimos n pedidos, el mas nuevo primero (lee solo el final del archivo)."""
    try:
        with open(TRAZAS, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 600 * max(1, n)))
            lineas = f.read().decode("utf-8", "replace").splitlines()[-n:]
    except OSError:
        return []
    salida = []
    for x in reversed(lineas):
        try:
            salida.append(json.loads(x))
        except ValueError:
            pass                        # la primera linea puede venir cortada por el seek
    return salida


def resumen_trazas(filas: list[dict]) -> dict:
    """Mediana, percentil 90 y maximo de cada etapa (en segundos), solo de los pedidos de texto."""
    res, filas = {}, [x for x in filas if not x.get("clase")]
    for e in ETAPAS:
        v = sorted(x[e] for x in filas if isinstance(x.get(e), (int, float)))
        if v:
            res[e] = {"p50": v[len(v) // 2], "p90": v[min(len(v) - 1, int(len(v) * 0.9))], "max": v[-1], "n": len(v)}
    return res


@app.get("/api/trazas")
async def api_trazas(n: int = 100):
    filas = await asyncio.to_thread(leer_trazas, max(1, min(n, 2000)))
    return {"pedidos": filas, "resumen": resumen_trazas(filas)}
