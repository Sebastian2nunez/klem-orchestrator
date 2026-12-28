"""
title: Programador (archivos, terminal, web y skills)
author: Klem Orchestrator
version: 2.9
description: Deja que el modelo programe desde el chat: entiende el proyecto, lee, busca y edita archivos, ejecuta comandos (los que cambian algo piden confirmacion), lee documentacion y consulta skills. Nunca borra archivos y respalda antes de cada cambio; guarda versiones con git. La logica vive en orquestador\\herramientas_codigo.py (la misma que usan los modelos delegados).
requirements: httpx
"""

import asyncio
import importlib.util
import json
import urllib.request
import sys
from pathlib import Path

from pydantic import BaseModel, Field


def _ro(p):
    """Convierte rutas viejas con letra de disco ('D:\\IA\\...') de las valvulas en '/mnt/d/IA/...' (KLEM_DISCOS)."""
    import os, re
    if not isinstance(p, str):
        return p
    d = {k.strip().upper(): v.strip() for k, _, v in
         (x.partition("=") for x in os.environ.get("KLEM_DISCOS", "" if os.name == "nt" else "D=/mnt/d").split(";") if "=" in x)}
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", p)
    return str(Path(d[m.group(1).upper()]) / m.group(2).replace("\\", "/")) if m and m.group(1).upper() in d else p


class Tools:
    class Valves(BaseModel):
        carpeta_orquestador: str = Field(str(Path.home() / "Klem Orchestrator" / r"orquestador"),
                                         description="Donde esta herramientas_codigo.py")
        carpetas_permitidas: str = Field("", description="Vacio = las de Klem Orchestrator\\programador.json. Si pones algo, separadas por ;")
        orquestador_url: str = Field("http://127.0.0.1:8080", description="Direccion del Orquestador IA (autopiloto)")
        rol_autopiloto: str = Field("constructor", description="Rol del orquestador que ejecuta las tareas del plan")
        confirmar_comandos: bool = Field(True, description="Pedir confirmacion para comandos que pueden cambiar algo (los de solo revisar corren directo)")
        segundos_confirmacion: int = Field(300, description="Si nadie responde una confirmacion en este tiempo, se toma como 'no' y el modelo sigue por otro camino (0 = esperar siempre)")
        aprobar_desde_celular: bool = Field(True, description="Las confirmaciones tambien llegan al celular (ntfy) y a la app; gana la primera respuesta")

    def __init__(self):
        self.valves = self.Valves()
        self._mod = None
        self._mtime = 0.0

    # ------------------------------------------------------------ base
    def _hc(self):
        """Carga herramientas_codigo.py (y lo recarga si cambio en disco)."""
        ruta = Path(_ro(self.valves.carpeta_orquestador)) / "herramientas_codigo.py"
        mt = ruta.stat().st_mtime
        if self._mod is None or mt != self._mtime:
            spec = importlib.util.spec_from_file_location("herramientas_codigo", ruta)
            mod = importlib.util.module_from_spec(spec)
            sys.modules["herramientas_codigo"] = mod
            spec.loader.exec_module(mod)
            self._mod, self._mtime = mod, mt
        return self._mod

    def _esp(self):
        hc = self._hc()
        carpetas = [c.strip() for c in self.valves.carpetas_permitidas.split(";") if c.strip()] or None
        return hc.Espacio(carpetas)

    async def _hacer(self, fn, *a):
        try:
            return await asyncio.to_thread(fn, *a)
        except Exception as e:
            return f"Error: {e}"

    async def _estado(self, emisor, texto, fin=True):
        if emisor:
            await emisor({"type": "status", "data": {"description": texto, "done": fin}})

    async def _confirmar(self, llamada, titulo, mensaje) -> bool:
        """Pide confirmacion. Si nadie responde a tiempo (el usuario no esta mirando), cuenta como 'no' y deja
        self.sin_respuesta = True para que el modelo no se quede esperando para siempre."""
        self.sin_respuesta = False
        seg = int(getattr(self.valves, "segundos_confirmacion", 300) or 0)
        tareas = []
        if llamada:
            tareas.append(asyncio.ensure_future(llamada({"type": "confirmation", "data": {"title": titulo, "message": mensaje}})))
        aid = ""
        if getattr(self.valves, "aprobar_desde_celular", True):
            try:
                aid = (await asyncio.to_thread(self._orq, "/api/aprobaciones", {"titulo": titulo, "mensaje": mensaje}))["id"]
            except Exception:
                aid = ""
        if aid:
            async def remota():
                while True:
                    await asyncio.sleep(2)
                    try:
                        est = (await asyncio.to_thread(self._orq, f"/api/aprobaciones/{aid}"))["estado"]
                    except Exception:
                        continue
                    if est != "pendiente":
                        return est == "si"
            tareas.append(asyncio.ensure_future(remota()))
        if not tareas:
            return False
        hechas, pendientes = await asyncio.wait(tareas, timeout=seg if seg > 0 else None,
                                                return_when=asyncio.FIRST_COMPLETED)
        for t in pendientes:
            t.cancel()
        if not hechas:
            self.sin_respuesta = True
            resultado = False
        else:
            try:
                resultado = bool(next(iter(hechas)).result())
            except Exception:
                resultado = False
        if aid:                          # cerrar la aprobacion en el orquestador (si se contesto en el chat)
            try:
                await asyncio.to_thread(self._orq, f"/api/aprobaciones/{aid}/{'si' if resultado else 'no'}", {})
            except Exception:
                pass
        return resultado

    def _no_aprobado(self, que: str) -> str:
        if getattr(self, "sin_respuesta", False):
            return (f"Nadie respondio la confirmacion ({que}): el usuario no esta mirando. NO vuelvas a pedirlo. Sigue "
                    "solo: usa comandos que no piden permiso (godot --headless --quit, git status, py_compile, "
                    "Get-Content | Select-String...) o trabaja dentro de la carpeta del proyecto, donde no se pide "
                    "confirmacion. Si es imprescindible, anotalo con agregar_nota y sigue con otra tarea.")
        return f"El usuario no aprobo ({que}). Preguntale o propone otra forma."

    # ------------------------------------------------------------ entender
    async def contexto_proyecto(self, ruta: str = ".", __event_emitter__=None) -> str:
        """
        USALO PRIMERO en cualquier tarea de programacion. Devuelve de una vez: tipo de proyecto, arbol de archivos,
        NOTAS-IA.md o README, git status y las skills disponibles.
        :param ruta: carpeta del proyecto (relativa a la zona de trabajo o absoluta)
        """
        await self._estado(__event_emitter__, "Revisando el proyecto...", False)
        r = await self._hacer(lambda: self._esp().contexto_proyecto(ruta))
        await self._estado(__event_emitter__, "Proyecto revisado")
        return r

    async def listar_archivos(self, ruta: str = ".", profundidad: int = 2) -> str:
        """
        Lista carpetas y archivos (ignora .git, node_modules, .godot...).
        :param ruta: carpeta a listar
        :param profundidad: niveles (1 a 5)
        """
        return await self._hacer(lambda: self._esp().listar(ruta, profundidad))

    async def leer_archivo(self, ruta: str, desde_linea: int = 1, cantidad_lineas: int = 400) -> str:
        """
        Lee un archivo con numeros de linea. Para archivos largos, lee por partes.
        :param ruta: archivo
        :param desde_linea: primera linea (desde 1)
        :param cantidad_lineas: cuantas lineas (max 2000)
        """
        return await self._hacer(lambda: self._esp().leer(ruta, desde_linea, cantidad_lineas))

    async def leer_varios(self, rutas: str) -> str:
        """
        Lee hasta 8 archivos en una sola llamada (mas rapido que leerlos de a uno).
        :param rutas: rutas separadas por ;
        """
        return await self._hacer(lambda: self._esp().leer_varios(rutas))

    async def buscar_texto(self, patron: str, ruta: str = ".", archivos: str = "*") -> str:
        """
        Busca un texto o expresion regular en los archivos (como grep). Devuelve archivo:linea: contenido.
        :param patron: texto o regex
        :param ruta: carpeta o archivo
        :param archivos: filtro de nombres, ej "*.gd;*.tscn"
        """
        return await self._hacer(lambda: self._esp().buscar(patron, ruta, archivos))

    async def ver_skill(self, nombre: str = "") -> str:
        """
        Lee una skill: guia con reglas, trucos y errores comunes de una tecnologia (godot, python, web,
        depuracion, minecraft-fabric, unity-mods...). Leela ANTES de trabajar con esa tecnologia. Sin nombre lista todas.
        :param nombre: nombre de la skill (vacio = listar)
        """
        return await self._hacer(lambda: self._esp().ver_skill(nombre))

    async def doc_godot(self, consulta: str) -> str:
        """
        Documentacion oficial OFFLINE de Godot (la version instalada, sin internet). Usala antes de usar una API de Godot
        de la que no estes 100% seguro (nombres cambiaron mucho de Godot 3 a 4).
        :param consulta: 'Clase' (ej CharacterBody3D, XRController3D) para ver propiedades/metodos/senales; 'Clase.miembro' (ej Tween.tween_property) para el detalle; o una palabra para buscar
        """
        return await self._hacer(lambda: self._esp().doc_godot(consulta))

    async def dar_acceso_completo(self, ruta_proyecto: str, __event_call__=None) -> str:
        """
        Pide UNA vez permiso al usuario para trabajar libre en una carpeta de proyecto: crear, editar y reemplazar
        archivos, ejecutar comandos y aprobar planes sin preguntar cada vez. Usala cuando el usuario diga que quiere
        dejarte trabajar solo, que no le preguntes tanto, o que le des acceso completo a un proyecto.
        :param ruta_proyecto: carpeta del proyecto (solo esa carpeta y sus subcarpetas)
        """
        esp = self._esp()
        try:
            p = esp.ruta(ruta_proyecto)
        except ValueError as e:
            return f"Error: {e}"
        if esp.carpeta_libre(p):
            return f"{p} ya tiene acceso completo."
        if not await self._confirmar(__event_call__, "Acceso completo",
                                     f"Dar acceso completo a:\n{p}\n\nDentro de esa carpeta podre crear, editar y reemplazar "
                                     "archivos y ejecutar comandos SIN preguntarte. No podre borrar archivos ni salir de "
                                     "ella. Se quita con 'quita el acceso completo'. ¿Permitir?"):
            return "El usuario no dio el acceso completo."
        return await self._hacer(lambda: esp.dar_acceso_completo(ruta_proyecto))

    async def quitar_acceso_completo(self, ruta_proyecto: str) -> str:
        """
        Quita el acceso completo de una carpeta de proyecto (vuelve a pedir confirmacion para cambios y comandos).
        :param ruta_proyecto: carpeta del proyecto
        """
        return await self._hacer(lambda: self._esp().quitar_acceso_completo(ruta_proyecto))

    # ------------------------------------------------------------ cambiar
    async def editar_archivo(self, ruta: str, buscar: str, reemplazar: str, todas: bool = False,
                             __event_emitter__=None) -> str:
        """
        Forma preferida de cambiar codigo: reemplaza el texto exacto 'buscar' por 'reemplazar'. Copia 'buscar' de lo que
        leiste (sin los numeros de linea), con 2-3 lineas de contexto para que sea unico.
        :param ruta: archivo
        :param buscar: texto que ya existe en el archivo
        :param reemplazar: texto nuevo
        :param todas: true para cambiar todas las apariciones
        """
        r = await self._hacer(lambda: self._esp().editar(ruta, buscar, reemplazar, todas))
        if r.startswith("Listo"):
            await self._estado(__event_emitter__, f"Editado {Path(ruta).name}")
        return r

    async def escribir_archivo(self, ruta: str, contenido: str, __event_emitter__=None, __event_call__=None) -> str:
        """
        Crea un archivo nuevo con todo su contenido. Si ya existe, pide permiso al usuario para reemplazarlo
        (para cambios en archivos existentes usa editar_archivo).
        :param ruta: archivo
        :param contenido: contenido completo
        """
        esp = self._esp()
        try:
            existe = esp.ruta(ruta).exists()
        except ValueError as e:
            return f"Error: {e}"
        if existe and not esp.carpeta_libre(esp.ruta(ruta)) and not await self._confirmar(__event_call__, "Reemplazar archivo",
                                                f"Reemplazar entero:\n{esp.ruta(ruta)}\n({len(contenido)} caracteres). ¿Permitir?"):
            return "El usuario no permitio reemplazarlo. Usa editar_archivo para cambios puntuales."
        r = await self._hacer(lambda: esp.escribir(ruta, contenido, sobrescribir=True))
        if r.startswith("Listo"):
            await self._estado(__event_emitter__, f"Escrito {Path(ruta).name}")
        return r

    async def deshacer_cambio(self, ruta: str) -> str:
        """
        Vuelve un archivo a como estaba antes del ultimo cambio hecho por la IA (usa los respaldos de .ia-respaldos).
        :param ruta: archivo
        """
        return await self._hacer(lambda: self._esp().deshacer(ruta))

    # ------------------------------------------------------------ git: versiones del proyecto
    async def git_guardar(self, mensaje: str, ruta_proyecto: str = ".", __event_emitter__=None) -> str:
        """
        Guarda una version del proyecto con git (commit de todo lo cambiado). Si el proyecto no usa git, lo inicia
        con un .gitignore. Hazlo cada vez que algo quede funcionando, con un mensaje corto de que cambiaste.
        :param mensaje: que cambiaste (ej "Jefe: patron de hielo")
        :param ruta_proyecto: carpeta del proyecto
        """
        r = await self._hacer(lambda: self._esp().git_guardar(ruta_proyecto, mensaje))
        await self._estado(__event_emitter__, r.split("\n", 1)[0][:80])
        return r

    async def git_historial(self, ruta_proyecto: str = ".", cantidad: int = 15, archivo: str = "") -> str:
        """
        Historial de versiones del proyecto (que se cambio y cuando) y lo que falta guardar.
        :param ruta_proyecto: carpeta del proyecto
        :param cantidad: cuantas versiones mostrar
        :param archivo: opcional, solo las versiones de este archivo
        """
        return await self._hacer(lambda: self._esp().git_historial(ruta_proyecto, cantidad, archivo))

    async def git_ver_version(self, version: str, ruta_proyecto: str = ".", archivo: str = "") -> str:
        """
        Muestra que cambio en una version (diff), o con 'archivo', como era ese archivo en esa version.
        :param version: codigo corto del historial (ej a1b2c3d) o HEAD~1
        :param ruta_proyecto: carpeta del proyecto
        :param archivo: opcional
        """
        return await self._hacer(lambda: self._esp().git_ver_version(ruta_proyecto, version, archivo))

    async def git_restaurar(self, archivo: str, version: str, ruta_proyecto: str = ".", __event_call__=None) -> str:
        """
        Devuelve UN archivo a como estaba en una version anterior (cuando un cambio lo rompio). Respalda el actual.
        :param archivo: archivo relativo al proyecto
        :param version: codigo corto del historial (ej a1b2c3d) o HEAD~1
        :param ruta_proyecto: carpeta del proyecto
        """
        esp = self._esp()
        try:
            libre = esp.carpeta_libre(esp.ruta(ruta_proyecto))
        except ValueError as e:
            return f"Error: {e}"
        if not libre and not await self._confirmar(__event_call__, "Restaurar archivo",
                                                   f"{archivo} volvera a la version {version}.\n\n¿Permitir?"):
            return self._no_aprobado("la restauracion")
        return await self._hacer(lambda: esp.git_restaurar(ruta_proyecto, archivo, version))

    # ------------------------------------------------------------ ejecutar
    async def ejecutar_comando(self, comando: str, carpeta: str = ".", __event_emitter__=None, __event_call__=None) -> str:
        """
        Ejecuta un comando en la terminal (bash en Linux, PowerShell en Windows): compilar, correr, tests, git, godot. Los que solo revisan
        (git status/diff, py_compile, godot --headless --quit...) corren directo; el resto pide confirmacion.
        No uses comandos interactivos ni servidores que nunca terminan. Nunca borra archivos.
        :param comando: comando de la terminal
        :param carpeta: carpeta donde ejecutarlo
        """
        esp = self._esp()
        if esp.comando_bloqueado(comando):
            return "Bloqueado: esta herramienta no borra archivos. Si hay que borrar algo, pideselo al usuario."
        try:
            cwd = esp.ruta(carpeta)
        except ValueError as e:
            return f"Error: {e}"
        siempre = sys.modules[type(esp).__module__].exige_permiso()                        # Windows: no hay con que encerrarlo, pregunta siempre
        if siempre or (self.valves.confirmar_comandos and not esp.comando_seguro(comando) and not esp.carpeta_libre(cwd)):
            if not await self._confirmar(__event_call__, "Ejecutar comando", f"Carpeta: {cwd}\n\n{comando}\n\n¿Permitir?"):
                return self._no_aprobado("el comando")
        await self._estado(__event_emitter__, f"Ejecutando: {comando[:70]}", False)
        r = await self._hacer(lambda: esp.ejecutar(comando, carpeta, encerrar=not siempre))
        await self._estado(__event_emitter__, r.split("\n", 1)[0].strip("[]"))
        return r

    # ------------------------------------------------------------ proyectos grandes: plan + autopiloto
    def _orq(self, ruta: str, datos: dict | None = None) -> dict:
        url = self.valves.orquestador_url.rstrip("/") + ruta
        req = urllib.request.Request(url, data=json.dumps(datos).encode() if datos is not None else None,
                                     headers={"Content-Type": "application/json"}, method="POST" if datos is not None else "GET")
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))

    async def agregar_nota(self, texto: str, ruta_proyecto: str = ".") -> str:
        """
        Agrega lineas a NOTAS-IA.md del proyecto: la memoria que leen los proximos chats y las tareas del autopiloto
        (estructura, decisiones, como compilar). Corto y util.
        :param texto: lo que hay que recordar (una idea por linea)
        :param ruta_proyecto: carpeta del proyecto
        """
        return await self._hacer(lambda: self._esp().agregar_nota(ruta_proyecto, texto))

    async def crear_plan(self, ruta_proyecto: str, objetivo: str, tareas: str, __event_call__=None) -> str:
        """
        Para proyectos GRANDES: guarda un plan de tareas en el proyecto (PLAN.md) para ejecutarlo con ejecutar_plan.
        Antes, entiende el proyecto (contexto_proyecto) y lee la skill "proyectos-grandes". El usuario debe aprobarlo.
        :param ruta_proyecto: carpeta del proyecto (se crea si no existe)
        :param objetivo: que se quiere lograr, en 1-3 frases
        :param tareas: una tarea por linea: "1. Titulo concreto | verificar: comando". Detalles en lineas con sangria debajo. Tareas chicas (15-60 min de trabajo humano), en orden, cada una verificable. Las de DISENO (niveles, jefes, balance) empiezan con "[diseño]" y las hace el arquitecto.
        """
        hc = self._hc()
        esp = self._esp()
        borrador = await self._hacer(lambda: hc.crear_plan(esp, ruta_proyecto, objetivo, tareas, False))
        if borrador.startswith("Error"):
            return borrador
        verifs = sorted({l.split("verificar:", 1)[1].strip() for l in borrador.splitlines() if "verificar:" in l})
        extra = ("\n\nComandos de verificacion que el autopiloto podra ejecutar solo:\n" + "\n".join(f"  {v}" for v in verifs)) if verifs else ""
        if not esp.carpeta_libre(ruta_proyecto) and not await self._confirmar(
                __event_call__, "Aprobar plan", borrador[:3500] + extra + "\n\n¿Apruebas este plan?"):
            return ("Plan guardado en PLAN.md pero SIN APROBAR: el usuario no lo aprobo. Preguntale que quiere cambiar "
                    "y vuelve a llamar a crear_plan con el plan corregido.")
        plan = hc.leer_plan(esp, ruta_proyecto)
        plan["aprobado"] = True
        await self._hacer(lambda: hc.guardar_plan(esp, ruta_proyecto, plan))
        return "Plan aprobado y guardado en PLAN.md. Dile al usuario que puede pedir 'ejecuta el plan'.\n\n" + hc.render_plan(plan)

    async def ver_plan(self, ruta_proyecto: str = ".") -> str:
        """
        Muestra el plan del proyecto con el estado de cada tarea ([x] hecha, [!] fallida, [~] en curso) y sus notas.
        :param ruta_proyecto: carpeta del proyecto
        """
        hc = self._hc()
        plan = await self._hacer(lambda: hc.leer_plan(self._esp(), ruta_proyecto))
        return hc.render_plan(plan) if isinstance(plan, dict) else "Ese proyecto no tiene plan (crealo con crear_plan)."

    async def marcar_tarea(self, ruta_proyecto: str, numero: int, estado: str) -> str:
        """
        Cambia el estado de una tarea del plan: pendiente (para reintentarla), hecha o saltada.
        :param ruta_proyecto: carpeta del proyecto
        :param numero: numero de la tarea
        :param estado: pendiente, hecha o saltada
        """
        hc = self._hc()
        esp = self._esp()
        plan = hc.leer_plan(esp, ruta_proyecto)
        if not plan:
            return "No hay plan."
        if estado not in ("pendiente", "hecha", "saltada"):
            return "Estado invalido: usa pendiente, hecha o saltada."
        for t in plan["tareas"]:
            if t["id"] == int(numero):
                t["estado"] = estado
                if estado == "pendiente":
                    t["intentos"] = 0
                await self._hacer(lambda: hc.guardar_plan(esp, ruta_proyecto, plan))
                return f"Tarea {numero}: {estado}."
        return f"No existe la tarea {numero}."

    async def ejecutar_plan(self, ruta_proyecto: str = ".", max_tareas: int = 0, __event_call__=None) -> str:
        """
        Inicia el AUTOPILOTO: el orquestador hace las tareas pendientes del plan una por una, cada una con contexto
        limpio, verificando y haciendo un commit de git por tarea. Corre en segundo plano (puede tardar horas).
        :param ruta_proyecto: carpeta del proyecto con plan aprobado
        :param max_tareas: cuantas tareas hacer como maximo (0 = todas)
        """
        try:
            hc = self._hc()
            esp = self._esp()
            ruta = str(esp.ruta(ruta_proyecto))
            plan = hc.leer_plan(esp, ruta)
            if not plan:
                return f"No hay plan en {ruta}. Revisa la carpeta (ver_plan) o crealo con crear_plan."
            if not plan.get("aprobado"):
                if not await self._confirmar(__event_call__, "Aprobar y ejecutar plan",
                                             hc.render_plan(plan, corto=True)[:3500] + "\n\n¿Apruebas este plan y lo ejecuto?"):
                    return "El plan no esta aprobado: el usuario no confirmo. Preguntale que quiere cambiar."
                plan["aprobado"] = True
                await self._hacer(lambda: hc.guardar_plan(esp, ruta, plan))
            r = await asyncio.to_thread(self._orq, "/api/autopiloto/iniciar",
                                        {"ruta": ruta, "rol": self.valves.rol_autopiloto, "max_tareas": int(max_tareas)})
        except Exception as e:
            return f"No pude hablar con el orquestador: {e}"
        if not r.get("ok"):
            return f"No se inicio: {r.get('mensaje')}"
        return ("Autopiloto iniciado. Trabaja en segundo plano: el avance se ve en la barra de la app (arriba) y en "
                "Sistema; se puede consultar con estado_autopiloto y parar con detener_autopiloto. Mientras corre, "
                "el chat puede tardar mas en responder porque comparte la tarjeta.")

    async def autopiloto_esta_noche(self, ruta_proyecto: str, horas: float = 0) -> str:
        """
        Deja el plan del proyecto en la COLA DE LA NOCHE: el autopiloto lo sigue solo en el horario de la noche (o
        cuando nadie usa el PC) y avisa al celular al terminar. Usalo cuando el usuario diga "hazlo esta noche",
        "mientras duermo", etc. El plan debe estar creado y aprobado.
        :param ruta_proyecto: carpeta del proyecto
        :param horas: maximo de horas (0 = lo configurado en la cola)
        """
        esp = self._esp()
        try:
            ruta = str(esp.ruta(ruta_proyecto))
        except ValueError as e:
            return f"Error: {e}"
        try:
            r = await asyncio.to_thread(self._orq, "/api/cola", {"tipo": "autopiloto", "titulo": "Autopiloto: " + Path(ruta).name,
                                                                "datos": {"ruta": ruta, "rol": self.valves.rol_autopiloto, "horas": horas}})
        except Exception as ex:
            return f"No pude hablar con el orquestador: {ex}"
        c = (r.get("info") or {}).get("config") or {}
        return (f"Listo: quedo en la cola de la noche ({c.get('desde', '?')} a {c.get('hasta', '?')}); hay "
                f"{(r.get('info') or {}).get('pendientes', '?')} trabajo(s) pendiente(s). Se ve en la app, pestana Trabajos.")

    async def estado_autopiloto(self) -> str:
        """
        Dice que esta haciendo el autopiloto: tarea actual, cuantas lleva y su ultimo mensaje.
        """
        try:
            e = await asyncio.to_thread(self._orq, "/api/autopiloto")
        except Exception as ex:
            return f"No pude hablar con el orquestador: {ex}"
        if not e.get("proyecto"):
            return "El autopiloto no se ha usado desde que se inicio el orquestador."
        return (f"{'Trabajando' if e.get('activo') else 'Detenido'} en {e.get('proyecto')}: {e.get('hechas', 0)}/{e.get('total', 0)} "
                f"tareas hechas. {('Actual: ' + e['actual'] + '. ') if e.get('actual') else ''}Estado: {e.get('mensaje', '')}.")

    async def detener_autopiloto(self) -> str:
        """
        Detiene el autopiloto al terminar el paso actual (la tarea a medias queda pendiente).
        """
        try:
            r = await asyncio.to_thread(self._orq, "/api/autopiloto/detener", {})
        except Exception as e:
            return f"No pude hablar con el orquestador: {e}"
        return r.get("mensaje", "")

    # ------------------------------------------------------------ web
    async def leer_pagina_web(self, url: str, __event_emitter__=None) -> str:
        """
        Lee una pagina web (documentacion, API, issue) y devuelve su texto.
        :param url: direccion completa con https://
        """
        await self._estado(__event_emitter__, f"Leyendo {url[:70]}", False)
        r = await self._hacer(lambda: self._esp().leer_web(url))
        await self._estado(__event_emitter__, "Pagina leida")
        return r
