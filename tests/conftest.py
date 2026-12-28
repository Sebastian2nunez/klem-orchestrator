"""Carga el orquestador UNA vez (sin arrancar el servidor) y lo comparte con las pruebas.

Las partes se ejecutan en un solo espacio de nombres (ver orquestador/orquestador.py): 'orq' es ese diccionario,
asi que orq["comando_llama"], orq["app"], etc. son lo mismo que usa el servidor."""
import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

# Las pruebas nunca tocan el escritorio: sin esto, una prueba de "sudo" le abrio una terminal real al usuario.
for _v in ("DISPLAY", "WAYLAND_DISPLAY"):
    os.environ.pop(_v, None)
os.environ["KLEM_SIN_ESCRITORIO"] = "1"

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "orquestador"))
sys.path.insert(0, str(RAIZ / "terminal"))


# Estas abren su propio encierro o un navegador: dentro del encierro de los comandos no pueden correr, sin que nada este
# roto. Una IA que trabaja en la copia corre las demas; motor/copia_klem.py aplicar corre todas afuera antes de aplicar.
NECESITAN_SALIR_DEL_ENCIERRO = {
    "test_modo_automatico", "test_mirar_web_no_llega_al_pc", "test_encierro_sin_red_de_verdad", "test_calcular_de_punta_a_punta",
    "test_respaldo_se_prueba_sin_tocar_nada", "test_restaurar_guarda_lo_que_habia_y_aparta_el_wal", "test_kill_encerrado_no_pide_permiso"}


def _dentro_del_encierro() -> bool:
    if not shutil.which("bwrap"):
        return False
    r = subprocess.run(["bwrap", "--unshare-user", "--ro-bind", "/", "/", "true"], capture_output=True, text=True)
    return r.returncode != 0 and "uid map" in r.stderr


# Prueban piezas que solo existen en Linux: el encierro (Landlock, bwrap), systemd, bash, /proc...
SOLO_LINUX = {"test_descargas_seguras.py", "test_seguridad.py"}          # las reglas de Windows: test_seguridad_windows.py
SOLO_LINUX_PRUEBAS = {
    "test_modo_automatico", "test_escritorio_escribir_por_tramos_y_sin_enter", "test_escritorio_enter_pide_permiso",
    "test_detener_el_chat_corta_el_comando", "test_comando_sin_aprobacion_corre_encerrado", "test_pistas_de_juegos_y_noche",
    "test_respaldo_se_prueba_sin_tocar_nada", "test_restaurar_guarda_lo_que_habia_y_aparta_el_wal",
    "test_comparador_abre_ventana_aunque_el_servicio_no_vea_el_escritorio",
    "test_terminal_de_sudo_abre_aunque_el_servicio_no_vea_el_escritorio", "test_ruta_os_del_motor",
    "test_ruta_os_traduce_rutas_con_letra_de_disco", "test_carpeta_ia_usa_config_seccion_linux_y_defecto",
    "test_modo_juego_automatico_detecta_juegos_de_steam", "test_pista_de_linux",
    # crean un archivo disperso de 6 GB, que en Windows se escribe entero (2 minutos)
    "test_limpieza_solo_lo_que_se_puede_bajar", "test_no_borra_si_cambio_mientras_esperaba",
    "test_carpeta_de_trabajo_imposible_no_rompe_los_comandos"}


def pytest_collection_modifyitems(items):
    if os.name == "nt":
        saltar = pytest.mark.skip(reason="solo Linux")
        for item in items:
            if item.path.name in SOLO_LINUX or item.originalname in SOLO_LINUX_PRUEBAS:
                item.add_marker(saltar)
    if _dentro_del_encierro():
        saltar = pytest.mark.skip(reason="dentro del encierro no puede correr; aplicar la corre afuera")
        for item in items:
            if item.name in NECESITAN_SALIR_DEL_ENCIERRO:
                item.add_marker(saltar)


@pytest.fixture(scope="session")
def orq():
    copia = runpy.run_path(str(RAIZ / "orquestador" / "orquestador.py"), run_name="prueba")
    # run_path devuelve una COPIA de los globales: para que monkeypatch llegue a las funciones se usa el original
    return copia["leer_config"].__globals__


@pytest.fixture(autouse=True)
def _sin_tocar_registros_reales(request, tmp_path, monkeypatch):
    """28-10: las pruebas del proxy escribian en orquestador/registros/pedidos.jsonl de verdad (filas con modelo "M" en
    el panel). Todo lo que se registra va a una carpeta temporal."""
    if "orq" in request.fixturenames:
        orq = request.getfixturevalue("orq")
        monkeypatch.setitem(orq, "TRAZAS", tmp_path / "pedidos.jsonl")
        monkeypatch.setitem(orq, "LOGDIR", tmp_path)
        monkeypatch.setitem(orq, "VIDEOS_LOG", tmp_path / "videos.jsonl")


@pytest.fixture()
def cliente(orq, tmp_path, monkeypatch):
    """Cliente HTTP contra la app (sin lifespan: no inicia modelos ni servicios) con la base de chats en tmp."""
    from fastapi.testclient import TestClient
    monkeypatch.setitem(orq, "CHAT_DB", tmp_path / "chats.sqlite3")
    return TestClient(orq["app"], base_url="http://localhost:8080")


@pytest.fixture()
def espacio():
    """Un Espacio de herramientas_codigo sin leer programador.json (solo para probar las reglas de comandos)."""
    import herramientas_codigo as hc
    e = hc.Espacio.__new__(hc.Espacio)
    e.cfg = {}
    e.raices = []
    return e
