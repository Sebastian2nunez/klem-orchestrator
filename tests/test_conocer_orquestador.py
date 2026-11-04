"""Lo que los modelos saben de si mismos: ver_orquestador, las skills y la copia de trabajo. Sin modelos ni tarjeta."""
import asyncio
import json
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "motor"))
import copia_klem as cw  # noqa: E402


def test_lee_codigo_y_documentacion(orq):
    assert "Klem Orchestrator" in orq["vo_leer"]("AGENTS.md", 1, 5)
    assert "def responder" in orq["vo_leer"]("orquestador/partes/14_chat.py", 340, 20)
    assert "sigue con desde=" in orq["vo_leer"]("orquestador/partes/14_chat.py", 1, 5)


@pytest.mark.parametrize("ruta", [
    "orquestador/datos/chats.sqlite3", "orquestador/registros/pedidos.jsonl", "orquestador/registros/ultimo_pedido_consulta.json",
    "orquestador/orquestador.json", "programador.json", "../../.config/klem/entorno", "/etc/passwd",
    "orquestador/../../../.ssh/id_rsa", "para-borrar/web_nucleo.py.antes-buscador-bloqueado"])
def test_no_entrega_lo_privado(orq, ruta):
    assert orq["vo_leer"](ruta).startswith("No puedo leer")


def test_un_enlace_no_saca_de_la_lista(orq, tmp_path, monkeypatch):
    (tmp_path / "secreto.py").write_text("clave")
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / "enlace.py").symlink_to(tmp_path / "secreto.py")
    monkeypatch.setitem(orq, "KLEM", tmp_path / "repo")
    assert orq["vo_leer"]("enlace.py").startswith("No puedo leer")


def test_buscar_encuentra_y_no_lee_privado(orq):
    assert "orquestador/partes/14_chat.py" in orq["vo_buscar"]("async def responder(")
    assert "no aparece" in orq["vo_buscar"]("funcion_que_no_existe_xyz")
    assert "Falta" in orq["vo_buscar"]("")


def test_config_tapa_las_claves(orq, monkeypatch):
    cfg = {"roles": {"chat": "m"}, "claveRed": "S3CRETA", "avisos": {"activo": True, "tema": "T0PICO", "servidor": "https://x"},
           "urlPublica": "https://mi.ts.net", "ajustes": {"m": {"ctx": 1}}}
    monkeypatch.setitem(orq, "leer_config", lambda: cfg)
    texto = orq["vo_config"]()
    assert not re.search("S3CRETA|T0PICO|mi.ts.net", texto) and '"chat": "m"' in texto


def test_acciones_de_la_herramienta(orq, monkeypatch):
    async def estado_falso():
        return {"modelo": {"id": "m"}, "clave": "no sale", "eventos": [{"texto": "e"}] * 30, "aprobaciones": [1]}
    monkeypatch.setitem(orq, "api_estado", estado_falso)
    assert "14_chat.py" in asyncio.run(orq["ver_orquestador"]({"accion": "mapa"}))
    assert "modelo" in json.loads(asyncio.run(orq["ver_orquestador"]({"accion": "estado"})))
    assert "medianas" in json.loads(asyncio.run(orq["ver_orquestador"]({"accion": "trazas"})))
    assert "no valida" in asyncio.run(orq["ver_orquestador"]({"accion": "borrar"}))


def test_esta_en_todos_los_chats_y_no_manda_al_constructor(orq):
    nombres = [e["function"]["name"] for e in orq["esquemas_chat"]({"herramientas": []})]
    assert "ver_orquestador" in nombres and "ver_orquestador" in orq["HERRAMIENTAS_SIN_CODIGO"]


@pytest.mark.parametrize("skill", ["orquestador", "orquestador-cambios"])
def test_lo_que_dicen_las_skills_existe(orq, skill):
    """Una guia que nombra funciones o archivos viejos hace inventar: esto avisa si el codigo cambia."""
    texto = (RAIZ / "skills" / f"{skill}.md").read_text(encoding="utf-8")
    assert len(texto) < 14000                    # ver_skill corta en programador.json -> maxCaracteres
    fuera_del_ejemplo = re.sub(r"```.*?```", "", texto, flags=re.S)
    codigo = (RAIZ / "orquestador" / "herramientas_codigo.py").read_text(encoding="utf-8")
    for nombre in re.findall(r"`(\w+)\(\)`", fuera_del_ejemplo):
        assert nombre in orq, f"{skill} nombra {nombre}() y no existe"
    for nombre in re.findall(r"`([A-Z][A-Z_]{4,})`", fuera_del_ejemplo):
        assert nombre in orq or nombre in codigo, f"{skill} nombra {nombre} y no existe"
    for ruta in re.findall(r"`((?:orquestador|skills|motor|linux)/[\w./-]+\.\w+|\d\d_\w+\.py)`", fuera_del_ejemplo):
        ok = (RAIZ / ruta).exists() or (RAIZ / "orquestador" / "partes" / ruta).exists()
        assert ok, f"{skill} nombra {ruta} y no existe"


def test_la_receta_de_la_skill_funciona(orq):
    """El ejemplo de la guia es codigo que se puede pegar: si deja de calzar con las partes, hay que corregirlo."""
    texto = (RAIZ / "skills" / "orquestador-cambios.md").read_text(encoding="utf-8")
    codigo = re.search(r"```python\n(.*?)```", texto, re.S).group(1)
    ns = dict(orq)
    ns["hacer_mi_cosa"] = lambda t: "hecho " + t
    exec(codigo, ns)
    assert "mi_cosa" in [e["function"]["name"] for e in ns["esquemas_chat"]({"herramientas": []})]
    assert asyncio.run(ns["ejecutar_herramienta_chat"](None, "mi_cosa", {"texto": "x"})) == ("hecho x", [])
    orq["HERRAMIENTAS_SIN_CODIGO"].discard("mi_cosa")


def test_pistas_y_rol_de_las_preguntas_sobre_el_sistema(orq):
    skills = orq["skills_para"]
    assert "orquestador" in skills("como funciona el orquestador", [])
    assert "orquestador-cambios" in skills("quiero agregarle una funcion al orquestador", [])
    assert "orquestador-cambios" in skills("agrega un boton a la app de Klem Orchestrator", [])
    for texto in ("estas klem no sirven", "que klem estas diciendo", "dame ideas para un sistema solar"):
        assert not {"orquestador", "orquestador-cambios"} & set(skills(texto, [])), texto


# ---------------------------------------------------------------- copia de trabajo
@pytest.fixture
def repo(tmp_path, monkeypatch):
    raiz = tmp_path / "real"
    (raiz / "orquestador" / "partes").mkdir(parents=True)
    (raiz / "orquestador" / "datos").mkdir()
    (raiz / "tests").mkdir()
    (raiz / "orquestador" / "partes" / "01_base.py").write_text("base = 1\n")
    (raiz / "skills.md").write_text("guia\n")
    (raiz / "orquestador" / "datos" / "chats.sqlite3").write_text("privado")
    (raiz / "orquestador" / "orquestador.json").write_text("{}")
    monkeypatch.setattr(cw, "RAIZ", raiz)
    copia = tmp_path / "copia"
    assert cw.preparar(copia, False) == 0
    return raiz, copia


def test_copia_no_lleva_lo_privado(repo):
    _, copia = repo
    assert (copia / "skills.md").exists()
    assert not (copia / "orquestador" / "datos").exists() and not (copia / "orquestador" / "orquestador.json").exists()


def test_preparar_no_pisa_trabajo_sin_aplicar(repo):
    _, copia = repo
    (copia / "skills.md").write_text("trabajo\n")
    cw.preparar(copia, False)
    assert (copia / "skills.md").read_text() == "trabajo\n"
    (repo[0] / "otro.md").write_text("nuevo\n")
    cw.preparar(copia, True)
    assert (copia / "skills.md").read_text() == "guia\n"
    assert any("trabajo" in f.read_text() for f in copia.parent.glob("copia.antes-*/skills.md"))


def test_preparar_sin_cambios_pendientes_se_pone_al_dia(repo):
    raiz, copia = repo
    (raiz / "skills.md").write_text("guia nueva\n")
    cw.preparar(copia, False)
    assert (copia / "skills.md").read_text() == "guia nueva\n"
    assert cw.cambios(copia) == {"nuevos": [], "editados": [], "borrados": []}


def test_aplicar_respalda_y_no_borra(repo, capsys):
    raiz, copia = repo
    (copia / "skills.md").write_text("mejor\n")
    (copia / "nuevo.py").write_text("x = 1\n")
    (copia / "orquestador" / "partes" / "01_base.py").unlink()
    assert cw.aplicar(copia, sys.executable, probar=False) == 0
    assert (raiz / "skills.md").read_text() == "mejor\n" and (raiz / "nuevo.py").exists()
    assert (raiz / "orquestador" / "partes" / "01_base.py").exists()
    assert list((raiz / "para-borrar").glob("antes-copia-*/skills.md"))[0].read_text() == "guia\n"
    capsys.readouterr()
    cw.ver_diff(copia)
    assert "skills.md" not in capsys.readouterr().out      # lo aplicado ya no sale como pendiente


def test_aplicar_no_pisa_lo_que_cambio_en_el_real(repo):
    raiz, copia = repo
    (copia / "skills.md").write_text("copia\n")
    (raiz / "skills.md").write_text("otro cambio\n")
    assert cw.aplicar(copia, sys.executable, probar=False) == 2
    assert (raiz / "skills.md").read_text() == "otro cambio\n"


def test_aplicar_sin_permiso_no_toca_nada(repo, monkeypatch, capsys):
    raiz, copia = repo
    (copia / "skills.md").write_text("cambio\n")

    def sin_permiso(*a, **k):
        raise PermissionError("encierro")
    monkeypatch.setattr(cw.tempfile, "TemporaryFile", sin_permiso)
    assert cw.main(["aplicar", "--destino", str(copia)]) == 4
    assert "pedir_permiso" in capsys.readouterr().out and (raiz / "skills.md").read_text() == "guia\n"


def test_aplicar_se_detiene_si_fallan_las_pruebas(repo):
    raiz, copia = repo
    (copia / "tests" ).mkdir(exist_ok=True)
    (copia / "tests" / "test_x.py").write_text("def test_x():\n    assert False\n")
    (copia / "skills.md").write_text("roto\n")
    assert cw.aplicar(copia, sys.executable) == 3
    assert (raiz / "skills.md").read_text() == "guia\n"


def test_diff_marca_seguridad(repo, capsys):
    _, copia = repo
    (copia / "orquestador" / "partes" / "01_base.py").write_text("base = 2\n")
    cw.ver_diff(copia)
    salida = capsys.readouterr().out
    assert "01_base.py" in salida and "[SEGURIDAD]" in salida


# ---------------------------------------------------------------- racha de fallos (parte 38)
def _pasos(*pares):
    msgs = [{"role": "user", "content": "hazlo"}]
    for i, (comando, salida) in enumerate(pares):
        msgs.append({"role": "assistant", "tool_calls": [{"id": f"c{i}", "function": {
            "name": "ejecutar_comando", "arguments": json.dumps({"comando": comando})}}]})
        msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": salida})
    return msgs


MAL = "[codigo 2, 0.3 s]\nError applying option 'x'"


def test_programa_del_comando(orq):
    f = orq["programa_del_comando"]
    assert f("cd ~/D\ncat > a.txt\nffmpeg -y -i a b | tail -3") == "ffmpeg"
    assert f("VAR=1 timeout 5 python3 x.py") == "python3"
    assert f("ls -l; echo hola") == ""
    assert f("cd d\ncat > n.txt <<'EOF'\nzoompan=z=1,hue=s=1\nEOF\nffmpeg -y -i a b | tail -3") == "ffmpeg"


def test_avisa_con_errores_distintos_y_no_antes(orq):
    bucle = orq["avisar_si_bucle"]
    pasos = [(f"ffmpeg -opcion{i}", f"[codigo 1, 0 s]\nError applying option 'o{i}'") for i in range(4)]
    assert bucle({"tools": [1], "messages": _pasos(*pasos[:3])}) is None
    cuerpo = {"tools": [1], "messages": _pasos(*pasos)}
    assert "`ffmpeg` lleva 4 fallos" in bucle(cuerpo)
    assert "lleva 4 fallos" in cuerpo["messages"][-1]["content"]


def test_codigo_cero_con_fallo_por_tubo_cuenta(orq):
    assert orq["racha_de_fallos"](_pasos(("ffmpeg -i a b | tail -3", "[codigo 0, 0 s]\nConversion failed!"))) == ("ffmpeg", 1)


def test_ayuda_no_cuenta_y_un_exito_reinicia(orq):
    racha = orq["racha_de_fallos"]
    assert racha(_pasos(("ffmpeg a", MAL), ("ffmpeg -h filter=hue", "[codigo 0, 0 s]\nayuda"), ("ffmpeg b", MAL))) == ("ffmpeg", 2)
    assert racha(_pasos(("ffmpeg a", MAL), ("ffmpeg b", "[codigo 0, 0 s]\nlisto"), ("ffmpeg c", MAL))) == ("ffmpeg", 1)
    assert racha(_pasos(("ffmpeg a", MAL), ("ffmpeg b", "[codigo 0, 0 s]\nlisto"))) is None


def test_un_mensaje_nuevo_del_usuario_empieza_de_cero(orq):
    msgs = _pasos(("ffmpeg a", MAL), ("ffmpeg b", MAL), ("ffmpeg c", MAL))
    otros = _pasos(("ffmpeg d", MAL))
    assert orq["racha_de_fallos"](msgs + otros) == ("ffmpeg", 1)
