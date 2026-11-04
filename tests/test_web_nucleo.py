"""Busqueda web: un captcha del buscador no se confunde con "no hay resultados" y no se insiste."""
import asyncio
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "orquestador"))
import web_nucleo as w  # noqa: E402

CAPTCHA = "<html><div class='anomaly-modal__title'>Unfortunately, bots use DuckDuckGo too.</div></html>"
BUENO = ('<div class="result results_links"><a class="result__a" href="https://ejemplo.org/a">Titulo</a>'
         '<a class="result__snippet">Resumen</a></div>')


def cliente(responder, llamadas=None):
    def manejar(req: httpx.Request) -> httpx.Response:
        if llamadas is not None:
            llamadas.append(str(req.url))
        return responder(req)
    return httpx.AsyncClient(transport=httpx.MockTransport(manejar))


@pytest.fixture(autouse=True)
def limpio(monkeypatch):
    monkeypatch.setattr(w, "_ddg_bloqueado_hasta", 0.0)
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)


def _publicas_vacias(req):
    if "duckduckgo" in req.url.host:
        return httpx.Response(202, text=CAPTCHA)
    return httpx.Response(200, json={"items": [], "pages": []})


def test_resultados_normales_de_duckduckgo():
    async def correr():
        async with cliente(lambda r: httpx.Response(200, text=BUENO)) as c:
            return await w.buscar(c, "algo")
    assert asyncio.run(correr())[0]["url"] == "https://ejemplo.org/a"


def test_captcha_sin_respaldo_avisa_el_bloqueo(monkeypatch):
    llamadas = []

    async def correr():
        async with cliente(_publicas_vacias, llamadas) as c:
            with pytest.raises(w.BuscadorBloqueado):
                await w.buscar(c, "algo")
            with pytest.raises(w.BuscadorBloqueado):
                await w.buscar(c, "otra cosa")
    asyncio.run(correr())
    assert sum("duckduckgo" in u for u in llamadas) == 1          # con captcha no se insiste


def test_captcha_usa_apis_publicas_y_las_marca_como_parciales():
    def responder(req):
        if "duckduckgo" in req.url.host:
            return httpx.Response(202, text=CAPTCHA)
        if "github" in req.url.host:
            return httpx.Response(200, json={"items": [{"full_name": "a/b", "html_url": "https://github.com/a/b"}]})
        return httpx.Response(500)

    async def correr():
        async with cliente(responder) as c:
            return await w.buscar(c, "fondo animado cosmic")
    res = asyncio.run(correr())
    assert [r["url"] for r in res] == ["https://github.com/a/b"] and res[0]["parcial"]


def test_brave_tiene_prioridad_si_hay_clave(monkeypatch):
    monkeypatch.setenv("BRAVE_API_KEY", "clave-de-prueba")
    vistas = []

    def responder(req):
        vistas.append(req.headers.get("x-subscription-token"))
        return httpx.Response(200, json={"web": {"results": [
            {"title": "<strong>T</strong>", "url": "https://b.org", "description": "d"}]}})

    async def correr():
        async with cliente(responder) as c:
            return await w.buscar(c, "algo")
    res = asyncio.run(correr())
    assert res[0]["titulo"] == "T" and vistas == ["clave-de-prueba"]


def test_investigar_no_dice_sin_resultados_cuando_esta_bloqueado(monkeypatch):
    real = httpx.AsyncClient
    monkeypatch.setattr(w.httpx, "AsyncClient",
                        lambda **k: real(transport=httpx.MockTransport(_publicas_vacias)))
    texto = asyncio.run(w.investigar("algo"))
    assert "NO funciono" in texto and "captcha" in texto and "No encontre" not in texto


def test_separar_busquedas_con_comas_y_comillas():
    esperado = ["pop os cosmic", "wallpaper engine 2026"]
    assert w.separar_busquedas('"pop os cosmic", "wallpaper engine 2026"') == esperado
    assert w.separar_busquedas("pop os cosmic; wallpaper engine 2026") == esperado
    assert w.separar_busquedas("") == []
