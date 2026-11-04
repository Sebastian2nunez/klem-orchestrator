"""Parte de orquestador.py: Quest (visor VR180 / 3D por WebXR). El asistente por voz vive en app.html (pestana Quest)
y usa lo que ya existe: /v1/audio/transcriptions (Whisper), /v1/chat/completions y /v1/audio/speech (Kokoro).

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.
Ojo: el microfono y el modo VR del navegador del Quest solo funcionan por https (la direccion de Tailscale)."""


@app.get("/quest-vr")
async def quest_vr():
    return FileResponse(AQUI / "quest-vr.html", headers={"Cache-Control": "no-cache"})
