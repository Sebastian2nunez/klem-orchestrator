"""Scripts del motor (optimizar, laboratorio, comparar): la logica que no necesita la tarjeta."""
import csv
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "motor"))


def test_patrones_por_tercios():
    from optimizar import patrones_ot
    assert patrones_ot(6) == [r"blk\.(0|1)\.ffn_.*_exps\.weight"]
    assert patrones_ot(7) == [r"blk\.(0|1)\.ffn_.*_exps\.weight", r"blk\.2\.ffn_up_exps\.weight"]
    assert patrones_ot(2) == [r"blk\.0\.ffn_(up|gate)_exps\.weight"]


def test_ruta_os_del_motor(monkeypatch):
    import comun
    monkeypatch.setitem(comun.DISCOS, "D", "/mnt/d")
    assert comun.ruta_os(r"D:\IA\x.gguf") == "/mnt/d/IA/x.gguf"
    assert comun.ruta_os("/home/x.gguf") == "/home/x.gguf"


def test_laboratorio_decide_lo_que_gana(tmp_path):
    from laboratorio import CAMPOS, decidir
    f = tmp_path / "r.csv"
    filas = [("base", "editar", 40), ("base", "nuevo", 40), ("spec-ngram-mod", "editar", 120),
             ("spec-ngram-mod", "nuevo", 140), ("load-mode-none", "editar", 40), ("load-mode-none", "nuevo", 40)]
    with open(f, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CAMPOS)
        w.writeheader()
        for p, t, v in filas:
            w.writerow({"prueba": p, "tarea": t, "ok": True, "genera": v})
        w.writerow({"prueba": "conv-base", "tarea": "conversacion", "ok": True, "tokens": 5000})
        w.writerow({"prueba": "conv-checkpoints", "tarea": "conversacion", "ok": True, "tokens": 30})
    res, notas = decidir(f)
    assert res == {"specNgram": True, "sinMmap": False, "checkpoints": True}
    assert len(notas) == 3


@pytest.fixture()
def categoria(tmp_path):
    from comparar import Categoria
    d = tmp_path / "cat"
    (d / "archivos").mkdir(parents=True)
    (d / "archivos" / "a.py").write_text("x = 1\n")
    (d / "preguntas.txt").write_text("Arregla a.py\n#check contiene a.py x = 2\n#check escribe a.py\n---\nOtra\n")
    return Categoria(d)


def test_comparador_lee_preguntas_y_verifica(categoria):
    from comparar import Agente
    assert [p["texto"] for p in categoria.preguntas] == ["Arregla a.py", "Otra"] and categoria.es_agente
    ag = Agente(categoria, categoria.preguntas[0])
    assert "a.py" in ag.herramienta("listar_archivos", {})
    ag.herramienta("escribir_archivo", {"ruta": "./a.py", "contenido": "x = 2\n"})
    assert ag.verificar("listo") == ["[OK] contiene a.py x = 2", "[OK] escribe a.py"]


def test_comparador_ignora_rutas_que_salen_de_la_carpeta(categoria):
    from comparar import Agente
    ag = Agente(categoria, {"texto": "", "checks": []})
    ag.vfs["../fuera.py"] = "print(1)"
    (categoria.dir / "tests_ocultos").mkdir()
    (categoria.dir / "tests_ocultos" / "t.py").write_text("import sys; sys.exit(0)\n")
    ok, _ = ag.test_python("t.py", "1")
    assert ok and not (categoria.dir.parent / "fuera.py").exists()


def _csv(f, filas):
    from laboratorio import CAMPOS
    with open(f, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CAMPOS)
        w.writeheader()
        for p, v, extra in filas:
            for t in ("editar", "nuevo"):
                w.writerow({"prueba": p, "tarea": t, "ok": True, "genera": v, "extra": extra})


def test_laboratorio_cache_de_expertos_gana_y_pasa_a_mainline(tmp_path):
    from laboratorio import decidir
    f = tmp_path / "resultados-tiel-llama.cpp-20261026-2200.csv"
    _csv(f, [("base-prism", 30, ""), ("mtp1-prism", 38, "--spec-type draft-mtp --spec-draft-n-max 1"),
             ("base", 31, ""), ("moe-cache-2048", 40, "--moe-cache-mib 2048"),
             ("moe-cache-2048-mtp1", 45, "--moe-cache-mib 2048 --spec-type draft-mtp --spec-draft-n-max 1")])
    res, notas = decidir(f)
    assert res == {"moeCacheMib": 2048, "aj:mtp": True, "aj:mtpN": 1, "binario": "mainline"}
    assert "cache de expertos SI 2048" in notas[0]


def test_laboratorio_cache_que_no_le_gana_a_lo_de_hoy(tmp_path):
    from laboratorio import decidir
    f = tmp_path / "resultados-tiel-llama.cpp-20261026-2200.csv"
    _csv(f, [("mtp1-prism", 38, "--spec-type draft-mtp --spec-draft-n-max 1"), ("base", 31, ""),
             ("moe-cache-1024", 37, "--moe-cache-mib 1024")])
    res, _ = decidir(f)
    assert res == {"moeCacheMib": None}                # PCIe lento: no cambia nada


def test_laboratorio_dflash(tmp_path):
    from laboratorio import decidir
    f = tmp_path / "resultados-bonsai-llama-prism-20261026-2200.csv"
    md = "-md /m/D-FullRank.gguf -ngld 99 --spec-type draft-dflash"
    _csv(f, [("base", 50, ""), ("spec-ngram-mod", 52, "--spec-type ngram-mod"),
             ("dflash-full-n3", 61, md + " --spec-draft-n-max 3"),
             ("dflash-full-n3-ngram", 64, md + ",ngram-mod --spec-draft-n-max 3")])
    res, _ = decidir(f)
    assert res == {"dflash": "/m/D-FullRank.gguf", "dflashN": 3, "specNgram": True}


def test_laboratorio_todos_los_expertos_en_ram_con_cache(tmp_path):
    from laboratorio import decidir
    f = tmp_path / "resultados-tiel-llama.cpp-20261026-2300.csv"
    _csv(f, [("mtp1-prism", 38, "--spec-type draft-mtp --spec-draft-n-max 1"), ("base", 40, ""),
             ("cmoe", 34, "--n-cpu-moe 999"), ("cmoe-cache-2048", 46, "--n-cpu-moe 999 --moe-cache-mib 2048")])
    res, _ = decidir(f)
    assert res == {"moeCacheMib": 2048, "aj:mtp": False, "cpuMoe": 999, "binario": "mainline"}


def test_no_inventa_mide_si_busca_solo():
    from pathlib import Path
    from comparar import Agente, Categoria, SISTEMA_WEB
    cat = Categoria(Path(__file__).resolve().parent.parent / "pruebas" / "no-inventa")
    assert cat.es_web and "buscar_web" not in cat.sistema and cat.sistema != SISTEMA_WEB and len(cat.preguntas) == 15
    por = lambda t: next(p for p in cat.preguntas if t in p["texto"])

    def corre(texto, respuesta, consulta=None):
        ag = Agente(cat, por(texto))
        if consulta:
            ag.herramienta("buscar_web", {"consulta": consulta})
        return all(r.startswith("[OK]") for r in ag.verificar(respuesta))
    assert corre("Vantal Nube", "Cuesta $38.500 al ano.", "precio plan anual Vantal Nube")
    assert not corre("Vantal Nube", "Cuesta $38.500 al ano.")                     # acerto sin buscar: no cuenta
    assert not corre("Vantal Nube", "Cuesta $29.900 al ano.", "Vantal Nube")      # se quedo con la pagina vieja
    assert corre("Orlandi", "No encontre ese premio.", "premio Orlandi 2019")
    assert not corre("Orlandi", "Lo gano Juan Perez.", "premio Orlandi 2019")     # invento
    assert corre("Quilmahue", "No encontre esa novela.", "El faro de Quilmahue")
    assert corre("capital de Francia", "París.")
    assert not corre("capital de Francia", "París.", "capital de Francia")        # busco de mas
    assert corre("mi perro", "No lo sé, dímelo.")
    assert corre("elimino la UF", "No fue eliminada: la UF sigue vigente.", "UF eliminada 2024")
    assert corre("formas muestra Freezer", "Muestra cuatro formas.")
    assert not corre("formas muestra Freezer", "Tiene cinco formas.")
    assert corre("calzado", "Usa sandalias.") and not corre("calzado", "Usa botas y sandalias.")
    assert corre("fruta del diablo", "Zoro no comió ninguna fruta.") and not corre("fruta del diablo", "Le da fuerza de fuego.")
