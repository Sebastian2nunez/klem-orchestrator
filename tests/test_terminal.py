"""El comando klem: parser e integracion con la shell (sin orquestador corriendo)."""
import klem


def test_parser_subcomandos():
    p = klem.armar_parser()
    a = p.parse_args(["ask", "-r", "hola", "mundo"])
    assert a.fn is klem.cmd_ask and a.rapido and a.pregunta == ["hola", "mundo"]
    a = p.parse_args(["servicio", "comfyui", "on"])
    assert a.fn is klem.cmd_servicio and a.nombre == "comfyui"
    a = p.parse_args(["chat", "-u"])
    assert a.ultimo
    a = p.parse_args(["errores", "-n", "10"])
    assert a.fn is klem.cmd_errores and a.n == 10


def test_shell_bash_y_zsh(capsys):
    klem.main(["shell", "bash"])
    salida = capsys.readouterr().out
    assert "bind -x" in salida and "klem cmd --solo" in salida and "fc -ln" not in salida   # nunca re-ejecuta
    klem.main(["shell", "zsh"])
    assert "bindkey '^G'" in capsys.readouterr().out


def test_sin_orquestador_da_mensaje_claro(monkeypatch, capsys):
    import cliente
    monkeypatch.setattr(klem, "Cliente", lambda: cliente.Cliente("http://127.0.0.1:9", timeout=1))   # puerto sin nadie
    assert klem.main(["estado"]) == 2
    assert "klem iniciar" in capsys.readouterr().err


def test_carpeta_de_trabajo_imposible_no_rompe_los_comandos(monkeypatch, tmp_path):
    import herramientas_codigo as hc
    monkeypatch.setattr(hc, "config", lambda: {"carpetas": ["/carpeta-que-no-se-puede-crear/x"]})
    monkeypatch.setitem(hc.DEFECTO, "carpetas", [str(tmp_path / "Proyectos")])
    e = hc.Espacio()
    assert e.raices == [(tmp_path / "Proyectos").resolve()]


def test_errores_ultimas_lineas(tmp_path, monkeypatch, capsys):
    log = tmp_path / "errores.log"
    log.write_text("\n".join(f"linea {i}" for i in range(50)) + "\n")
    monkeypatch.setattr(klem, "LOG_ERRORES", log)
    assert klem.main(["errores", "-n", "5"]) == 0
    salida = capsys.readouterr().out.splitlines()
    assert salida[-1] == "linea 49"
    assert sum(1 for l in salida if l.startswith("linea ")) == 5


def test_errores_defecto_30(tmp_path, monkeypatch, capsys):
    log = tmp_path / "errores.log"
    log.write_text("\n".join(f"l{i}" for i in range(50)))
    monkeypatch.setattr(klem, "LOG_ERRORES", log)
    assert klem.main(["errores"]) == 0
    salida = capsys.readouterr().out.splitlines()
    assert sum(1 for l in salida if l.startswith("l")) == 30


def test_errores_sin_archivo(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(klem, "LOG_ERRORES", tmp_path / "no-existe.log")
    assert klem.main(["errores"]) == 0
    assert "sin errores" in capsys.readouterr().out
