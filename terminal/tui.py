"""klem tui: pantalla completa del orquestador en la terminal (Textual).

A la izquierda el sistema en vivo (modelo, VRAM, RAM, contexto, servicios) y tus chats; al centro el chat (el mismo
historial que la app); abajo los eventos. Las aprobaciones (comandos, cambios de archivos) aparecen como ventana."""
from __future__ import annotations

import json
import time

import httpx
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Footer, Input, Label, ListItem, ListView, Markdown, RichLog, Static

from cliente import Cliente, SinOrquestador

GRUPOS = ("web", "archivos", "terminal", "imagen", "voz")


def _barra(usado: float, total: float, ancho: int = 18) -> Text:
    t = Text()
    if not total:
        return t
    f = max(0.0, min(1.0, usado / total))
    n = round(f * ancho)
    t.append("█" * n, style="green" if f < 0.75 else "yellow" if f < 0.92 else "red")
    t.append("░" * (ancho - n), style="grey35")
    return t


class Aprobacion(ModalScreen[bool]):
    DEFAULT_CSS = """
    Aprobacion { align: center middle; }
    #caja { width: 72; height: auto; max-height: 80%; border: thick $warning; background: $panel; padding: 1 2; }
    #botones { height: auto; margin-top: 1; align-horizontal: right; }
    #botones Button { margin-left: 1; }
    """

    def __init__(self, titulo: str, mensaje: str) -> None:
        super().__init__()
        self.titulo, self.mensaje = titulo, mensaje

    def compose(self) -> ComposeResult:
        with Vertical(id="caja"):
            yield Label(f"[b]⚠ {self.titulo}[/b]")
            yield Static(self.mensaje)
            with Horizontal(id="botones"):
                yield Button("Rechazar", id="no", variant="error")
                yield Button("Permitir", id="si", variant="success")

    @on(Button.Pressed)
    def responder(self, ev: Button.Pressed) -> None:
        self.dismiss(ev.button.id == "si")


class Elegir(ModalScreen[str]):
    """Ventana para escribir un valor (modelo a cargar, carpeta del chat...)."""
    DEFAULT_CSS = """
    Elegir { align: center middle; }
    #caja { width: 64; height: auto; border: thick $accent; background: $panel; padding: 1 2; }
    """

    def __init__(self, titulo: str, valor: str = "", ayuda: str = "") -> None:
        super().__init__()
        self.titulo, self.valor, self.ayuda = titulo, valor, ayuda

    def compose(self) -> ComposeResult:
        with Vertical(id="caja"):
            yield Label(f"[b]{self.titulo}[/b]")
            if self.ayuda:
                yield Static(self.ayuda, classes="tenue")
            yield Input(value=self.valor, id="valor")

    @on(Input.Submitted)
    def listo(self, ev: Input.Submitted) -> None:
        self.dismiss(ev.value.strip())

    def key_escape(self) -> None:
        self.dismiss("")


class Mensaje(Vertical):
    """Un mensaje del chat: encabezado (quien), razonamiento opcional y el texto en Markdown."""
    DEFAULT_CSS = """
    Mensaje { height: auto; margin: 0 0 1 0; padding: 0 1; }
    Mensaje.tu { border-left: thick $accent; background: $boost; }
    Mensaje.ia { border-left: thick $success; }
    Mensaje .quien { color: $text-muted; }
    Mensaje .razon { color: $text-disabled; height: auto; max-height: 6; overflow-y: auto; }
    Mensaje .herr { color: $secondary; }
    Mensaje Markdown { margin: 0; padding: 0; }
    """

    def __init__(self, rol: str, texto: str = "", quien: str = "") -> None:
        super().__init__(classes="tu" if rol == "user" else "ia")
        self.rol, self.texto, self.quien = rol, texto, quien or ("tu" if rol == "user" else "ia")
        self.razon = ""
        self._ultimo = 0.0

    def compose(self) -> ComposeResult:
        yield Label(self.quien, classes="quien")
        yield Static("", classes="razon")
        yield Markdown(self.texto)

    def on_mount(self) -> None:
        self.query_one(".razon", Static).display = False

    def agregar(self, t: str) -> None:
        self.texto += t
        if time.time() - self._ultimo > 0.12:        # Markdown se redibuja entero: no en cada token
            self.refrescar()

    def refrescar(self) -> None:
        self._ultimo = time.time()
        self.query_one(Markdown).update(self.texto)

    def pensar(self, t: str) -> None:
        self.razon += t
        r = self.query_one(".razon", Static)
        r.display = True
        r.update("💭 " + self.razon[-500:].replace("\n", " "))

    def linea(self, texto: str) -> None:
        self.mount(Static(texto, classes="herr"), before=self.query_one(Markdown))


class KlemTUI(App):
    TITLE = "Klem Orchestrator"
    CSS = """
    Screen { layout: vertical; }
    #cuerpo { height: 1fr; }
    #lado { width: 34; border-right: solid $panel-lighten-2; padding: 0 1; }
    #sistema { height: auto; margin-bottom: 1; }
    #chats { height: 1fr; }
    #centro { width: 1fr; }
    #conversacion { height: 1fr; padding: 0 1; }
    #estado_chat { height: 1; color: $text-muted; padding: 0 1; }
    #entrada { margin: 0 1; }
    #eventos { height: 7; border-top: solid $panel-lighten-2; color: $text-muted; }
    .tenue { color: $text-muted; }
    """
    BINDINGS = [
        Binding("ctrl+n", "nuevo", "Chat nuevo"),
        Binding("ctrl+l", "cargar", "Cargar modelo"),
        Binding("ctrl+d", "descargar", "Descargar"),
        Binding("ctrl+t", "herramientas", "Herramientas"),
        Binding("ctrl+o", "carpeta", "Carpeta"),
        Binding("ctrl+s", "detener", "Detener"),
        Binding("ctrl+q", "quit", "Salir"),
    ]

    def __init__(self, cli: Cliente, modelo: str = "auto") -> None:
        super().__init__()
        self.cli, self.modelo = cli, modelo
        self.chat: dict | None = None
        self.respondiendo = False
        self.eventos_vistos: set = set()

    # ------------------------------------------------------------ armado
    def compose(self) -> ComposeResult:
        with Horizontal(id="cuerpo"):
            with Vertical(id="lado"):
                yield Static("", id="sistema")
                yield Label("[b]Chats[/b]  [dim]ctrl+n nuevo[/dim]")
                yield ListView(id="chats")
            with Vertical(id="centro"):
                yield VerticalScroll(id="conversacion")
                yield Static("", id="estado_chat")
                yield Input(placeholder="Escribe y Enter · /modelo X · /herramientas web,archivos · /pensar no",
                            id="entrada")
        yield RichLog(id="eventos", max_lines=200, markup=False, wrap=True)
        yield Footer()

    def on_mount(self) -> None:
        self.refrescar_sistema()
        self.cargar_lista()
        self.set_interval(2, self.refrescar_sistema)
        self.query_one("#entrada", Input).focus()

    # ------------------------------------------------------------ sistema en vivo
    @work(thread=True, exclusive=True, group="estado")
    def refrescar_sistema(self) -> None:
        try:
            e = self.cli.estado()
        except (SinOrquestador, RuntimeError, httpx.HTTPError) as err:
            self.call_from_thread(self.query_one("#sistema", Static).update, Text(f"✖ {err}", style="red"))
            return
        self.call_from_thread(self._pintar_sistema, e)

    def _pintar_sistema(self, e: dict) -> None:
        t = Text()
        m = e.get("modelo")
        colores = {"listo": "green", "cargando": "yellow", "descargando": "yellow", "error": "red"}
        t.append("● " if m else "○ ", style=colores.get(e.get("estado"), "grey50"))
        t.append((m["nombre"] if m else "sin modelo") + "\n", style="bold")
        if m and m.get("roles"):
            t.append("  " + ", ".join(m["roles"]) + "\n", style="grey62")
        ctx, v, r = e.get("contexto") or {}, e.get("vram"), e.get("ram")
        if v:
            t.append("VRAM ")
            t.append_text(_barra(v["usado"], v["total"]))
            t.append(f" {v['usado'] / 1024:.1f}/{v['total'] / 1024:.0f}G  {v['temp']}°\n", style="grey62")
        if r:
            t.append("RAM  ")
            t.append_text(_barra(r["usado"], r["total"]))
            t.append(f" {r['usado']:.0f}/{r['total']:.0f}G\n", style="grey62")
        if ctx.get("ctx"):
            t.append("ctx  ")
            t.append_text(_barra(ctx["usado"], ctx["ctx"]))
            t.append(f" {ctx['usado'] // 1000}k/{ctx['ctx'] // 1000}k\n", style="grey62")
        servicios = e.get("servicios") or {}
        t.append(" ".join(("●" if on else "○") + n[:6] for n, on in servicios.items()) + "\n", style="grey62")
        if e.get("esperando"):
            t.append(f"{e['esperando']} en cola\n", style="yellow")
        for a in (e.get("avisosConfig") or [])[:2]:
            t.append("! " + a[:60] + "\n", style="yellow")
        self.query_one("#sistema", Static).update(t)
        log = self.query_one("#eventos", RichLog)
        for x in reversed(e.get("eventos") or []):
            clave = (x["hora"], x["texto"])
            if clave not in self.eventos_vistos:
                self.eventos_vistos.add(clave)
                log.write(f"{x['hora']}  {x['texto']}")

    # ------------------------------------------------------------ chats
    @work(thread=True, group="lista")
    def cargar_lista(self, abrir_primero: bool = True) -> None:
        try:
            chats = self.cli.get("/api/chats")["chats"]
        except Exception:
            return
        self.call_from_thread(self._pintar_lista, chats, abrir_primero)

    def _pintar_lista(self, chats: list, abrir_primero: bool) -> None:
        lista = self.query_one("#chats", ListView)
        lista.clear()
        for c in chats[:60]:
            item = ListItem(Label(("◐ " if c.get("generando") else "") + c["titulo"][:30]))
            item.chat_id = c["id"]
            lista.append(item)
        if abrir_primero and self.chat is None:
            if chats:
                self.abrir_chat(chats[0]["id"])
            else:
                self.action_nuevo()

    @on(ListView.Selected, "#chats")
    def elegido(self, ev: ListView.Selected) -> None:
        cid = getattr(ev.item, "chat_id", None)
        if cid and not self.respondiendo:
            self.abrir_chat(cid)

    @work(thread=True, group="abrir")
    def abrir_chat(self, cid: str) -> None:
        chat = self.cli.get(f"/api/chats/{cid}")
        self.call_from_thread(self._pintar_chat, chat)

    def _pintar_chat(self, chat: dict) -> None:
        self.chat = chat
        conv = self.query_one("#conversacion", VerticalScroll)
        conv.remove_children()
        for m in chat.get("mensajes", []):
            if m["rol"] == "user":
                conv.mount(Mensaje("user", m["contenido"]))
            elif m["rol"] == "assistant" and (m["contenido"] or (m["extra"] or {}).get("error")):
                texto = m["contenido"] or f"⚠ {m['extra'].get('error')}"
                conv.mount(Mensaje("assistant", texto, m["extra"].get("modelo") or "ia"))
        conv.scroll_end(animate=False)
        self._pintar_estado_chat()

    def _pintar_estado_chat(self, extra: str = "") -> None:
        c = self.chat or {}
        txt = f"{c.get('titulo', '')}  ·  modelo {c.get('modelo', '?')}  ·  {', '.join(c.get('herramientas') or []) or 'sin herramientas'}"
        if c.get("carpeta"):
            txt += f"  ·  📁 {c['carpeta']}"
        if c.get("aFondo") or not c.get("pensar", True):
            txt += "  ·  piensa a fondo" if c.get("aFondo") else "  ·  sin pensar"
        self.query_one("#estado_chat", Static).update(Text(txt + (f"  ·  {extra}" if extra else ""), style="grey62"))

    # ------------------------------------------------------------ enviar
    @on(Input.Submitted, "#entrada")
    def enviar(self, ev: Input.Submitted) -> None:
        texto = ev.value.strip()
        if not texto or self.chat is None:
            return
        ev.input.value = ""
        if texto.startswith("/"):
            self.comando(texto)
            return
        if self.respondiendo:
            self.notify("Todavia estoy respondiendo (ctrl+s para detener)", severity="warning")
            return
        conv = self.query_one("#conversacion", VerticalScroll)
        conv.mount(Mensaje("user", texto))
        caja = Mensaje("assistant", "", "ia")
        conv.mount(caja)
        conv.scroll_end(animate=False)
        self.respondiendo = True
        self.stream(self.chat["id"], texto, caja)

    @work(thread=True, group="stream")
    def stream(self, cid: str, texto: str, caja: Mensaje) -> None:
        conv = self.query_one("#conversacion", VerticalScroll)
        try:
            with self.cli.http.stream("POST", f"/api/chats/{cid}/enviar", json={"texto": texto},
                                      timeout=httpx.Timeout(None, connect=5)) as r:
                if r.status_code >= 400:
                    r.read()
                    self.call_from_thread(caja.agregar, f"⚠ {r.status_code}: {r.text[:200]}")
                    return
                for linea in r.iter_lines():
                    if not linea.startswith("data: ") or linea == "data: [DONE]":
                        continue
                    ev = json.loads(linea[6:])
                    t = ev.get("t")
                    if t == "texto":
                        self.call_from_thread(caja.agregar, ev["texto"])
                    elif t == "pensando":
                        self.call_from_thread(caja.pensar, ev["texto"])
                    elif t == "herramienta":
                        args = json.dumps(ev.get("args") or {}, ensure_ascii=False)[:90]
                        self.call_from_thread(caja.linea, f"⚙ {ev['nombre']} {args}")
                    elif t == "resultado":
                        primera = (ev.get("texto") or "").strip().splitlines()[:1]
                        self.call_from_thread(caja.linea, "  ↳ " + (primera[0][:100] if primera else "(sin salida)"))
                        for a in ev.get("adjuntos") or []:
                            self.call_from_thread(caja.linea, f"  📎 {a.get('tipo')}: {self.cli.url}{a.get('url')}")
                    elif t == "aprobacion":
                        self.call_from_thread(self._pedir_aprobacion, ev)
                    elif t == "aviso":
                        self.call_from_thread(self._pintar_estado_chat, ev.get("texto", ""))
                    elif t == "error":
                        self.call_from_thread(caja.agregar, f"\n\n⚠ {ev.get('texto')}")
                    elif t == "fin":
                        st = ev.get("stats") or {}
                        vel = f" · {st['predicted_per_second']:.0f} t/s" if st.get("predicted_per_second") else ""
                        self.call_from_thread(self._pintar_estado_chat, f"{ev.get('modelo', '')} {ev.get('segundos', 0)} s{vel}")
                    self.call_from_thread(conv.scroll_end, animate=False)
        except Exception as e:
            self.call_from_thread(caja.agregar, f"\n\n⚠ {type(e).__name__}: {e}")
        finally:
            self.call_from_thread(caja.refrescar)
            self.respondiendo = False
            self.call_from_thread(self.cargar_lista, False)

    def _pedir_aprobacion(self, ev: dict) -> None:
        def respuesta(si: bool | None) -> None:
            self.responder_aprobacion(ev["id"], bool(si))
        self.push_screen(Aprobacion(ev.get("titulo", "Permiso"), ev.get("mensaje", "")), respuesta)

    @work(thread=True)
    def responder_aprobacion(self, aid: str, si: bool) -> None:
        try:
            self.cli.post(f"/api/aprobaciones/{aid}/{'si' if si else 'no'}")
        except Exception as e:
            self.call_from_thread(self.notify, f"No pude responder: {e}", severity="error")

    # ------------------------------------------------------------ comandos y acciones
    def comando(self, texto: str) -> None:
        cmd, _, arg = texto[1:].partition(" ")
        arg = arg.strip()
        cambios: dict = {}
        if cmd == "modelo" and arg:
            cambios["modelo"] = arg
        elif cmd == "herramientas":
            cambios["herramientas"] = [g.strip() for g in arg.split(",") if g.strip()]
        elif cmd == "pensar":
            cambios.update(pensar=arg.lower() not in ("no", "off", "0"), aFondo=arg.lower() in ("mucho", "fondo"))
        elif cmd == "carpeta":
            cambios["carpeta"] = arg
        elif cmd == "titulo" and arg:
            cambios["titulo"] = arg
        else:
            self.notify("Comandos: /modelo X · /herramientas a,b · /pensar si|mucho|no · /carpeta RUTA · /titulo T")
            return
        self.cambiar_chat(cambios)

    @work(thread=True)
    def cambiar_chat(self, cambios: dict) -> None:
        if not self.chat:
            return
        chat = self.cli.post(f"/api/chats/{self.chat['id']}", cambios)
        chat["mensajes"] = self.chat.get("mensajes", [])
        self.chat = chat
        self.call_from_thread(self._pintar_estado_chat)
        if "titulo" in cambios:
            self.call_from_thread(self.cargar_lista, False)

    @work(thread=True)
    def action_nuevo(self) -> None:
        base = self.chat or {}
        chat = self.cli.post("/api/chats", {"modelo": base.get("modelo") or self.modelo,
                                            "herramientas": base.get("herramientas") or ["web"],
                                            "carpeta": base.get("carpeta", "")})
        chat["mensajes"] = []
        self.call_from_thread(self._pintar_chat, chat)
        self.call_from_thread(self.cargar_lista, False)

    def action_cargar(self) -> None:
        def cargar(nombre: str | None) -> None:
            if nombre:
                self.pedir_carga(nombre)
        self.push_screen(Elegir("Cargar modelo", "", "rol (chat, constructor, revisor...) o id del modelo"), cargar)

    @work(thread=True)
    def pedir_carga(self, nombre: str) -> None:
        try:
            self.cli.cargar(nombre)
            self.call_from_thread(self.notify, f"Cargando {nombre}...")
        except Exception as e:
            self.call_from_thread(self.notify, str(e), severity="error")

    @work(thread=True)
    def action_descargar(self) -> None:
        self.cli.descargar()
        self.call_from_thread(self.notify, "Modelo descargado")

    def action_herramientas(self) -> None:
        actual = ",".join((self.chat or {}).get("herramientas") or [])

        def listo(v: str | None) -> None:
            if v is not None:
                self.cambiar_chat({"herramientas": [g.strip() for g in v.split(",") if g.strip() in GRUPOS]})
        self.push_screen(Elegir("Herramientas del chat", actual, "separadas por coma: " + ", ".join(GRUPOS)), listo)

    def action_carpeta(self) -> None:
        def listo(v: str | None) -> None:
            if v is not None:
                self.cambiar_chat({"carpeta": v})
        self.push_screen(Elegir("Carpeta del proyecto", (self.chat or {}).get("carpeta", ""),
                                "para las herramientas de archivos y terminal (vacio = la de programador.json)"), listo)

    @work(thread=True)
    def action_detener(self) -> None:
        if self.chat:
            self.cli.post(f"/api/chats/{self.chat['id']}/detener")


def correr(cli: Cliente, modelo: str = "auto") -> int:
    if not cli.vivo():
        print(f"El orquestador no responde en {cli.url}. Arrancalo con: klem iniciar")
        return 2
    KlemTUI(cli, modelo).run()
    return 0
