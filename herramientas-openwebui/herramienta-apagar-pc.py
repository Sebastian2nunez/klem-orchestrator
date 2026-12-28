"""
title: Control del PC (apagar / reiniciar)
author: Klem Orchestrator
version: 1.1
description: Apaga, reinicia o cancela el apagado del PC donde corre Open WebUI. Siempre con aviso previo y se puede cancelar.
"""

import os
import subprocess

from pydantic import BaseModel, Field


def _shutdown(*args: str) -> tuple[int, str]:
    try:
        if os.name == "nt":                      # shutdown de Windows: /s apagar, /r reiniciar, /a cancelar, tiempo en segundos
            if args[0] == "-c":
                args = ("/a",)
            else:
                args = ({"-h": "/s", "-r": "/r"}[args[0]], "/t", str(int(args[1].strip("+")) * 60), "/c", args[2])
        r = subprocess.run(["shutdown", *args], capture_output=True, text=True, timeout=15)
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as e:
        return 1, str(e)


class Tools:
    class Valves(BaseModel):
        minutos_aviso: int = Field(1, description="Minutos de aviso antes de apagar o reiniciar (minimo 1)")

    def __init__(self):
        self.valves = self.Valves()

    def _espera(self, minutos: int) -> int:
        """Minutos de espera (el shutdown de Linux programa por minutos)."""
        return max(1, int(self.valves.minutos_aviso), int(minutos))

    async def apagar_pc(self, minutos: int = 0, __event_emitter__=None) -> str:
        """
        Apaga el PC. Usala SOLO si el usuario pide explicitamente apagar el computador en su ultimo mensaje.
        :param minutos: en cuantos minutos apagar (0 = con el aviso minimo)
        """
        mins = self._espera(minutos)
        cod, txt = _shutdown("-h", f"+{mins}", "Apagado pedido desde Open WebUI")
        if cod != 0:
            return f"No se pudo programar el apagado: {txt or cod}. Puede que ya haya uno programado: cancelalo primero."
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": f"El PC se apaga en {mins} min", "done": True}})
        return (f"Listo: el PC se apagara en {mins} minuto(s). Dile al usuario que si fue un error puede pedir "
                "'cancela el apagado' antes de que pase ese tiempo.")

    async def reiniciar_pc(self, minutos: int = 0, __event_emitter__=None) -> str:
        """
        Reinicia el PC. Usala SOLO si el usuario pide explicitamente reiniciar el computador en su ultimo mensaje.
        :param minutos: en cuantos minutos reiniciar (0 = con el aviso minimo)
        """
        mins = self._espera(minutos)
        cod, txt = _shutdown("-r", f"+{mins}", "Reinicio pedido desde Open WebUI")
        if cod != 0:
            return f"No se pudo programar el reinicio: {txt or cod}. Puede que ya haya uno programado: cancelalo primero."
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": f"El PC se reinicia en {mins} min", "done": True}})
        return f"Listo: el PC se reiniciara en {mins} minuto(s). Se puede cancelar pidiendo 'cancela el apagado'."

    async def cancelar_apagado(self, __event_emitter__=None) -> str:
        """
        Cancela un apagado o reinicio programado del PC.
        """
        cod, txt = _shutdown("-c")
        if cod != 0:
            return "No habia ningun apagado o reinicio programado."
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": "Apagado cancelado", "done": True}})
        return "Listo: se cancelo el apagado/reinicio."
