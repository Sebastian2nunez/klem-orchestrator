"""Varios intentos en codigo (parte 40): gana el primero que pasa la prueba y, si ninguno pasa, no queda nada cambiado."""
import asyncio
import sys

import pytest

MALO, BUENO = "def doble(x):\n    return x\n", "def doble(x):\n    return x * 2\n"
PRUEBA = "import sys\nfrom cuenta import doble\nsys.exit(0 if doble(4) == 8 else 1)\n"


def respuesta(codigo):
    return f"=== ARCHIVO: cuenta.py ===\n````python\n{codigo}````\n"


@pytest.fixture()
def caso(orq, tmp_path, monkeypatch):
    import herramientas_codigo as hc
    (tmp_path / "cuenta.py").write_text(MALO, encoding="utf-8", newline="")
    (tmp_path / "test_cuenta.py").write_text(PRUEBA, encoding="utf-8")
    esp = hc.Espacio([str(tmp_path)])
    esp.maximo = 8000
    monkeypatch.setattr(esp, "carpeta_libre", lambda r: tmp_path)
    monkeypatch.setitem(orq, "carpeta_comando", lambda *a: ".")
    corridas, permisos = [], []

    def ejecutar(comando, carpeta, al_iniciar, encerrar):              # sin encierro ni terminal: solo si la prueba pasa
        import subprocess
        corridas.append(encerrar)
        r = subprocess.run([sys.executable, "-B", "test_cuenta.py"], cwd=tmp_path, capture_output=True, text=True)
        return f"[codigo {r.returncode}, 0.1 s]\n{r.stderr}"
    monkeypatch.setattr(esp, "ejecutar", ejecutar)

    class Ctx:
        chat = {"id": "", "herramientas": ["archivos", "terminal"]}
        aprueba = True
        def espacio(self): return esp
        def aviso(self, t): pass
        def automatico(self): return True
        async def pedir_permiso(self, titulo, mensaje):
            permisos.append(mensaje)
            return self.aprueba

    def correr(respuestas, pregunta=False, aprueba=True, **a):
        cola = list(respuestas)
        async def pedir(ctx, mensajes, temperatura): return cola.pop(0)
        monkeypatch.setitem(orq, "_pedir_intento", pedir)
        monkeypatch.setitem(orq, "hc_exige_permiso", lambda: pregunta)
        ctx = Ctx()
        ctx.aprueba = aprueba
        args = {"tarea": "que doble duplique", "archivos": "cuenta.py", "comprobar": "python test_cuenta.py", **a}
        return asyncio.run(orq["herramienta_varios_intentos"](ctx, args))
    return correr, tmp_path / "cuenta.py", corridas, permisos


def test_queda_el_primero_que_pasa(caso):
    correr, f, corridas, permisos = caso
    assert "intento 2" in correr([respuesta(MALO + "# otro\n"), respuesta(BUENO), respuesta(MALO)])
    assert f.read_bytes() == BUENO.encode() and corridas == [True] * 3 and not permisos


def test_si_ninguno_pasa_queda_como_estaba(caso):
    correr, f, _, _ = caso
    assert "Ninguno" in correr([respuesta(MALO + "# a\n"), "no se", respuesta(MALO + "# b\n")])
    assert f.read_bytes() == MALO.encode()


def test_no_toca_la_prueba_ni_sirve_si_ya_pasa(caso):
    correr, f, corridas, _ = caso
    assert "parte de la prueba" in correr([], archivos="test_cuenta.py") and not corridas
    f.write_text(BUENO, encoding="utf-8")
    assert "ya pasa" in correr([])


def test_sin_encierro_pregunta_antes_de_correr(caso):
    correr, f, corridas, permisos = caso
    assert "no aprobo" in correr([], pregunta=True, aprueba=False)
    assert not corridas and "mismos permisos que tu" in permisos[0]
    correr([respuesta(BUENO)], pregunta=True)
    assert corridas == [False, False] and f.read_bytes() == BUENO.encode()
