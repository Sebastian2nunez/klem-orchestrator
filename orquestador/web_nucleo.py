"""Investigacion web optimizada para modelos locales.

Idea: en vez de pasarle al modelo paginas enteras (miles de tokens de menus, avisos y relleno), una sola
llamada busca, lee varias paginas EN PARALELO y devuelve solo los parrafos que responden la pregunta,
con fuentes numeradas [1], [2]... Menos llamadas = menos esperas; menos texto = mas contexto libre.

Busqueda: DuckDuckGo (sin clave). Opcional: una instancia SearXNG propia (valve searxng_url) o la API de Brave
(BRAVE_API_KEY). Si DuckDuckGo pide captcha NO se intenta saltarlo: se avisa y se usan APIs publicas para lo tecnico.
Cache en disco de 1 hora para no volver a bajar la misma pagina.
"""
from __future__ import annotations

import asyncio
import hashlib
import html as htmlmod
import json
import os
import re
import time
import unicodedata
from pathlib import Path
from urllib.parse import parse_qs, quote_plus, unquote, urlparse

import httpx

AQUI = Path(__file__).resolve().parent
CACHE = AQUI.parent / "cache-web"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
SALTAR = ("youtube.com", "youtu.be", "facebook.com", "instagram.com", "tiktok.com", "x.com", "twitter.com",
          "pinterest.", "linkedin.com/posts")
VACIAS = set("""a al algo como con contra cual cuales cuando de del desde donde el ella ellas ellos en entre era es esa ese
eso esta este esto estos fue ha hay la las le les lo los mas me mi muy no nos o para pero por que quien se ser si sin
sobre su sus tambien te tu un una uno y ya the a an and are as at be by for from how in is it of on or that the this
to was what when where which who why with does do can""".split())


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def _terminos(t: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9][a-z0-9\-\.]+", _norm(t)) if w not in VACIAS and len(w) > 1]


# ---------------------------------------------------------------- busqueda
class BuscadorBloqueado(RuntimeError):
    """El buscador pidio captcha o limito las consultas: no quiere decir que no haya resultados."""


_ddg_bloqueado_hasta = 0.0          # con captcha no se insiste: reintentar no lo arregla y empeora el bloqueo
ESPERA_BLOQUEO = 900
UA_API = {"User-Agent": "KlemOrchestrator/1.0 (asistente local personal)", "Accept": "application/json"}
SIN_ETIQUETAS = re.compile(r"<[^>]+>")


def separar_busquedas(texto: str) -> list[str]:
    """Las busquedas que pidio el modelo: separa por ; o coma y quita comillas (buscarian la frase exacta)."""
    return [c for c in (p.strip().strip("\"'“”").strip() for p in re.split(r"[;,\n]", str(texto or ""))) if c]


def _limpio(x: str) -> str:
    return htmlmod.unescape(SIN_ETIQUETAS.sub("", x or "")).strip()


async def _buscar_brave(cli: httpx.AsyncClient, consulta: str, n: int, clave: str) -> list[dict]:
    """API oficial de Brave Search (necesita BRAVE_API_KEY en ~/.config/klem/entorno)."""
    r = await cli.get("https://api.search.brave.com/res/v1/web/search", params={"q": consulta, "count": min(n, 20)},
                      headers={"Accept": "application/json", "X-Subscription-Token": clave}, timeout=12)
    r.raise_for_status()
    return [{"titulo": _limpio(x.get("title", "")), "url": x.get("url", ""), "resumen": _limpio(x.get("description", ""))}
            for x in (r.json().get("web") or {}).get("results", [])[:n]]


async def _buscar_apis_publicas(cli: httpx.AsyncClient, consulta: str, n: int) -> list[dict]:
    """Respaldo sin clave cuando no hay buscador general: Stack Exchange, GitHub y Wikipedia. Sirve para lo tecnico."""
    palabras = " ".join(_terminos(consulta)[:6]) or consulta

    async def stack(sitio: str) -> list[dict]:
        r = await cli.get("https://api.stackexchange.com/2.3/search/advanced", headers=UA_API, timeout=10, params={
            "q": palabras, "site": sitio, "pagesize": 3, "order": "desc", "sort": "relevance"})
        return [{"titulo": _limpio(x.get("title", "")), "url": x.get("link", ""), "resumen": ""}
                for x in r.json().get("items", [])]

    async def github() -> list[dict]:
        r = await cli.get("https://api.github.com/search/repositories", headers=UA_API, timeout=10,
                          params={"q": palabras, "per_page": 3})
        return [{"titulo": x.get("full_name", ""), "url": x.get("html_url", ""), "resumen": x.get("description") or ""}
                for x in r.json().get("items", [])]

    async def wikipedia(idioma: str) -> list[dict]:
        r = await cli.get(f"https://{idioma}.wikipedia.org/w/rest.php/v1/search/page", headers=UA_API, timeout=10,
                          params={"q": palabras, "limit": 2})
        return [{"titulo": x.get("title", ""), "url": f"https://{idioma}.wikipedia.org/wiki/{quote_plus(x.get('key', ''))}",
                 "resumen": _limpio(x.get("excerpt", ""))} for x in r.json().get("pages", [])]

    listas = await asyncio.gather(stack("askubuntu"), stack("superuser"), github(), wikipedia("es"), wikipedia("en"),
                                  return_exceptions=True)
    listas = [l for l in listas if not isinstance(l, Exception)]
    salida = [l[k] for k in range(max(map(len, listas), default=0)) for l in listas if k < len(l)]
    return [dict(x, parcial=True) for x in salida if x["url"]][:n]


async def _buscar_ddg(cli: httpx.AsyncClient, consulta: str, n: int) -> list[dict]:
    global _ddg_bloqueado_hasta
    if time.time() < _ddg_bloqueado_hasta:
        raise BuscadorBloqueado("DuckDuckGo pidio captcha hace poco")
    try:
        r = await cli.post("https://html.duckduckgo.com/html/", data={"q": consulta, "kl": "wt-wt"},
                           headers={"User-Agent": UA, "Referer": "https://html.duckduckgo.com/"})
        t = r.text
    except Exception as e:
        raise RuntimeError(f"no pude buscar: {e}")
    if r.status_code in (202, 403, 429) or "anomaly-modal" in t or "bots use DuckDuckGo" in t:
        _ddg_bloqueado_hasta = time.time() + ESPERA_BLOQUEO
        raise BuscadorBloqueado(f"DuckDuckGo pidio captcha (HTTP {r.status_code})")
    salida = []
    bloques = re.split(r'<div class="result results_links', t)[1:]
    for b in bloques:
        m = re.search(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not m:
            continue
        url = htmlmod.unescape(m.group(1))
        if "uddg=" in url:
            url = unquote(parse_qs(urlparse(url).query).get("uddg", [url])[0])
        if url.startswith("//"):
            url = "https:" + url
        if "duckduckgo.com/y.js" in url:          # anuncios
            continue
        s = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', b, re.S)
        limpio = lambda x: htmlmod.unescape(re.sub(r"<[^>]+>", "", x or "")).strip()
        salida.append({"titulo": limpio(m.group(2)), "url": url, "resumen": limpio(s.group(1) if s else "")})
        if len(salida) >= n:
            break
    return salida


async def buscar(cli: httpx.AsyncClient, consulta: str, n: int = 8, searxng: str = "") -> list[dict]:
    """SearXNG propio -> API de Brave (si hay clave) -> DuckDuckGo -> APIs publicas si DuckDuckGo no deja o falla."""
    if searxng:
        try:
            r = await cli.get(searxng.rstrip("/") + "/search", params={"q": consulta, "format": "json"}, timeout=12)
            res = [{"titulo": x.get("title", ""), "url": x.get("url", ""), "resumen": x.get("content", "")}
                   for x in r.json().get("results", [])[:n]]
            if res:
                return res
        except Exception:
            pass
    clave = os.environ.get("BRAVE_API_KEY", "").strip()
    if clave:
        try:
            res = await _buscar_brave(cli, consulta, n, clave)
            if res:
                return res
        except Exception:
            pass
    try:
        return await _buscar_ddg(cli, consulta, n)
    except RuntimeError as fallo:
        res = await _buscar_apis_publicas(cli, consulta, n)
        if res:
            return res
        raise fallo


# ---------------------------------------------------------------- lectura
def _cache_leer(url: str) -> str | None:
    f = CACHE / (hashlib.sha1(url.encode()).hexdigest() + ".json")
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        if time.time() - d["t"] < 3600:
            return d["texto"]
    except Exception:
        pass
    return None


def _cache_guardar(url: str, texto: str) -> None:
    try:
        CACHE.mkdir(exist_ok=True)
        (CACHE / (hashlib.sha1(url.encode()).hexdigest() + ".json")).write_text(
            json.dumps({"t": time.time(), "url": url, "texto": texto}, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def extraer_texto(html: str) -> str:
    """Texto principal de una pagina: sin menus, scripts ni pies; con titulos y listas como lineas."""
    h = re.sub(r"(?is)<(script|style|noscript|svg|nav|header|footer|aside|form|iframe|button)[^>]*>.*?</\1>", " ", html)
    h = re.sub(r"(?is)<!--.*?-->", " ", h)
    titulo = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
    cuerpo = None
    for etiqueta in ("article", "main"):
        ms = re.findall(rf"(?is)<{etiqueta}[^>]*>(.*?)</{etiqueta}>", h)
        if ms:
            mejor = max(ms, key=len)
            if len(re.sub(r"<[^>]+>", "", mejor)) > 800:
                cuerpo = mejor
                break
    h = cuerpo or h
    h = re.sub(r"(?is)<pre[^>]*>(.*?)</pre>", lambda k: "\n```\n" + re.sub(r"<[^>]+>", "", k.group(1)) + "\n```\n", h)
    h = re.sub(r"(?i)<h([1-4])[^>]*>", lambda k: "\n\n" + "#" * int(k.group(1)) + " ", h)
    h = re.sub(r"(?i)<li[^>]*>", "\n- ", h)
    h = re.sub(r"(?i)<(br|/p|/div|/li|/h[1-6]|/tr|/table|/section)[^>]*>", "\n", h)
    h = re.sub(r"(?i)</t[dh]>", " | ", h)
    t = htmlmod.unescape(re.sub(r"<[^>]+>", " ", h))
    t = re.sub(r"[ \t\r\f\v ]+", " ", t)
    t = re.sub(r"\n\s*\n+", "\n\n", t).strip()
    if titulo:
        t = "# " + htmlmod.unescape(titulo.group(1)).strip() + "\n\n" + t
    return t


async def leer(cli: httpx.AsyncClient, url: str) -> str:
    c = _cache_leer(url)
    if c is not None:
        return c
    r = await cli.get(url, headers={"User-Agent": UA, "Accept-Language": "es-CL,es;q=0.9,en;q=0.8"})
    tipo = r.headers.get("content-type", "")
    if "pdf" in tipo:
        texto = "[Es un PDF: no lo puedo leer como texto. Busca la version HTML o un resumen.]"
    elif "html" in tipo or "xml" in tipo or not tipo:
        texto = extraer_texto(r.text)
    elif "text" in tipo or "json" in tipo:
        texto = r.text
    else:
        texto = f"[Tipo de archivo no legible: {tipo}]"
    if r.status_code >= 400:
        texto = f"[La pagina respondio {r.status_code}]"
    _cache_guardar(url, texto)
    return texto


def fragmentos(texto: str, pregunta: str, max_chars: int = 2500) -> str:
    """Los parrafos que mas tienen que ver con la pregunta, en su orden original."""
    parrafos = [p.strip() for p in re.split(r"\n+", texto) if len(p.strip()) > 2]
    if not parrafos:
        return texto[:max_chars]
    # juntar parrafos muy cortos con el siguiente (una linea suelta pierde contexto)
    bloques, acc = [], ""
    for p in parrafos:
        if acc and len(acc) + len(p) > 900:
            bloques.append(acc)
            acc = ""
        acc = (acc + "\n" + p) if acc else p
        if len(acc) >= 300 and not p.startswith("#"):
            bloques.append(acc)
            acc = ""
    if acc:
        bloques.append(acc)
    terms = _terminos(pregunta)
    if not terms:
        return "\n\n".join(bloques)[:max_chars]
    pide_numeros = bool(re.search(r"(?i)cu[aá]nt|precio|fecha|cu[aá]ndo|a[nñ]o|porcentaje|how many|price|when|version", pregunta))
    puntos = []
    for i, b in enumerate(bloques):
        nb = _norm(b)
        s = 0.0
        for t in set(terms):
            c = nb.count(t)
            if c:
                s += 1.0 + min(c, 4) * 0.3
        if pide_numeros and re.search(r"\d", b):
            s += 0.5
        s += 0.3 if i == 0 else 0.0          # la entrada suele resumir
        s /= (1 + len(b) / 1500)              # no premiar bloques gigantes
        puntos.append((s, i))
    elegidos, total = [], 0
    for s, i in sorted(puntos, reverse=True):
        if s <= 0.3 and elegidos:
            break
        largo = len(bloques[i])
        if total + largo > max_chars and elegidos:
            continue
        elegidos.append(i)
        total += largo
        if total >= max_chars:
            break
    return "\n[...]\n".join(bloques[i][:max_chars] for i in sorted(elegidos))


# ---------------------------------------------------------------- investigar (todo en una llamada)
async def investigar(pregunta: str, consultas: list[str] | None = None, paginas: int = 4,
                     chars_por_pagina: int = 2500, searxng: str = "", avisar=None) -> str:
    consultas = [c for c in (consultas or []) if c.strip()] or [pregunta]
    async with httpx.AsyncClient(timeout=httpx.Timeout(15, connect=8), follow_redirects=True,
                                 headers={"User-Agent": UA}) as cli:
        if avisar:
            await avisar(f"Buscando: {consultas[0][:60]}")
        listas = await asyncio.gather(*(buscar(cli, c, 8, searxng) for c in consultas[:3]), return_exceptions=True)
        resultados, vistos, dominios = [], set(), {}
        # intercalar resultados de cada consulta, sin repetir url ni abusar de un mismo sitio
        for k in range(8):
            for lista in listas:
                if isinstance(lista, Exception) or k >= len(lista):
                    continue
                r = lista[k]
                u = r["url"]
                dom = urlparse(u).netloc.replace("www.", "")
                if not u.startswith("http") or u in vistos or any(s in u for s in SALTAR) or dominios.get(dom, 0) >= 2:
                    continue
                vistos.add(u)
                dominios[dom] = dominios.get(dom, 0) + 1
                resultados.append(r)
        if not resultados:
            errores = [l for l in listas if isinstance(l, Exception)]
            if errores:
                return (f"El buscador web NO funciono: {errores[0]}. Esto es una falla del buscador, no significa que no "
                        "exista informacion. No repitas la busqueda con otras palabras. Dile al usuario que internet no "
                        "esta disponible ahora y, si respondes de memoria, avisale que puede estar desactualizado y no "
                        "inventes nombres de programas, versiones ni URLs.")
            return "No encontre resultados para esas busquedas (el buscador si funciono). Prueba con menos palabras."
        elegidos = resultados[:max(1, min(8, paginas))]
        if avisar:
            await avisar(f"Leyendo {len(elegidos)} paginas...")

        async def una(r):
            try:
                return await asyncio.wait_for(leer(cli, r["url"]), timeout=18)
            except Exception as e:
                return f"[No se pudo leer: {type(e).__name__}]"
        textos = await asyncio.gather(*(una(r) for r in elegidos))
    hoy = time.strftime("%Y-%m-%d")
    partes = [f"Investigacion web (hoy es {hoy}). Pregunta: {pregunta}",
              "Responde usando estas fuentes y citalas como [1], [2]... Si no alcanzan o se contradicen, dilo. "
              "Al final pon la lista de fuentes con su URL.\n"]
    if any(r.get("parcial") for r in elegidos):
        partes.insert(1, "AVISO: el buscador general esta bloqueado; esto sale solo de Stack Exchange, GitHub y Wikipedia. "
                         "Algunas fuentes pueden no tener relacion: ignoralas. Dile al usuario que la busqueda fue parcial.")
    for i, (r, t) in enumerate(zip(elegidos, textos), 1):
        cuerpo = fragmentos(t, pregunta + " " + " ".join(consultas), chars_por_pagina) if not t.startswith("[") else t
        if (not cuerpo or cuerpo.startswith("[")) and r.get("resumen"):
            cuerpo = (cuerpo + "\nResumen del buscador: " + r["resumen"]).strip()
        partes.append(f"[{i}] {r['titulo']}\nURL: {r['url']}\n{cuerpo}\n")
    otros = resultados[len(elegidos):len(elegidos) + 4]
    if otros:
        partes.append("Otros resultados (no leidos):\n" + "\n".join(f"- {r['titulo']} | {r['url']} | {r['resumen'][:160]}" for r in otros))
    return "\n".join(partes)


async def leer_enfocado(url: str, enfoque: str = "", max_chars: int = 6000) -> str:
    async with httpx.AsyncClient(timeout=httpx.Timeout(20, connect=8), follow_redirects=True,
                                 headers={"User-Agent": UA}) as cli:
        t = await leer(cli, url)
    if enfoque:
        return f"URL: {url}\n" + fragmentos(t, enfoque, max_chars)
    return f"URL: {url}\n" + (t[:max_chars] + (f"\n[... {len(t) - max_chars} caracteres mas]" if len(t) > max_chars else ""))
