"""Strata: la configuracion con que se abre, los datos que da y lo que se busca en este PC (sin abrir nada)."""
import json
import sys
from pathlib import Path

import strata

RAIZ = Path(__file__).resolve().parent.parent


def test_preparar_cambia_solo_lo_suyo(tmp_path):
    cfg = tmp_path / "strata-x.json"
    cfg.write_text(json.dumps({"exe": "s", "host": "0.0.0.0", "api_key": "x", "args": [
        "--model", "Qwen4.gguf", "--max-context", "32768", "--mtp", "m.gguf", "--spec", "2", "--kv-grow", "--vram-reserve-mib", "1536"]}))
    m = {"config": str(cfg), "strataArgs": {"--vram-reserve-mib": 512}}
    sc = strata.preparar(m, 65536, "q8_0", -1, tmp_path / "en-uso.json")
    a = sc["args"]
    assert strata.valor(a, "--max-context") == "65536" and strata.valor(a, "--kv") == "int8"
    assert strata.valor(a, "--vram-reserve-mib") == "512" and strata.valor(a, "--mtp") == "m.gguf" and "--kv-grow" in a
    assert "host" not in sc and "api_key" not in sc                       # nunca a la red; la clave va en el entorno
    sin = strata.preparar(m, 65536, "q8_0", -1, tmp_path / "en-uso.json", mtp=False)["args"]
    assert "--mtp" not in sin and "--spec" not in sin and "--kv-grow" in sin


def test_archivos_para_la_ram(tmp_path):
    for n in ("a-00001-of-00002.gguf", "a-00002-of-00002.gguf", "mtp.gguf"):
        (tmp_path / n).write_bytes(b"x")
    cfg = tmp_path / "strata-x.json"
    cfg.write_text(json.dumps({"args": ["--model", str(tmp_path / "a-00001-of-00002.gguf"), "--mtp", str(tmp_path / "mtp.gguf"), "--spec", "2"]}))
    assert [f.name for f in strata.archivos({"config": str(cfg)})] == ["a-00001-of-00002.gguf", "a-00002-of-00002.gguf", "mtp.gguf"]


def test_ram_no_se_cae_con_un_modelo_de_strata(orq, tmp_path):
    cfg = tmp_path / "strata-x.json"
    cfg.write_text('{"args": ["--model", "no-existe.gguf"]}')
    m = {"id": "s", "motor": "strata", "config": str(cfg)}
    assert orq["ram_de"](m) == (0, 0) and orq["expertos_en_ram"](m)


def test_velocidad_con_y_sin_timings():
    assert strata.velocidad({"timings": {"prompt_per_second": 500, "predicted_per_second": 90}}, 1) == (500, 90)
    assert strata.velocidad({"timings": {"generated": 50, "decode_ms": 500}}, 1)[1] == 100
    assert strata.velocidad({"usage": {"completion_tokens": 40}}, 2)[1] == 20


def test_partir_linea_de_windows():
    assert strata.partir(r'"C:\Mis cosas\python.exe" C:\s\serve\server.py --config "C:\a b\x.json"') == [
        r"C:\Mis cosas\python.exe", r"C:\s\serve\server.py", "--config", r"C:\a b\x.json"]


def test_dice_que_falta(tmp_path):
    cfg = tmp_path / "strata-x.json"
    cfg.write_text('{"args": []}')
    assert "configuracion" in strata.problema({"config": str(tmp_path / "no.json")})
    assert "servidor" in strata.problema({"config": str(cfg), "python": sys.executable, "servidor": str(tmp_path / "serve" / "server.py")})
