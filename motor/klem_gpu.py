"""Une a Klem un programa con cola propia para la tarjeta (un gpu.py), para que haya UNA sola fila.

Ese programa sigue igual: mismos comandos, mismos registros, y corre sus trabajos el mismo. Lo que cambia es quien decide cuando:
su worker le pide la tarjeta a Klem antes de cada trabajo y se la devuelve al terminar (orquestador/partes/41_trabajos_tarjeta.py).
Con Klem cerrado, o si algo falla, hace lo de siempre.

  klem trabajos adaptar RUTA\\gpu.py     agrega un bloque de pocas lineas al final (deja una copia del original al lado)
  klem trabajos deshacer RUTA\\gpu.py    saca el bloque

Lo carga el gpu.py con el Python que use (el de ComfyUI, por ejemplo): solo biblioteca estandar, y nada de Klem en su ruta."""
import ast
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

NECESARIAS = ("cmd_worker", "descargar_strata", "abrir_comfy", "vaciar_comfy", "guardar", "vivo", "cola_cargar", "estado_actual",
              "ram_libre_gb", "lanzar_trabajo")
USA_EL_WORKER = ("descargar_strata", "vaciar_comfy", "lanzar_trabajo", "guardar", "vivo", "cola_cargar", "ram_libre_gb")


def tipo_de(cmd: list) -> str:
    """Que clase de trabajo es, para aprender cuanto ocupa: el script y su accion ("npc.py malla"), sin archivos ni opciones."""
    for i, x in enumerate(cmd):
        if re.search(r"\.(py|sh|ps1|bat)$", str(x), re.I):
            sigue = str(cmd[i + 1]) if i + 1 < len(cmd) else ""
            return re.split(r"[\\/]", str(x))[-1] + (f" {sigue}" if re.fullmatch(r"[a-z][a-z_]{1,19}", sigue) else "")
    return re.split(r"[\\/]", str(cmd[0]))[-1] if cmd else "?"


class Klem:
    """El lado del worker: un prestamo a la vez."""

    def __init__(self, url: str) -> None:
        self.url, self.visto, self.esta = url.rstrip("/"), 0.0, False
        self.id, self.lleva, self.corre, self.recien, self.latido = "", False, False, False, 0.0

    def _http(self, ruta: str, datos: dict | None = None, espera: float = 5):
        r = urllib.request.Request(self.url + ruta, data=None if datos is None else json.dumps(datos).encode(),
                                   headers={"Content-Type": "application/json"})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r, timeout=espera) as x:
            return json.loads(x.read().decode("utf-8", "replace"))

    def abierto(self) -> bool:
        if time.time() - self.visto > 3:
            try:
                self.esta = self._http("/health", espera=3).get("app") == "klem"
            except Exception:
                self.esta = False
            self.visto = time.time()
        return self.esta

    def prestamo(self) -> dict:
        try:
            return self._http("/api/tarjeta").get("prestamo") or {}
        except Exception:
            return {}

    def pedir(self, datos: dict) -> dict | None:
        """None: no hay Klem, o no entiende el pedido."""
        for intento in range(3):                       # ocupado cargando un modelo puede tardar en contestar
            try:
                return self._http("/api/tarjeta/pedir", datos, 15)
            except Exception:
                self.visto = 0
                if not self.abierto():
                    return None
                time.sleep(1)
        return None

    def devolver(self, codigo, quedan: int) -> bool:
        id_, self.id, self.lleva = self.id, "", False
        try:
            return bool(self._http("/api/tarjeta/devolver", {"id": id_, "codigo": codigo, "quedan": quedan}, 15).get("ok"))
        except Exception:
            return False


def _url() -> str:
    if os.environ.get("KLEM_URL"):
        return os.environ["KLEM_URL"]
    puerto = os.environ.get("ORQ_PUERTO", "")
    if not puerto and os.environ.get("APPDATA"):
        try:
            texto = (Path(os.environ["APPDATA"]) / "Klem" / "entorno").read_text("utf-8-sig")
            puerto = (re.findall(r"^\s*ORQ_PUERTO\s*=\s*(\d+)", texto, re.M) or [""])[-1]
        except OSError:
            pass
    return f"http://127.0.0.1:{puerto or 8080}"


def integrar(g: dict, orden: str = "") -> None:
    """Envuelve las funciones de ese programa (g: sus nombres globales). Las llama por su nombre, asi que basta con cambiarlas ahi."""
    faltan = [n for n in NECESARIAS if not callable(g.get(n))]
    if faltan:
        print(f"[klem] sin unir a la fila de Klem: cambio {', '.join(faltan)}", flush=True)
        return
    k, de = Klem(_url()), {n: g[n] for n in NECESARIAS}
    orden = orden or (sys.argv[1] if len(sys.argv) > 1 else "")

    def di(texto: str) -> None:
        print(f"[klem] {texto}", flush=True)

    def datos(id_: str, cmd: list, comfy=False, **mas) -> dict:
        texto = " ".join(map(str, cmd))
        comfy = bool(comfy or any(x in texto for x in g.get("USA_COMFY", ())))
        clase = "imagen" if comfy else "3D" if "blender" in texto.lower() else "otro"
        return {"id": id_, "nombre": id_, "tipo": tipo_de(cmd), "clase": clase, "comfy": comfy, **mas}

    def primero() -> dict | None:
        cola = de["cola_cargar"]()
        return cola[0] if cola else None

    def asegurar() -> bool:
        """Consigue la tarjeta para el primer trabajo de la cola. False: Klem no esta (se hace lo de siempre)."""
        e = primero()
        if not e:
            return False
        if k.id == e["id"]:
            return k.lleva
        if k.id:
            k.devolver(None, 1)
        if not k.abierto():
            return False
        pide = datos(e["id"], e["cmd"], e.get("comfy"), pidCola=os.getpid())
        k.id, k.corre, t0, aviso = e["id"], False, time.time(), False
        while True:
            r = k.pedir(pide)
            if r is None:
                k.id, k.lleva = "", False
                return False
            if r.get("tuya"):
                k.lleva = True
                if aviso or r.get("alLado"):
                    di(f"{e['id']}: la tarjeta es suya tras {time.time() - t0:.0f} s" + (" (cabe al lado del LLM)" if r.get("alLado") else ""))
                return True
            if not aviso and time.time() - t0 > 3:
                aviso = True
                di(f"{e['id']} espera la tarjeta" + (f" (ahora: {r['espera']})" if r.get("espera") else ""))
            if not any(x.get("id") == e["id"] for x in de["cola_cargar"]()):
                k.devolver(None, 0)                    # lo cancelaron mientras esperaba: lanzar_trabajo lo detiene
                return False
            time.sleep(1)

    def descargar_strata(*a, **kw):
        return None if asegurar() else de["descargar_strata"](*a, **kw)    # Klem ya saco el modelo, o cabe al lado

    def abrir_comfy(*a, **kw):
        asegurar()
        return de["abrir_comfy"](*a, **kw)

    def vaciar_comfy(*a, **kw):
        if k.recien:                                   # recien termino uno: lo vacia Klem, y solo si no sigue otro que lo use
            k.recien = False
            return None
        asegurar()
        return de["vaciar_comfy"](*a, **kw)

    def cola_cargar(*a, **kw):
        cola = de["cola_cargar"](*a, **kw)
        if k.id and k.lleva and not k.corre and not any(x.get("id") == k.id for x in cola):
            k.devolver(None, len(cola))                # descartado o cancelado antes de partir: la tarjeta no se queda tomada
        return cola

    def ram_libre_gb(*a, **kw):
        """Con el LLM en la RAM casi nunca sobra: antes de decir que falta, se pide la tarjeta (y Klem lo saca)."""
        libre, e = de["ram_libre_gb"](*a, **kw), primero()
        if not e or libre >= g.get("RAM_AVISO_GB", 4) or not asegurar():
            return libre
        libre = de["ram_libre_gb"](*a, **kw)
        minimo = e.get("ram_min") if e.get("ram_min") is not None else g.get("RAM_MIN_GB", 1.5)
        if libre < minimo and not e.get("force"):
            k.devolver(None, 0)                        # va a reintentar en un minuto: mientras, que el chat pueda usarla
        return libre

    def lanzar_trabajo(entry, *a, **kw):
        if not any(x.get("id") == entry["id"] for x in de["cola_cargar"]()):
            raise RuntimeError("lo cancelaron mientras esperaba la tarjeta")
        return de["lanzar_trabajo"](entry, *a, **kw)

    def guardar(e, *a, **kw):
        r = de["guardar"](e, *a, **kw)
        if e.get("corriendo"):
            k.corre, k.latido = True, time.time()
            if k.id == e.get("id"):
                k.pedir(datos(k.id, (e.get("cmd") or [])[1:], pid=e.get("pid"), pidCola=os.getpid()))
        elif k.id and k.id == e.get("id"):
            llevaba = k.lleva
            k.recien = k.devolver(e.get("codigo"), len(de["cola_cargar"]())) and llevaba
        return r

    def vivo(pid, *a, **kw):
        si = de["vivo"](pid, *a, **kw)
        if si and time.time() - k.latido > 15:         # cada tanto le recuerda a Klem que sigue: sirve si Klem se abrio o reinicio despues
            k.latido = time.time()
            e = de["estado_actual"]() or {}
            if e.get("corriendo") and e.get("pid") == pid and k.abierto():
                r = k.pedir(datos(e["id"], (e.get("cmd") or [])[1:], pid=pid))
                k.id, k.lleva, k.corre = e["id"], bool(r and r.get("tuya")), True
        return si

    if orden == "worker":
        for f in (descargar_strata, abrir_comfy, vaciar_comfy, ram_libre_gb, lanzar_trabajo, guardar, vivo, cola_cargar):
            g[f.__name__] = f
        return

    def vaciar_si_nadie(*a, **kw):
        """Desde "esperar" o "liberar": con un trabajo de la fila corriendo, sus modelos no se tocan."""
        return di("la tarjeta la lleva Klem") if k.abierto() and k.prestamo().get("corre") else de["vaciar_comfy"](*a, **kw)

    g["vaciar_comfy"] = vaciar_si_nadie
    if orden in ("run", "esperar") and callable(g.get("preparar_llm")):
        propio = g["preparar_llm"]

        def preparar_llm(*a, **kw):
            """Klem vuelve a cargar el modelo cuando nadie mas pide la tarjeta y hay RAM. Hacerlo aqui lo cargaria entre un trabajo y otro."""
            if not k.abierto():
                return propio(*a, **kw)
            try:
                os.remove(g["marca_llm"]())
            except (OSError, KeyError, TypeError):
                pass
            print("RAM_LLM_OK: el LLM lo vuelve a cargar Klem", flush=True)

        g["preparar_llm"] = preparar_llm
    if orden == "estado" and callable(g.get("cmd_estado")):
        estado = g["cmd_estado"]

        def cmd_estado(*a, **kw):
            r = estado(*a, **kw)
            p = k.prestamo() if k.abierto() else {}
            print("tarjeta: la reparte Klem" + (f"; {p['nombre']} {'corre' if p.get('corre') else 'espera su turno'}" if p else "")
                  if k.esta else "tarjeta: Klem esta cerrado, va con la cola propia")
            return r

        g["cmd_estado"] = cmd_estado


# ---------------------------------------------------------------- poner y sacar el bloque
INICIO, FIN = "# >>> klem: una sola fila para la tarjeta (lo agrega y lo saca: klem trabajos)", "# <<< klem"
BLOQUE = """%s
if __name__ == "__main__":
    try:
        import importlib.util as _u
        _k = _u.spec_from_file_location("klem_gpu", %s)
        _m = _u.module_from_spec(_k); _k.loader.exec_module(_m); _m.integrar(globals())
    except Exception as _e:
        print("[klem] sigo con la cola propia:", _e)
%s


"""


def _sin_bloque(t: str) -> str:
    return re.sub(re.escape(INICIO) + r".*?" + re.escape(FIN) + r"[^\n]*\n(?:[ \t]*\r?\n){0,2}", "", t, flags=re.S)


def revisar(texto: str) -> str:
    """"" si ese programa se puede unir; si no, por que."""
    try:
        arbol = ast.parse(texto)
    except SyntaxError as e:
        return f"no se entiende como Python (linea {e.lineno})"
    funciones = {n.name: n for n in arbol.body if isinstance(n, ast.FunctionDef)}
    faltan = [n for n in NECESARIAS if n not in funciones]
    if faltan:
        return f"no tiene {', '.join(faltan)}"
    usa = {n.id for n in ast.walk(funciones["cmd_worker"]) if isinstance(n, ast.Name)}
    faltan = [n for n in USA_EL_WORKER if n not in usa]
    if faltan:
        return f"su worker ya no usa {', '.join(faltan)}"
    if not re.search(r"^if __name__ == ['\"]__main__['\"]:", texto, re.M):
        return "no tiene la parte final  if __name__ == \"__main__\":"
    return ""


def adaptar(ruta: Path, poner: bool = True) -> tuple[bool, str]:
    """Pone o saca el bloque. No toca nada si el programa no es como se espera. Conserva sus saltos de linea."""
    crudo = ruta.read_bytes()
    try:
        texto = crudo.decode("utf-8")
    except UnicodeDecodeError:
        return False, "no esta en UTF-8: no lo toque"
    limpio = _sin_bloque(texto)
    nuevo = limpio
    if poner:
        problema = revisar(limpio.lstrip("\ufeff"))
        if problema:
            return False, f"{problema}: no lo toque"
        salto = "\r\n" if "\r\n" in limpio else "\n"
        bloque = (BLOQUE % (INICIO, ascii(str(Path(__file__).resolve())), FIN)).replace("\n", salto)
        i = [m.start() for m in re.finditer(r"^if __name__ == ['\"]__main__['\"]:", limpio, re.M)][-1]
        nuevo = limpio[:i] + bloque + limpio[i:]
        compile(nuevo.lstrip("\ufeff"), str(ruta), "exec")
    if nuevo == texto:
        return True, "ya estaba asi"
    copia = ruta.with_name(f"{ruta.name}.bak-klem-{time.strftime('%Y%m%d-%H%M%S')}-{'antes' if poner else 'unido'}")
    copia.write_bytes(crudo)
    temporal = ruta.with_name(ruta.name + ".klem-tmp")
    temporal.write_bytes(nuevo.encode("utf-8"))
    os.replace(temporal, ruta)
    return True, f"listo. Copia de como estaba: {copia.name}"
