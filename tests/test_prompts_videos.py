"""Skill de videos: se ofrece sola y el chat le pasa la imagen a generar_video."""
import asyncio
import types


def test_pista_solo_al_pedir_un_video(orq):
    assert "prompts-videos" in orq["skills_para"]("hazme un video de un gato estilo anime", [])
    assert "prompts-videos" in orq["skills_para"]("anima esta imagen", [])
    assert "prompts-videos" not in orq["skills_para"]("transcribe este video de youtube", [])
    assert "prompts-videos" not in orq["skills_para"]("cuentame de los animales", [])


def test_chat_pasa_sus_mensajes_y_usa_h3_por_defecto(orq, monkeypatch):
    visto = {}

    async def generar_video(prompt, **k):
        visto.update(k)
        return "listo"
    monkeypatch.setitem(orq, "_nucleo_comfy", lambda: types.SimpleNamespace(generar_video=generar_video))
    msgs = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}]}]
    monkeypatch.setitem(orq, "_mensajes_del_chat", lambda ctx: msgs)
    asyncio.run(orq["_video"](types.SimpleNamespace(), {"prompt": "she slowly blinks", "desde_imagen": True}))
    assert visto["__messages__"] is msgs and visto["motor"] == "h3" and visto["calidad"] == "normal"


def test_crear_video_activa_el_grupo(orq):
    assert "video" in orq["grupos_por_texto"]("anima esta imagen")
    assert "video" not in orq["grupos_por_texto"]("cuentame de los animales")
    assert "video" in orq["grupos_por_texto"]("creame un video de un perro")


def test_no_gasta_la_tarjeta_con_un_prompt_vacio(orq, monkeypatch):
    llamadas = []

    async def generar_video(prompt, **k):
        llamadas.append(prompt)
        return "listo"
    monkeypatch.setitem(orq, "_nucleo_comfy", lambda: types.SimpleNamespace(generar_video=generar_video))
    monkeypatch.setitem(orq, "_mensajes_del_chat", lambda ctx: [])
    res, _ = asyncio.run(orq["_video"](types.SimpleNamespace(), {"prompt": "prompt"}))
    assert "No genere" in res and not llamadas


def test_pista_llega_a_mensajes_con_imagen(orq):
    img = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}
    msgs = [{"role": "user", "content": [{"type": "text", "text": "anima esta imagen"}, img]}]
    orq["pista_skills"](msgs, [])
    assert "prompts-videos" in msgs[0]["content"][-1]["text"] and img in msgs[0]["content"]


def test_leer_una_skill_no_activa_herramientas_de_trabajo(orq):
    filas = [{"rol": "user", "contenido": "hazme un video de un gato"},
             {"rol": "tool", "contenido": "guia", "extra": {"nombre": "ver_skill"}}]
    assert "archivos" not in orq["grupos_efectivos"]({"herramientas": ["auto"]}, filas)


def test_pista_de_linux(orq):
    con = lambda x: "linux-sistema" in orq["skills_para"](x, [])
    for si in ("instalame steam", "no me funciona el audio", "el wifi se corta", "como actualizo con apt", "no arranca el escritorio"):
        assert con(si), si
    for no in ("instala este modelo", "instalame este mod de skyrim", "hazme un video de un gato", "que es una instalacion artistica"):
        assert not con(no), no
