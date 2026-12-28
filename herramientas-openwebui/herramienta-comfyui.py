"""
title: Imagenes con ComfyUI (orquestador)
author: Klem Orchestrator
version: 2.11
description: Genera y edita imagenes con los workflows de ComfyUI de Klem Orchestrator\\comfy-workflows, con una guia de prompt por workflow. La logica vive en orquestador\\comfy_nucleo.py (se actualiza sin volver a pegar esto).
requirements: httpx
"""

import importlib.util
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
        carpeta_nucleo: str = Field(str(Path.home() / "Klem Orchestrator" / r"orquestador"), description="Donde esta comfy_nucleo.py")
        comfy_url: str = Field("http://127.0.0.1:8188", description="Direccion de ComfyUI")
        orquestador_url: str = Field("http://127.0.0.1:8080", description="Direccion del Orquestador IA")
        carpeta_workflows: str = Field(str(Path.home() / "Klem Orchestrator" / r"comfy-workflows"),
                                       description="Carpeta con los workflows (formato API .json) y sus guias (.md)")
        workflow_por_defecto: str = Field("", description="Workflow para generar si no se indica (vacio = el primero)")
        editor_por_defecto: str = Field("", description="Workflow para editar si no se indica (vacio = el primero con Load Image)")
        liberar_tarjeta_despues: bool = Field(True, description="Al terminar, ComfyUI descarga sus modelos de la VRAM")
        liberar_ram_despues: bool = Field(True, description="(Solo si modo_ram = 'manual') Al terminar, ComfyUI tambien suelta la RAM")
        maximo_por_mensaje: int = Field(4, description="Cuantas imagenes como maximo por cada mensaje del usuario")
        modo_ram: str = Field("auto", description="'auto' (suelta la RAM solo si el modelo de texto es MoE), 'siempre', 'nunca' o 'manual'")
        recargar_modelo_al_terminar: bool = Field(True, description="Al terminar, vuelve a cargar el modelo de texto que estaba antes")
        modo_mostrar: str = Field("archivo", description="'archivo' (adjunta al mensaje), 'markdown' o 'ambos'")
        minutos_maximos: int = Field(15, description="Tiempo maximo por imagen")

    def __init__(self):
        self.valves = self.Valves()
        self._mod = None
        self._mtime = 0.0

    def _n(self):
        ruta = Path(_ro(self.valves.carpeta_nucleo)) / "comfy_nucleo.py"
        mt = ruta.stat().st_mtime
        if self._mod is None or mt != self._mtime:
            spec = importlib.util.spec_from_file_location("comfy_nucleo", ruta)
            mod = importlib.util.module_from_spec(spec)
            sys.modules["comfy_nucleo"] = mod
            spec.loader.exec_module(mod)
            self._mod, self._mtime = mod, mt
        return self._mod.Nucleo(self.valves)

    async def listar_workflows_de_imagen(self) -> str:
        """
        Lista los workflows de imagen (para generar y para editar) CON LA GUIA DE PROMPT de cada uno.
        Llamala antes de la primera imagen del chat y escribe el prompt como dice la guia del workflow que uses.
        """
        return await self._n().listar_workflows_de_imagen()

    async def listar_loras(self) -> str:
        """
        Lista las LoRAs instaladas (estilos o personajes extra) con su modelo base, palabras clave e intensidad.
        Usala cuando el usuario pida una LoRA o un estilo especial (pixel art, un personaje, un estilo de dibujo).
        """
        return await self._n().listar_loras()

    async def generar_imagen(self, prompt: str, workflow: str = "", ancho: int = 0, alto: int = 0, loras: str = "",
                             __messages__=None, __event_emitter__=None) -> str:
        """
        Genera una imagen nueva con ComfyUI. El prompt va en ingles y con el estilo que pide la guia del workflow
        (ver listar_workflows_de_imagen): Qwen = frases descriptivas; WAI/anime = etiquetas separadas por comas.
        :param prompt: el prompt en ingles, escrito segun la guia del workflow
        :param workflow: nombre del workflow (vacio = el predeterminado). Para anime/ilustracion usa el de WAI si existe
        :param ancho: ancho en pixeles (0 = el recomendado del workflow)
        :param alto: alto en pixeles (0 = el recomendado del workflow)
        :param loras: opcional, LoRAs a usar separadas por coma con su intensidad, ej "pixel-art:0.9". Deben ser del mismo modelo base que el workflow (ver listar_loras)
        """
        return await self._n().generar_imagen(prompt, workflow, ancho, alto, __messages__, __event_emitter__, loras)

    async def editar_imagen(self, instruccion: str, workflow: str = "", loras: str = "", __messages__=None,
                            __event_emitter__=None) -> str:
        """
        Edita una imagen con ComfyUI: la ultima que el usuario subio al chat o, si no hay, la ultima generada.
        Instruccion en ingles y concreta: que cambiar y que debe quedar igual (ver la guia del editor).
        :param instruccion: que cambiar, en ingles (ej: "change the jacket to red, keep everything else the same")
        :param workflow: nombre del workflow de edicion (vacio = el predeterminado)
        :param loras: opcional, LoRAs del mismo modelo base que el editor, ej "pixel-art:0.9" (ver listar_loras)
        """
        return await self._n().editar_imagen(instruccion, workflow, __messages__, __event_emitter__, loras)


    async def crear_sprites(self, descripcion: str, carpeta_proyecto: str, nombre: str, poses: str = "idle",
                            tipo: str = "personaje", estilo: str = "", tamano: int = 128, pixel_art: bool = False,
                            __event_emitter__=None) -> str:
        """
        Crea SPRITES para un juego de Godot y los guarda en el proyecto (assets/sprites/<nombre>/): PNG con fondo
        transparente, una hoja con todas las poses y un SpriteFrames (.tres) listo para un AnimatedSprite2D.
        Las poses extra se hacen editando la primera, asi el personaje se mantiene igual.
        :param descripcion: como es, en ingles y concreto (ej "a small red robot with a big blue arm cannon and yellow visor")
        :param carpeta_proyecto: carpeta del proyecto de Godot (la que tiene project.godot)
        :param nombre: nombre corto del sprite (ej "jugador", "slime", "moneda")
        :param poses: poses separadas por coma, en ingles (ej "idle, walking, jumping, shooting, hurt"). Maximo 8
        :param tipo: personaje, objeto o fondo
        :param estilo: estilo visual (ej "anime", "cartoon", "dark fantasy", "megaman x style")
        :param tamano: lado del sprite en pixeles (32, 64, 128, 256...)
        :param pixel_art: true para pixel art (reduce colores y bordes duros)
        """
        return await self._n().crear_sprites(descripcion, carpeta_proyecto, nombre, poses, tipo, estilo, tamano, pixel_art,
                                             __event_emitter__)

    async def generar_video(self, prompt: str, segundos: int = 5, calidad: str = "normal", desde_imagen: bool = False,
                            motor: str = "h3", escenas: str = "", voz_personajes: str = "", narracion: str = "",
                            voz_narrador: str = "", escalar: bool = False, borrador: bool = False, __messages__=None,
                            __event_emitter__=None) -> str:
        """
        Genera un VIDEO corto CON AUDIO (MiniMax H3) a partir de texto, o anima la ultima imagen del chat (desde_imagen=true).
        Tarda 5 a 8 minutos: avisale al usuario antes. Prompt en INGLES y detallado: sujeto, accion, movimiento de camara,
        entorno, luz, estilo Y lo que se escucha (sonidos, musica, dialogos entre comillas). Ej: "A small red fox walks
        through a snowy forest at sunrise, the camera tracks beside it at ground level. Soft crunching footsteps, gentle
        wind, distant birds. Cinematic, realistic."
        :param prompt: descripcion del video en ingles (que pasa, como se mueve la camara, que se escucha)
        Videos LARGOS (mas de 15 s, hasta 120): se hacen por partes de ~15 s que continuan una a otra y se unen solas;
        tardan mucho (60 s = cerca de 1 hora): confirma con el usuario antes. Para ellos escribe en "prompt" lo comun
        (personajes, lugar, estilo, sonido de fondo) y en "escenas" que pasa en cada parte, en orden.
        :param segundos: duracion, 2 a 120 (con motor wan, maximo 5)
        :param calidad: rapida (960x544), normal (1344x768, recomendada) o alta (mas lenta)
        :param desde_imagen: true para animar la ultima imagen subida o generada en el chat
        :param motor: "h3" (MiniMax H3: mejor calidad y con audio; usalo siempre) o "wan" (Wan 2.2 sin audio; solo si el usuario lo pide)
        :param escenas: solo videos largos: lo que pasa en cada parte de ~15 s, en ingles, separadas por | (ej "The fox wakes up | It runs across a frozen lake | It howls at the sunrise")
        :param voz_personajes: opcional, voces guardadas (listar_voces) para los personajes que hablan, una o varias: "Alicia=mi_voz, Bruno=narrador_viejo" (experimental). En el prompt pon lo que dice cada personaje entre comillas
        :param narracion: opcional, voz en off encima del video (~2,5 palabras por segundo de video). Para varias voces, una linea por frase "voz: texto"
        :param voz_narrador: voz para la narracion (de listar_voces o predefinida)
        :param escalar: solo con motor wan: agrandar x2 al final
        :param borrador: true = borrador rapido (solo la primera pasada, baja resolucion, ~4 min en vez de ~13). Usalo si el usuario pide "borrador", "prueba rapida" o "a ver como queda"; despues, si le gusta, remasterizar_video lo deja en calidad completa
        """
        return await self._n().generar_video(prompt, segundos, calidad, desde_imagen, __messages__, __event_emitter__,
                                             True, escalar, "", "", motor, escenas,
                                             voz_personajes, narracion, voz_narrador, borrador)

    async def remasterizar_video(self, borrador: str = "", __event_emitter__=None) -> str:
        """
        Remasteriza un borrador de video (MiniMax H3): le hace la segunda pasada a calidad completa con el mismo
        prompt y semilla. Tarda 6 a 9 minutos: avisale al usuario antes. Usala cuando el usuario diga "remasterizalo",
        "dejalo en buena calidad" o "me gusta, terminalo" despues de un borrador.
        :param borrador: la ruta FreeVideo/... que devolvio generar_video con borrador=true; vacio = el ultimo borrador hecho en el chat
        """
        return await self._n().remasterizar_video(borrador, __event_emitter__)

    async def listar_voces(self) -> str:
        """
        Lista las voces disponibles para generar_voz: las del usuario (clonadas o creadas) y las predefinidas.
        Usala antes de generar una voz si el usuario pide una voz concreta.
        """
        return await self._n().listar_voces()

    async def generar_voz(self, texto: str, voz: str = "", idioma: str = "es", estilo: str = "",
                          __event_emitter__=None) -> str:
        """
        Convierte texto en VOZ hablada (Qwen3-TTS) y la deja en el chat con su reproductor. Sirve para narraciones,
        dialogos, locuciones o leer un texto. Puede usar una voz del usuario (clonada o creada), una predefinida, o
        una voz descrita.
        :param texto: lo que debe decir, con buena puntuacion. Para un dialogo con varias voces, una linea por frase: "nombre_de_voz: texto"
        :param voz: nombre de una voz de listar_voces; "descrita" para inventar una con 'estilo'; vacio = predefinida
        :param idioma: es, en, ja, pt, fr, it, de, ko, zh o auto
        :param estilo: con voz predefinida: el tono (ej "alegre y con energia", "susurrando"); con voz "descrita": como es la voz (ej "hombre mayor, voz grave y ronca")
        """
        return await self._n().generar_voz(texto, voz, idioma, estilo, __event_emitter__)

    async def generar_musica(self, estilo: str, letra: str = "", segundos: int = 60, idioma: str = "es", bpm: int = 120,
                             tonalidad: str = "C major", __messages__=None, __event_emitter__=None) -> str:
        """
        Genera MUSICA (ACE-Step 1.5): canciones con letra cantada o instrumentales.
        :param estilo: genero, instrumentos, voz y ambiente, en ingles (ej: "upbeat synthwave, female vocals, 80s drums, energetic")
        :param letra: letra con secciones [Verse], [Chorus], [Bridge] en el idioma pedido. Vacio o "[Instrumental]" = sin voz
        :param segundos: duracion, 10 a 300
        :param idioma: codigo del idioma de la letra (es, en, ja...)
        :param bpm: tempo (60 lento, 120 normal, 160 rapido)
        :param tonalidad: ej "C major", "A minor", "E minor"
        """
        return await self._n().generar_musica(estilo, letra, segundos, idioma, bpm, tonalidad, __messages__, __event_emitter__)
