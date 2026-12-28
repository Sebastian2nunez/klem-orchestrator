"""Parte de orquestador.py: la pagina de esperas (/esperas): cuanto se espera por semana, que cambio de modelo cuesta mas y cuanto ahorra
la fila compartida de la tarjeta. Los calculos viven en orquestador/esperas.py.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.

Los pedidos del chat ya quedan en registros/pedidos.jsonl (parte 21) y los trabajos de afuera tambien (parte 41). Aqui se agrega lo que Klem
mismo hace con la tarjeta (imagen, video, voz, 3D): lo dice el turno, que es por donde pasa todo."""
import esperas

_tomar_sin_esperas, _soltar_sin_esperas = Turno.tomar, Turno.soltar


async def _tomar_con_esperas(self, mid: str | None = None) -> None:
    t0 = time.time()
    await _tomar_sin_esperas(self, mid)
    self.pedido = t0


def _soltar_con_esperas(self) -> None:
    motivo, pedido, desde = self.motivo, getattr(self, "pedido", None), self.desde
    self.pedido = None
    _soltar_sin_esperas(self)
    if not motivo or pedido is None or motivo == "modo-juego" or motivo.startswith("trabajo "):
        return
    try:
        clase, fin = esperas.clase_de(motivo), time.time()
        if clase == "otro" or any(m["id"] == motivo for m in leer_modelos()):
            return                                     # el id de un modelo: es un pedido de texto y lo anota la parte 21
        guardar_fila({"inicio": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(pedido)), "fecha": time.strftime("%Y-%m-%d"), "hora": ahora(),
                      "clase": clase, "pide": clase, "cola": round(max(0, desde - pedido), 1), "duro": round(fin - desde, 1),
                      "total": round(fin - pedido, 1)})
    except Exception:
        pass                                           # medir nunca puede dejar el turno tomado


Turno.tomar, Turno.soltar = _tomar_con_esperas, _soltar_con_esperas


def _filas_esperas() -> list[dict]:
    return esperas.leer(TRAZAS.parent, {m["id"]: m["nombre"] for m in leer_modelos()})


@app.get("/esperas")
async def pagina_esperas():
    return FileResponse(AQUI / "esperas.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/esperas")
async def api_esperas(semanas: int = 12):
    return await asyncio.to_thread(lambda: esperas.resumen(_filas_esperas(), max(1, min(semanas, 104))))


@app.get("/api/esperas.csv")
async def api_esperas_csv():
    texto = await asyncio.to_thread(lambda: esperas.a_csv(_filas_esperas()))
    return Response(content=texto, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=esperas-klem.csv"})
