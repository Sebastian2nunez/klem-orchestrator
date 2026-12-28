"""Parte de orquestador.py: bucle del agente con herramientas (delegaciones y autopiloto) y el Autopiloto, que
ejecuta un plan tarea por tarea.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

# ---------------------------------------------------------------- bucle del agente
MODELO_REINTENTOS = 2


BUCLE: asyncio.AbstractEventLoop | None = None       # el del servidor (lo pone al_iniciar): para preguntar desde otro hilo
APROBADOS: dict = {}                                 # (comando, carpeta) -> hasta cuando vale el si
HORAS_APROBADO = 12


def hc_exige_permiso() -> bool:
    """True en Windows: no hay encierro, asi que todo comando pregunta (herramientas_codigo.exige_permiso)."""
    import herramientas_codigo as hc             # sin _hc(): recargar aqui le cambiaria el modulo a quien ya lo esta usando
    if hc.config_encierro is None:
        hc.config_encierro = config_encierro
    return hc.exige_permiso()


def aprobacion_de_comando(comando: str, carpeta: str) -> bool:
    """Pregunta en la app (y en el celular) si se puede correr un comando que no va a ir encerrado, y espera la respuesta
    hasta 5 minutos. Se llama desde el hilo que iba a correrlo. El si vale 12 h para ESE comando en ESA carpeta: el
    autopiloto repite la misma comprobacion muchas veces."""
    clave = (comando.strip(), carpeta)
    if APROBADOS.get(clave, 0) > time.time():
        return True
    if BUCLE is None or not BUCLE.is_running():
        return False

    async def preguntar() -> bool:
        ap = avisos.nueva_aprobacion("Ejecutar comando", f"Carpeta: {carpeta}\n\n{comando}\n\nCorre sin encierro (Windows no "
                                     f"lo tiene). El si vale {HORAS_APROBADO} horas para este mismo comando aqui.")
        fin = time.time() + 300
        while time.time() < fin and ap["estado"] == "pendiente":
            await asyncio.sleep(0.7)
        if ap["estado"] == "pendiente":
            ap["estado"] = "no"
        return ap["estado"] == "si"
    try:
        si = asyncio.run_coroutine_threadsafe(preguntar(), BUCLE).result(330)
    except Exception:
        return False
    if si:
        APROBADOS[clave] = time.time() + HORAS_APROBADO * 3600
    return si


def _hc():
    import importlib
    import herramientas_codigo as hc
    hc = importlib.reload(hc)
    hc.config_encierro = config_encierro         # lo que corre sin aprobacion va encerrado (encierro.py)
    hc.pedir_aprobacion = aprobacion_de_comando  # y donde no se puede encerrar (Windows), pregunta
    return hc


async def bucle_agente(m: dict, mensajes: list, herramientas: list, esp, pasos: int, reg: dict, avisos: list,
                       plan: dict | None = None, carpeta: str = ".", con_turno: bool = False,
                       detener=lambda: False) -> str:
    """Hace que el modelo m trabaje con herramientas hasta responder sin llamarlas. Modifica 'mensajes'.
    con_turno: pide el turno del orquestador en cada llamada (para el autopiloto, que corre fuera de un pedido)."""
    hc = _hc()
    tope = int(leer_config()["ajustes"].get(m["id"], {}).get("ctx", 32768) * 2.6)   # caracteres aprox. que caben
    final = ""
    empujones = 0
    caidas = 0
    async with httpx.AsyncClient(timeout=httpx.Timeout(1200, connect=10)) as cli:
        for paso in range(pasos):
            if detener():
                return "(detenido por el usuario)"
            # mantener la conversacion dentro del contexto: vaciar resultados viejos de herramientas
            total = sum(len(json.dumps(x, ensure_ascii=False)) for x in mensajes)
            for x in mensajes[2:-6]:
                if total <= tope:
                    break
                if x["role"] == "tool" and len(x.get("content") or "") > 300:
                    total -= len(x["content"]) - 60
                    x["content"] = "[resultado antiguo omitido; vuelve a leer si lo necesitas]"
            if con_turno:
                await gestor.turno.tomar(m["id"])
            r = None
            try:
                try:
                    if con_turno:
                        await gestor.asegurar(m)
                    cuerpo = {"model": gestor.id_servidor(), "stream": False, "max_tokens": 8000,
                              "messages": mensajes, "tools": herramientas}
                    avisar_si_bucle(cuerpo, puede_consultar=False)
                    r = await cli.post(f"http://127.0.0.1:{PUERTO_MODELO}/v1/chat/completions", json=cuerpo, headers=AUTH_MODELO)
                except (httpx.TransportError, RuntimeError) as e:
                    # Sin nadie mirando, una caida del modelo paraba todo el plan. "mensajes" sigue aqui: retoma este mismo
                    # paso. Con otro estado, asegurar() lo cierra aunque siga colgado y no intenta guardar su memoria.
                    if not con_turno or modo_estado.get("modo") == "juego":
                        raise
                    caidas += 1
                    if caidas > MODELO_REINTENTOS:
                        return f"(el modelo devolvio un error: fallo {caidas} veces seguidas: {str(e)[:200]})"
                    gestor.estado = "caido"
                    gestor.evento(f"Autopiloto: {m['nombre']} fallo ({type(e).__name__}); lo recargo y sigo ({caidas}/{MODELO_REINTENTOS})")
            finally:
                if con_turno:
                    gestor.ultimo_uso = time.time()
                    gestor.turno.soltar()
            if r is None:
                await asyncio.sleep(15 * caidas)     # que el driver alcance a devolver la memoria de la tarjeta
                continue
            caidas = 0
            if r.status_code != 200:
                return f"(el modelo devolvio un error: {r.text[:300]})"
            anotar_contexto(m, r.json(), reg)
            eleccion = r.json()["choices"][0]
            msg = eleccion["message"]
            tcs = msg.get("tool_calls") or []
            texto = texto_de(msg.get("content")) or ""
            if not tcs:                       # parte 24: sin nadie mirando, una llamada escrita como texto parecia el final
                texto, tcs = rescatar_llamadas(texto, herramientas)
            if not tcs:
                final = texto.strip()
                cortada = eleccion.get("finish_reason") == "length"
                if empujones < 2 and (cortada or not final or anuncia_sin_hacer(final)):
                    empujones += 1            # igual que el chat propio: que siga en vez de dar la tarea por terminada
                    mensajes.append({"role": "assistant", "content": final})
                    mensajes.append({"role": "user", "content": EMPUJON})
                    continue
                mensajes.append({"role": "assistant", "content": final})
                return final
            mensajes.append({"role": "assistant", "content": texto, "tool_calls": tcs})
            for tc in tcs:
                fn = tc.get("function") or {}
                try:
                    a = json.loads(fn.get("arguments") or "{}")
                except Exception:
                    a = {}
                nombre = fn.get("name", "")
                detalle = a.get("ruta") or a.get("patron") or a.get("nombre") or a.get("url") or a.get("rutas") \
                    or a.get("comando") or ""
                avisos.append(f"{m['nombre']}: {nombre} {str(detalle)[:60]}")
                reg["pregunta"] = f"paso {paso + 1}: {nombre} {str(detalle)[:80]}"
                if isinstance(a, dict):
                    res = await asyncio.to_thread(hc.despachar, esp, nombre, a, plan, carpeta)
                else:
                    res = "Error: argumentos invalidos"
                mensajes.append({"role": "tool", "tool_call_id": tc.get("id", ""), "content": res})
    return "(se acabaron los pasos permitidos antes de terminar) " + final


async def delegar(otro: dict, rol: str, quien: dict, tarea: str, contexto: str, reg: dict, avisos: list) -> str:
    """El modelo 'otro' trabaja con las herramientas de archivos (sin terminal) hasta terminar la tarea."""
    hc = _hc()
    esp = await asyncio.to_thread(hc.Espacio)
    pasos = int(leer_config()["consultas"].get("pasosDelegado", 25))
    sistema = (f"Eres el {rol} de un equipo de modelos de IA locales. {quien['nombre']} te delega una tarea de "
               "programacion sobre los archivos del usuario. Tienes herramientas para entender el proyecto, leer, buscar y "
               "editar archivos (no tienes terminal). Forma de trabajar: 1) contexto_proyecto y lee lo necesario; si la "
               "tecnologia tiene skill, leela con ver_skill. 2) Haz cambios chicos con editar_archivo, copiando el texto "
               "exacto. 3) Revisa releyendo lo que cambiaste. 4) Termina con un resumen corto: que hiciste, en que "
               "archivos, y que deberia verificar o compilar el otro modelo. No inventes APIs: si dudas, buscalo. "
               "Responde en espanol.\n\n" + getattr(hc, "REGLAS_HERRAMIENTAS", "")
               + ("\n\n" + prompt_rol(rol) if prompt_rol(rol) else ""))
    mensajes = [{"role": "system", "content": sistema},
                {"role": "user", "content": tarea + (f"\n\nContexto:\n{contexto}" if contexto else "")}]
    final = await bucle_agente(otro, mensajes, hc.ESQUEMAS_DELEGADO, esp, pasos, reg, avisos)
    cambios = "\n".join(f"- {c}" for c in esp.cambiados) or "- (ninguno)"
    return f"{final or '(no escribio resumen)'}\n\nArchivos que cambio:\n{cambios}"


# ---------------------------------------------------------------- autopiloto: ejecuta un plan tarea por tarea
RX_FALLO_VERIFICACION = re.compile(r"SCRIPT ERROR|Parse Error|^ERROR:|Traceback|error CS\d+|BUILD FAILED", re.MULTILINE)


def verificacion_fallo(salida: str) -> bool:
    """Sin "[codigo N" el comando ni corrio (ej. lo rechazo el antivirus): eso tampoco cuenta como comprobado."""
    cod = re.match(r"\[codigo (-?\d+)", salida or "")
    return not cod or cod.group(1) != "0" or bool(RX_FALLO_VERIFICACION.search(salida))


class Autopiloto:
    def __init__(self) -> None:
        self.tarea: asyncio.Task | None = None
        self.parar = False
        self.estado: dict = {"activo": False}

    def info(self) -> dict:
        return dict(self.estado)

    def iniciar(self, ruta: str, rol: str, max_tareas: int) -> str:
        if self.tarea and not self.tarea.done():
            return "Ya hay un autopiloto trabajando. Detenlo primero."
        try:          # revisar antes de decir "iniciado" (si no, el modelo cree que arranco)
            hc = _hc()
            esp = hc.Espacio()
            base = hc._base_proyecto(esp, ruta)
            if any(base == r for r in esp.raices):   # haria git init y "git add -A" de todos los proyectos juntos
                return "Indica la carpeta de UN proyecto, no toda la zona de trabajo."
            plan = hc.leer_plan(esp, str(base))
        except Exception as e:
            return f"No pude leer el plan: {e}"
        if not plan:
            return "No hay plan en ese proyecto (crealo con crear_plan)."
        if not plan.get("aprobado"):
            return "El plan no esta aprobado por el usuario."
        self.parar = False
        self.estado = {"activo": True, "proyecto": ruta, "rol": rol, "hechas": 0, "total": 0, "actual": "",
                       "mensaje": "iniciando", "desde": ahora()}
        self.tarea = asyncio.ensure_future(self._correr(ruta, rol, max_tareas))
        return "ok"

    def detener(self) -> str:
        if not (self.tarea and not self.tarea.done()):
            return "No hay autopiloto trabajando."
        self.parar = True
        self.estado["mensaje"] = "deteniendo al terminar el paso actual"
        return "Se detendra al terminar el paso actual."

    @staticmethod
    def _git(base: Path, *args: str) -> tuple[int, str]:
        try:
            r = subprocess.run(["git", "-c", "user.name=IA local", "-c", "user.email=ia@local", *args], cwd=str(base),
                               capture_output=True, text=True, timeout=60)
            return r.returncode, (r.stdout + r.stderr).strip()
        except Exception as e:
            return 1, str(e)

    async def _correr(self, ruta: str, rol: str, max_tareas: int) -> None:
        hc = _hc()
        est = self.estado
        try:
            esp = await asyncio.to_thread(hc.Espacio)
            base = await asyncio.to_thread(hc._base_proyecto, esp, ruta)
            plan = hc.leer_plan(esp, str(base))
            if not plan:
                est.update(activo=False, mensaje="No hay plan en ese proyecto (crealo con crear_plan).")
                return
            if not plan.get("aprobado"):
                est.update(activo=False, mensaje="El plan no esta aprobado por el usuario.")
                return
            m = gestor.resolver(rol)
            if m is None or m.get("motor") == "strata":
                est.update(activo=False, mensaje=f"El rol '{rol}' no tiene un modelo que pueda usar herramientas.")
                return
            est["proyecto"] = str(base)
            # git: punto de partida para poder deshacer cualquier tarea
            usa_git = shutil.which("git") is not None
            if usa_git and not (base / ".git").exists():
                await asyncio.to_thread(self._git, base, "init")
                gi = base / ".gitignore"
                previo = gi.read_text(encoding="utf-8") if gi.exists() else ""
                if ".ia-respaldos" not in previo:
                    gi.write_text(previo + ("\n" if previo and not previo.endswith("\n") else "") + ".ia-respaldos/\n",
                                  encoding="utf-8")
                await asyncio.to_thread(self._git, base, "add", "-A")
                await asyncio.to_thread(self._git, base, "commit", "-m", "Estado inicial antes del autopiloto")
            pasos = int(leer_config()["consultas"].get("pasosTarea", 35))
            fallas_seguidas, hechas_ahora = 0, 0
            gestor.evento(f"Autopiloto: empieza el plan de {base.name} con {m['nombre']}")
            while not self.parar:
                plan = hc.leer_plan(esp, str(base))
                tareas = plan["tareas"]
                est["total"] = len(tareas)
                est["hechas"] = sum(1 for t in tareas if t["estado"] == "hecha")
                tarea = next((t for t in tareas if t["estado"] in ("pendiente", "en curso")), None)
                if tarea is None:
                    est["mensaje"] = "plan terminado" if all(t["estado"] == "hecha" for t in tareas) else \
                        "termino: quedan tareas fallidas (revisalas en PLAN.md)"
                    break
                if max_tareas and hechas_ahora >= max_tareas:
                    est["mensaje"] = f"pausa: ya hizo las {max_tareas} tareas pedidas"
                    break
                tarea["estado"] = "en curso"
                hc.guardar_plan(esp, str(base), plan)
                est["actual"] = f"{tarea['id']}. {tarea['titulo']}"
                est["mensaje"] = "trabajando"
                mt = m
                if tarea.get("rol") and tarea["rol"] != rol:
                    otro = gestor.resolver(tarea["rol"])
                    if otro is not None and otro.get("motor") != "strata":
                        mt = otro
                gestor.evento(f"Autopiloto: tarea {tarea['id']}/{len(tareas)} ({mt['nombre']}): {tarea['titulo'][:90]}")
                ok, nota = await self._hacer_tarea(mt, esp, base, plan, tarea, pasos)
                plan = hc.leer_plan(esp, str(base))
                t = next(x for x in plan["tareas"] if x["id"] == tarea["id"])
                t["intentos"] = int(t.get("intentos", 0)) + 1
                t["nota"] = nota[:600]
                if self.parar and not ok:
                    t["estado"] = "pendiente"
                    hc.guardar_plan(esp, str(base), plan)
                    break
                t["estado"] = "hecha" if ok else "fallida"
                hc.guardar_plan(esp, str(base), plan)
                if ok:
                    fallas_seguidas = 0
                    hechas_ahora += 1
                    if usa_git:
                        await asyncio.to_thread(self._git, base, "add", "-A")
                        await asyncio.to_thread(self._git, base, "commit", "-m", f"Tarea {t['id']}: {t['titulo'][:60]}")
                    gestor.evento(f"Autopiloto: tarea {t['id']} lista")
                else:
                    fallas_seguidas += 1
                    gestor.evento(f"Autopiloto: tarea {t['id']} fallo: {nota[:120]}")
                    if fallas_seguidas >= 3:
                        est["mensaje"] = "pausa: 3 tareas seguidas fallaron; revisa PLAN.md y NOTAS-IA.md"
                        break
            if self.parar:
                est["mensaje"] = "detenido por el usuario"
        except Exception as e:
            est["mensaje"] = f"error: {e!r}"
            gestor.evento(f"Autopiloto: error {e!r} (si es una caida del modelo, mira orquestador/registros/modelo.log)")
        finally:
            est["activo"] = False
            est["actual"] = ""
            try:
                plan = hc.leer_plan(esp, str(base))
                est["hechas"] = sum(1 for t in plan["tareas"] if t["estado"] == "hecha")
            except Exception:
                pass
            gestor.evento(f"Autopiloto: {est.get('mensaje', '')} ({est.get('hechas', 0)}/{est.get('total', 0)})")

    async def _hacer_tarea(self, m: dict, esp, base: Path, plan: dict, tarea: dict, pasos: int) -> tuple[bool, str]:
        hc = _hc()
        notas = ""
        f = base / "NOTAS-IA.md"
        if f.exists():
            notas = f.read_text(encoding="utf-8", errors="replace")[-6000:]
        anteriores = [t for t in plan["tareas"] if t["estado"] == "hecha" and t.get("nota")][-3:]
        sistema = (
            "Eres un programador experto trabajando SOLO, sin el usuario, en una tarea de un plan mas grande. "
            f"{plataforma.SISTEMA}, {plataforma.TERMINAL}. Tienes herramientas para leer, buscar y editar archivos del proyecto, leer skills y "
            "documentacion, ejecutar comandos de verificacion y anotar en NOTAS-IA.md.\n"
            "Reglas:\n"
            "1. Haz SOLO esta tarea; no adelantes otras del plan. Si descubres algo necesario para despues, anotalo.\n"
            "2. Lee antes de cambiar: los archivos que vas a tocar y los que los usan. Si la tecnologia tiene skill, leela "
            "con ver_skill. Respeta la estructura, nombres y estilo que ya existen (mira NOTAS-IA.md).\n"
            "3. Cambios con editar_archivo (texto exacto); archivos nuevos con escribir_archivo.\n"
            "4. Comprueba tu trabajo con ejecutar_verificacion y corrige hasta que no haya errores.\n"
            "5. Antes de terminar, agrega a NOTAS-IA.md (agregar_nota) lo que la proxima tarea necesita saber: "
            "archivos nuevos, decisiones, como se usa lo que hiciste. Corto.\n"
            "6. Termina con un resumen de 2-4 lineas. Si NO pudiste completar la tarea, empieza el resumen con 'NO TERMINADA:' "
            "y explica que falta.\n"
            "Codigo completo y funcional: nada de 'TODO' ni 'resto igual'. No inventes APIs (en Godot usa doc_godot). "
            "No borres archivos. Responde en espanol.\n\n" + getattr(hc, "REGLAS_HERRAMIENTAS", ""))
        if tarea.get("rol") == "arquitecto":
            sistema += ("\n\nESTA ES UNA TAREA DE DISENO (eres el disenador del juego/proyecto). Tu trabajo es decidir y "
                        "dejar escrito, no programar: escribe o completa DISENO.md (ideas, ritmo, reglas, numeros de balance) "
                        "y, si son niveles, los mapas en texto que pida la skill (ej niveles/nivel1.txt). Piensa como "
                        "jugador: variedad, ritmo (aprender, desafio, respiro, climax), dificultad creciente, que cada zona "
                        "ensene o ponga a prueba algo. Revisa que todo sea alcanzable (distancias de salto, alturas). "
                        "Si el codigo necesita algo nuevo para tu diseno, anotalo en NOTAS-IA.md para el programador.")
        usuario = (f"Proyecto: {base}\nObjetivo general: {plan.get('objetivo', '')}\n\n"
                   f"Plan (resumen):\n{hc.render_plan(plan, corto=True)}\n"
                   + (f"NOTAS-IA.md (memoria del proyecto):\n{notas}\n\n" if notas else "")
                   + ("Ultimas tareas hechas:\n" + "\n".join(f"- {t['id']}. {t['titulo']}: {t['nota'][:300]}" for t in anteriores) + "\n\n"
                      if anteriores else "")
                   + f"TU TAREA AHORA ({tarea['id']}): {tarea['titulo']}\n"
                   + (f"Detalle: {tarea['detalle']}\n" if tarea.get("detalle") else "")
                   + (f"Como se verifica: {tarea['verificar']}\n" if tarea.get("verificar") else "")
                   + (f"Intento anterior fallo: {tarea.get('nota', '')[:800]}\n" if tarea.get("intentos") else ""))
        mensajes = [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}]
        herramientas = hc.ESQUEMAS_DELEGADO + [hc.ESQUEMA_VERIFICAR]
        avisos: list[str] = []
        reg = {"hora": ahora(), "pide": f"autopiloto: tarea {tarea['id']}", "modelo": m["nombre"], "ruta": "autopiloto",
               "estado": "atendiendo", "segundos": 0, "pregunta": tarea["titulo"][:200]}
        gestor.actividad.appendleft(reg)
        t0 = time.time()
        final = ""
        try:
            for intento in range(3):
                final = await bucle_agente(m, mensajes, herramientas, esp, pasos, reg, avisos, plan, str(base),
                                           con_turno=True, detener=lambda: self.parar)
                if self.parar:
                    return False, "detenido"
                if final.startswith("NO TERMINADA") or final.startswith("(el modelo devolvio un error"):
                    return False, final
                # sin una comprobacion que lo desmienta, quedarse sin pasos o sin resumen no es "hecha"
                inconclusa = final.startswith("(se acabaron los pasos") or not final.strip()
                cmd = tarea.get("verificar")
                if not cmd or not hc.comando_verificacion_ok(esp, plan, cmd):
                    if inconclusa:
                        return False, final or "El modelo termino sin decir nada."
                    return True, final + (" (sin verificar: el comando no esta permitido)" if cmd else "")
                try:
                    salida = await asyncio.to_thread(esp.ejecutar, cmd, str(base))
                except Exception as e:
                    salida = f"[codigo -1] no se pudo ejecutar la verificacion: {e}"
                if not verificacion_fallo(salida):
                    return True, final
                gestor.evento(f"Autopiloto: la verificacion de la tarea {tarea['id']} fallo (intento {intento + 1}/3)")
                mensajes.append({"role": "user", "content": f"La verificacion `{cmd}` fallo:\n{salida[-5000:]}\n\n"
                                                            "Corrige los errores y vuelve a verificar. Termina con el resumen."})
            return False, f"La verificacion sigue fallando tras 3 intentos. Ultimo resumen: {final[:300]}"
        finally:
            reg["segundos"] = round(time.time() - t0, 1)
            reg["estado"] = "listo"


autopiloto = Autopiloto()
