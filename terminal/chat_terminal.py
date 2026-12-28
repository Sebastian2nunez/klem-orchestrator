"""klem chat: conversacion en la terminal con el chat propio del orquestador (mismo historial que la app y la TUI).

Comandos dentro del chat:  /nuevo  /chats  /abrir N  /modelo X  /herramientas web,archivos,terminal,imagen,voz
/carpeta RUTA  /pensar si|mucho|no  /info  /ayuda  /salir.  Ctrl+C mientras responde = detener la respuesta."""
from __future__ import annotations

import json
import sys

import httpx

from cliente import Cliente

AYUDA = __doc__.split("\n\n", 1)[1]


def _c(t: str, cod: str) -> str:
    return f"\033[{cod}m{t}\033[0m" if sys.stdout.isatty() else t


TTY = sys.stdout.isatty()


def _estado(t: str) -> None:
    """Linea de estado pasajera (pensando, cargando...): solo en una terminal de verdad."""
    if TTY:
        print("\r\033[K" + _c(t, "2"), end="\r", flush=True)


def _limpiar() -> str:
    return "\r\033[K" if TTY else ""


def _ultimo_chat(cli: Cliente) -> dict | None:
    chats = cli.get("/api/chats")["chats"]
    return chats[0] if chats else None


def _mostrar_historial(chat: dict, n: int = 6) -> None:
    visibles = [m for m in chat.get("mensajes", []) if m["rol"] in ("user", "assistant") and m["contenido"]]
    for m in visibles[-n:]:
        quien = _c("tu", "36") if m["rol"] == "user" else _c("ia", "35")
        print(f"{quien} {m['contenido'][:600]}")
    if visibles:
        print(_c("─" * 40, "2"))


def _responder_aprobacion(cli: Cliente, ev: dict) -> None:
    print("\n" + _c(f"⚠ {ev.get('titulo')}", "33"))
    print(_c(ev.get("mensaje", ""), "2"))
    try:
        r = input(_c("¿Permitir? [s/N] ", "33")).strip().lower()
    except EOFError:
        r = ""
    cli.post(f"/api/aprobaciones/{ev['id']}/{'si' if r in ('s', 'si', 'sí', 'y') else 'no'}")


def _seguir_stream(cli: Cliente, ruta: str, datos: dict | None, cid: str) -> None:
    """Lee el SSE de una respuesta y la muestra. Ctrl+C detiene la respuesta en el servidor."""
    pensando = escribiendo = False
    try:
        metodo = "POST" if datos is not None else "GET"
        with cli.http.stream(metodo, ruta, json=datos, timeout=httpx.Timeout(None, connect=5)) as r:
            if r.status_code >= 400:
                r.read()
                print(_c(f"Error {r.status_code}: {r.text[:300]}", "31"))
                return
            for linea in r.iter_lines():
                if not linea.startswith("data: ") or linea == "data: [DONE]":
                    continue
                ev = json.loads(linea[6:])
                t = ev.get("t")
                if t == "pensando" and not pensando and not escribiendo:
                    _estado("pensando…")
                    pensando = True
                elif t == "texto":
                    if not escribiendo:
                        print(_limpiar() + _c("ia ", "35"), end="")
                        escribiendo = True
                    print(ev["texto"], end="", flush=True)
                elif t == "herramienta":
                    args = json.dumps(ev.get("args") or {}, ensure_ascii=False)
                    print(("\n" if escribiendo else _limpiar()) + _c(f"⚙ {ev['nombre']} {args[:120]}", "36"))
                    escribiendo = pensando = False
                elif t == "resultado":
                    primera = (ev.get("texto") or "").strip().splitlines()[:1]
                    print(_limpiar() + _c(f"  ↳ {primera[0][:140] if primera else '(sin salida)'}", "2"))
                    for a in ev.get("adjuntos") or []:
                        print(_c(f"  📎 {a.get('tipo')}: {cli.url}{a.get('url')}", "34"))
                elif t == "aprobacion":
                    _responder_aprobacion(cli, ev)
                elif t == "aviso" and not escribiendo:
                    _estado(f"[{ev.get('texto', '')}]")
                elif t == "error":
                    print("\n" + _c(f"Error: {ev.get('texto')}", "31"))
                elif t == "fin":
                    st = ev.get("stats") or {}
                    vel = f" · {st['predicted_per_second']:.0f} t/s" if st.get("predicted_per_second") else ""
                    print("\n" + _c(f"{ev.get('modelo', '')} · {ev.get('segundos', 0)} s{vel}", "2"))
    except KeyboardInterrupt:
        cli.post(f"/api/chats/{cid}/detener")
        print(_c("\n(detenido)", "33"))


def chat_interactivo(cli: Cliente, modelo: str, cid: str = "") -> int:
    try:
        import readline  # noqa: F401  (flechas e historial en input)
    except ImportError:
        pass
    if cid:
        chat = cli.get(f"/api/chats/{cid}")
    else:
        chat = cli.post("/api/chats", {"modelo": modelo, "herramientas": ["web"]})
    print(_c(f"Chat «{chat['titulo']}» · modelo {chat['modelo']} · herramientas: {', '.join(chat['herramientas']) or 'ninguna'}",
             "2") + _c("   /ayuda", "2"))
    _mostrar_historial(chat)
    while True:
        try:
            texto = input(_c("tu ", "36")).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not texto:
            continue
        if texto.startswith("/"):
            cmd, _, arg = texto[1:].partition(" ")
            arg = arg.strip()
            if cmd in ("salir", "q", "exit"):
                return 0
            if cmd == "ayuda":
                print(AYUDA)
            elif cmd == "nuevo":
                chat = cli.post("/api/chats", {"modelo": chat["modelo"], "herramientas": chat["herramientas"],
                                               "carpeta": chat.get("carpeta", "")})
                print(_c("Chat nuevo", "2"))
            elif cmd == "chats":
                for i, x in enumerate(cli.get("/api/chats")["chats"][:15], 1):
                    print(f"{i:>2}. {x['titulo']}" + _c(f"  {x['id']}", "2"))
            elif cmd == "abrir":
                lista = cli.get("/api/chats")["chats"]
                elegido = lista[int(arg) - 1]["id"] if arg.isdigit() and 0 < int(arg) <= len(lista) else arg
                chat = cli.get(f"/api/chats/{elegido}")
                _mostrar_historial(chat)
            elif cmd == "modelo" and arg:
                chat = cli.post(f"/api/chats/{chat['id']}", {"modelo": arg})
                print(_c(f"modelo: {chat['modelo']}", "2"))
            elif cmd == "herramientas":
                grupos = [g.strip() for g in arg.split(",") if g.strip()]
                chat = cli.post(f"/api/chats/{chat['id']}", {"herramientas": grupos})
                print(_c(f"herramientas: {', '.join(chat['herramientas']) or 'ninguna'}", "2"))
            elif cmd == "carpeta":
                chat = cli.post(f"/api/chats/{chat['id']}", {"carpeta": arg})
                print(_c(f"carpeta: {chat['carpeta'] or '(la de programador.json)'}", "2"))
            elif cmd == "pensar":
                chat = cli.post(f"/api/chats/{chat['id']}", {"pensar": arg.lower() not in ("no", "off", "0"), "aFondo": arg.lower() in ("mucho", "fondo")})
                print(_c("pensar: " + ("a fondo" if chat.get("aFondo") else "segun la tarea" if chat["pensar"] else "no"), "2"))
            elif cmd == "info":
                print(json.dumps({k: chat.get(k) for k in ("id", "titulo", "modelo", "herramientas", "carpeta", "pensar")},
                                 ensure_ascii=False))
            else:
                print(_c("Comando desconocido. /ayuda", "33"))
            continue
        _seguir_stream(cli, f"/api/chats/{chat['id']}/enviar", {"texto": texto}, chat["id"])
