"""Una sola fila para la tarjeta: el lado de Klem (parte 41) y el que se agrega a un gpu.py (motor/klem_gpu.py)."""
import asyncio
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "motor"))
import klem_gpu  # noqa: E402


def test_adaptar_ida_y_vuelta(tmp_path):
    f = tmp_path / "gpu.py"
    for salto in (b"\n", b"\r\n"):
        original = (RAIZ / "tests" / "gpu_falso" / "gpu.py").read_bytes().replace(b"\r\n", b"\n").replace(b"\n", salto)
        f.write_bytes(original)
        assert klem_gpu.adaptar(f)[0] and klem_gpu.adaptar(f) == (True, "ya estaba asi")
        assert f.read_bytes().count(b"\n") == f.read_bytes().count(salto)
        assert klem_gpu.adaptar(f, False)[0] and f.read_bytes() == original
    f.write_bytes(original.replace(b"            descargar_strata()", b"            pass"))
    antes = f.read_bytes()
    bien, por_que = klem_gpu.adaptar(f)
    assert not bien and "descargar_strata" in por_que and f.read_bytes() == antes


def test_tipo_de_trabajo():
    assert klem_gpu.tipo_de(["PY", "editar_qwen.py", "in.png", "out.png"]) == "editar_qwen.py"
    assert klem_gpu.tipo_de(["PY", "npc.py", "malla", "elfa"]) == "npc.py malla"
    assert klem_gpu.tipo_de(["BLENDER", "-b", "-P", "C:\\x\\casa.py"]) == "casa.py"


def test_run_no_recarga_entre_trabajos(monkeypatch):
    """El cliente deja que Klem recargue el modelo; con Klem cerrado lo hace el, como antes."""
    hizo = []
    for abierto in (True, False):
        g = {n: (lambda *a: None) for n in klem_gpu.NECESARIAS}
        g["preparar_llm"] = lambda *a: hizo.append("propio")
        monkeypatch.setattr(klem_gpu.Klem, "abierto", lambda self: abierto)
        klem_gpu.integrar(g, "run")
        g["preparar_llm"](120)
    assert hizo == ["propio"]


def _limpiar(orq, tmp_path, monkeypatch, **ajustes):
    g = orq["cabe_al_lado"].__globals__
    monkeypatch.setitem(g, "TARJETA_MEDIDO", tmp_path / "medidos.json")
    monkeypatch.setitem(g, "ajustes_trabajos", lambda: {"modo": "afinado", "esperaMaxChat": 90, "colchon": 25, "ramModeloGB": 0, **ajustes})
    monkeypatch.setitem(g, "gestor", orq["Gestor"]())
    orq["prestamos"].clear()
    return g


def test_cabe_al_lado_solo_si_se_midio(orq, tmp_path, monkeypatch):
    g = _limpiar(orq, tmp_path, monkeypatch)
    monkeypatch.setitem(g, "_vram_nvml", lambda: {"usado": 6700, "total": 8192})
    monkeypatch.setitem(g, "_ram_libre", lambda: 6000)
    monkeypatch.setattr(orq["gestor"], "modelo", {"id": "x"})
    monkeypatch.setattr(orq["gestor"], "estado", "listo")
    p = {"tipo": "render.py", "comfy": False, "pico": 700, "ram": 900, "seg": 20}
    assert not orq["cabe_al_lado"](p)
    for _ in range(2):
        g["_aprender"](p)
    assert orq["cabe_al_lado"](p)
    assert not orq["cabe_al_lado"]({**p, "comfy": True})
    g["_aprender"]({**p, "pico": 3000})
    assert not orq["cabe_al_lado"](p)


def test_el_chat_pasa_antes_que_un_trabajo_largo(orq, tmp_path, monkeypatch):
    g = _limpiar(orq, tmp_path, monkeypatch)
    p = {"tipo": "material.py roble", "pico": None, "ram": 1, "seg": 40}
    assert not orq["sigue_el_trabajo"](p, 0)            # no se sabe cuanto dura
    for _ in range(2):
        g["_aprender"](p)
    otro = {"tipo": "material.py pino"}
    assert orq["sigue_el_trabajo"](otro, 30) and not orq["sigue_el_trabajo"](otro, 60)


def test_no_guarda_lugar_si_nunca_siguen(orq, tmp_path, monkeypatch):
    g = _limpiar(orq, tmp_path, monkeypatch)
    assert g["_colchon"]("a.py") == 25
    for _ in range(3):
        g["_anotar_si_sigue"]("a.py", False)
    assert g["_colchon"]("a.py") == 0
    g["_anotar_si_sigue"]("a.py", True, corregir=True)
    assert g["_colchon"]("a.py") == 25


def test_dos_trabajos_comparten_un_prestamo(orq, tmp_path, monkeypatch):
    """El modelo sale una vez y vuelve una vez; el turno queda libre al final."""
    g = _limpiar(orq, tmp_path, monkeypatch, colchon=0)
    gestor, hizo = orq["gestor"], []

    async def nada(*a):
        return None

    async def descargar():
        hizo.append("descargar")
        gestor.modelo = None

    async def cargar(m):
        hizo.append("cargar " + m["id"])

    async def correr(p):
        hizo.append(p["id"])
        orq["prestamos"].remove(p)

    for k, v in {"_correr_prestamo": correr, "_vaciar_comfy": nada, "_esperar_ram": nada, "api_cargar_interno": cargar, "_ram_para": lambda *a: 0}.items():
        monkeypatch.setitem(g, k, v)
    monkeypatch.setattr(gestor, "descargar", descargar)
    monkeypatch.setattr(gestor, "modelo", {"id": "m", "nombre": "M"})
    nuevo = lambda i: orq["_nuevo_prestamo"]({"id": i, "tipo": "a.py", "pid": 1})
    orq["prestamos"][:] = [nuevo("uno"), nuevo("dos")]
    asyncio.run(orq["atender_trabajos"]())
    assert hizo == ["descargar", "uno", "dos", "cargar m"]
    assert not gestor.turno.ocupado and not orq["prestamos"]


def test_el_chat_no_corre_nada_por_aqui(orq, cliente):
    """La API solo presta la tarjeta: no recibe comandos, y sin un proceso vivo que la pida no la entrega."""
    r = cliente.post("/api/tarjeta/pedir", json={"id": "x", "pid": 0, "cmd": ["calc.exe"]})
    assert r.status_code == 400 and not orq["prestamos"]
    assert "cmd" not in orq["_nuevo_prestamo"]({"id": "x", "cmd": ["calc.exe"]})
