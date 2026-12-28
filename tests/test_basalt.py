"""Basalt: la copia de su configuracion con que lo abre Klem y como se lo encuentra (sin abrir nada)."""
import json

import basalt
import strata


def _modelo(tmp_path, **entrada):
    (tmp_path / "models").mkdir(exist_ok=True)
    (tmp_path / "models" / "q.basalt").write_bytes(b"x")
    exe = tmp_path / "bin" / "basalt"
    exe.parent.mkdir(exist_ok=True)
    exe.write_bytes(b"x")
    cfg = {"version": 2, "models": [{"model": "models/q.basalt", "alias": "q", "kv": "nvfp4", "max-context": 262144, **entrada}],
           "engine": {"vram-reserve-mib": 1024, "idle-unload": 60}, "server": {"port": 8080, "host": "0.0.0.0", "open": True, "temperature": 0.6}}
    copia = tmp_path / "copia.json"
    copia.write_text(json.dumps(basalt.copia_de(cfg, cfg["models"][0], tmp_path)), encoding="utf-8")
    return {"id": "b", "motor": "basalt", "config": str(copia), "servidor": str(exe)}


def test_comentarios(tmp_path):
    f = tmp_path / "c.json"
    f.write_text('{ // nota\n "models": [{"model": "a//b.basalt"}] // fin\n}', encoding="utf-8")
    assert basalt.leer(f)["models"][0]["model"] == "a//b.basalt"


def test_preparar_respeta_lo_del_dueno(tmp_path):
    m = {**_modelo(tmp_path, vision="cpu"), "strataArgs": {"vram-reserve-mib": 512}}
    sc = strata.preparar(m, 262144, "q4_0", -1, tmp_path / "x.json")
    e = sc["models"][0]
    assert e["max-context"] == 262144 and e["kv"] == "nvfp4" and e["vram-reserve-mib"] == 512 and "spec" not in e
    assert sc["server"] == {"temperature": 0.6, "host": "127.0.0.1"} and "idle-unload" not in sc["engine"]      # nunca a la red
    assert "reasoning-budget-tokens" not in e
    assert strata.preparar(m, 262144, "q8_0", -1, tmp_path / "x.json")["models"][0]["kv"] == "int8"
    assert strata.preparar(m, 262144, "q4_0", -1, tmp_path / "x.json", mtp=False)["models"][0]["spec"] == 0
    args, cwd = strata.comando(m, tmp_path / "x.json", 8081, "clave")
    assert args[1:] == ["serve", "--config", str(tmp_path / "x.json"), "--port", "8081", "--api-key", "clave"] and cwd == str(tmp_path)
    assert [f.name for f in strata.archivos(m)] == ["q.basalt"] and strata.problema(m) == ""


def test_prender_el_borrador_que_estaba_apagado(tmp_path):
    m = _modelo(tmp_path, spec=0)
    assert "spec" not in strata.preparar(m, 8192, "q4_0", -1, tmp_path / "x.json", mtp=True)["models"][0]


def test_vision(tmp_path):
    assert not strata.ve(_modelo(tmp_path)) and not strata.ve({"motor": "strata"})
    m = _modelo(tmp_path, vision="dynamic")
    assert strata.ve(m) and strata.sin_vision(m, {}) == {"vision": "off"} and strata.sin_vision(m, {"vision": True}) == {}


def test_lo_encuentra_abierto(tmp_path):
    m = _modelo(tmp_path)
    (tmp_path / "basalt_config.json").write_text('{"models": [{"model": "models/q.basalt"}]}', encoding="utf-8")
    lineas = [(7, [m["servidor"], "serve", "--config", "basalt_config.json"], m["servidor"]), (8, [m["servidor"], "doctor"], m["servidor"]),
              (9, ["python", "otro.py"], "")]
    vistos = basalt.corriendo(lineas)
    assert [(x["pid"], x["config"]) for x in vistos] == [(7, str(tmp_path / "basalt_config.json"))]


def test_elige_la_version_mas_nueva(tmp_path, monkeypatch):
    monkeypatch.setattr(basalt.Path, "home", lambda: tmp_path)
    monkeypatch.delenv("ORQ_BASALT_DIR", raising=False)
    for v in ("0.8.0", "0.10.0"):
        d = tmp_path / f"basalt-v{v}-windows-x64"
        (d / "bin").mkdir(parents=True)
        (d / "bin" / ("basalt.exe" if basalt.p.WINDOWS else "basalt")).write_bytes(b"x")
        (d / "basalt_config.json").write_text('{"models": [{"model": "q.basalt"}]}', encoding="utf-8")
    assert "0.10.0" in basalt.instalados()[0]["servidor"]


def test_avisa_si_lee_del_disco():
    assert "2,311 expertos" in basalt.en_disco("x\n[server] 2,311 experts on SSD (3.8 GiB) · free 2.8 GiB RAM\n") and not basalt.en_disco("nada")
