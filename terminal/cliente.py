"""Cliente HTTP del orquestador para la terminal (lo usan klem.py y tui.py).

Habla con http://localhost:8080 (o KLEM_URL). Si el orquestador pide clave (claveRed) y se usa desde otro equipo,
se manda KLEM_CLAVE en la cabecera X-Clave. Solo depende de httpx."""
from __future__ import annotations

import json
import os
from typing import Iterator

import httpx

URL = os.environ.get("KLEM_URL", f"http://127.0.0.1:{os.environ.get('ORQ_PUERTO', '8080')}").rstrip("/")


class SinOrquestador(RuntimeError):
    """El orquestador no esta corriendo (o no responde)."""


def _cabeceras() -> dict:
    c = {"User-Agent": "klem-terminal"}
    if os.environ.get("KLEM_CLAVE"):
        c["X-Clave"] = os.environ["KLEM_CLAVE"]
    return c


class Cliente:
    def __init__(self, url: str = URL, timeout: float = 15) -> None:
        self.url = url
        self.http = httpx.Client(base_url=url, headers=_cabeceras(), timeout=timeout)

    # ------------------------------------------------------------ basicos
    def _pedir(self, metodo: str, ruta: str, **kw):
        try:
            r = self.http.request(metodo, ruta, **kw)
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:      # Windows no rechaza un puerto cerrado: se demora
            raise SinOrquestador(f"El orquestador no responde en {self.url}") from e
        if r.status_code >= 400:
            try:
                d = r.json()
                msg = d.get("error") if isinstance(d, dict) else None
                msg = msg.get("message") if isinstance(msg, dict) else msg
            except Exception:
                msg = r.text[:300]
            raise RuntimeError(f"{r.status_code}: {msg or r.reason_phrase}")
        return r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text

    def get(self, ruta: str, **kw):
        return self._pedir("GET", ruta, **kw)

    def post(self, ruta: str, datos: dict | None = None, **kw):
        return self._pedir("POST", ruta, json=datos or {}, **kw)

    def vivo(self) -> bool:
        try:
            return self.http.get("/health", timeout=2).json().get("app") == "klem"
        except (httpx.HTTPError, ValueError, AttributeError):
            return False

    # ------------------------------------------------------------ atajos
    def estado(self) -> dict:
        return self.get("/api/estado")

    def config(self) -> dict:
        return self.get("/api/config")

    def cargar(self, modelo: str) -> dict:
        return self._pedir("POST", "/api/cargar", json={"modelo": modelo}, timeout=600)

    def descargar(self) -> dict:
        return self._pedir("POST", "/api/descargar", json={}, timeout=120)

    # ------------------------------------------------------------ chat con streaming
    def chat_stream(self, mensajes: list[dict], modelo: str = "auto", pensar: bool = True,
                    max_tokens: int | None = None) -> Iterator[tuple[str, str]]:
        """Rinde (tipo, texto): tipo 'pensando' (razonamiento), 'texto' (respuesta), 'aviso' (carga/consulta),
        'error'. Usa la API compatible con OpenAI del orquestador."""
        cuerpo: dict = {"model": modelo, "messages": mensajes, "stream": True}
        if not pensar:
            cuerpo["chat_template_kwargs"] = {"enable_thinking": False, "reasoning_effort": "low"}
        if max_tokens:
            cuerpo["max_tokens"] = max_tokens
        try:
            with self.http.stream("POST", "/v1/chat/completions", json=cuerpo,
                                  timeout=httpx.Timeout(None, connect=5)) as r:
                if r.status_code >= 400:
                    r.read()
                    yield "error", f"{r.status_code}: {r.text[:300]}"
                    return
                for linea in r.iter_lines():
                    if linea.startswith(":"):
                        yield "aviso", linea[1:].strip()
                        continue
                    if not linea.startswith("data: ") or linea.strip() == "data: [DONE]":
                        continue
                    try:
                        d = json.loads(linea[6:])
                    except ValueError:
                        continue
                    if d.get("error"):
                        e = d["error"]
                        yield "error", e.get("message", str(e)) if isinstance(e, dict) else str(e)
                        return
                    for ch in d.get("choices") or []:
                        delta = ch.get("delta") or {}
                        if delta.get("reasoning_content"):
                            yield "pensando", delta["reasoning_content"]
                        if delta.get("content"):
                            yield "texto", delta["content"]
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:      # Windows no rechaza un puerto cerrado: se demora
            raise SinOrquestador(f"El orquestador no responde en {self.url}") from e
