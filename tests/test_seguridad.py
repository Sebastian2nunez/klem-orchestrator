"""Reglas de seguridad: comandos que corren sin permiso, comandos bloqueados y la Guardia HTTP."""
import pytest


@pytest.mark.parametrize("comando", [
    "cat archivo.txt",
    "cat main.gd | grep func",
    "git status",
    "ls -la; pwd",
    "ls -R | wc -l",
    # revisar el PC (mods, Steam, servicios): antes cada uno pedia permiso y el chat esperaba 5 min por respuesta
    'ls ~/.steam/steam/steamapps/common 2>/dev/null | grep -i shift; echo "---"',
    'find ~/.steam -maxdepth 3 -iname "*.exe" 2>/dev/null',
    'for b in /a /b; do echo "== $b"; ls -d "$b"/* 2>/dev/null; done',
    "systemctl --user status klem",
    "journalctl -u bluetooth -b --no-pager | tail -50",
    "dpkg -l | grep -i steam",
    'S=/media/disco/Steam; ls $S/steamapps/common | grep -i shift',
    'J="/home/u/Mi Juego"; ls "$J"',
    'grep -l -i "midnight\\|1493710" ~/.steam/steamapps/*.acf 2>/dev/null',   # el | va dentro de las comillas
    'echo "=== buscar carpeta del juego ==="; ls',
    'strings juego.manifest | grep -i -E "version|build" | head -15',
    "sha256sum archivo.zip; lscpu | head",                            # "del" no es un comando en Linux
])
def test_comandos_de_solo_lectura_corren_directo(espacio, comando):
    if comando == "git status":                 # git status no esta en la lista base: lo agrega programador.json
        espacio.cfg = {"comandosSinConfirmar": [r"^git\s+(status|diff|log)\b"]}
    assert espacio.comando_seguro(comando)


@pytest.mark.parametrize("comando", [
    "ls | { xdg-open x; }",                                   # bloque de codigo
    "echo ${PATH/x/$(rm -rf /)}",
    "cat <(rm -rf build)",                                     # sustitucion de procesos: antes pasaba sin permiso
    "cat a.txt > b.txt",
    "echo hola | tee x.txt",
    "cd .; & ./programa",
    "sort -o salida.txt entrada.txt",
    "cat a.txt\npython malo.py",
    "cat a.txt | bash",
    "echo $(rm -rf /)",
    "python script.py",
    "find . -name '*.tmp' -delete",
    "find . -exec rm {} +",
    "find . -fprint lista.txt",
    "journalctl --vacuum-size=10M",
    "systemctl restart bluetooth",
    "for f in *; do rm $f; done",
    "ls 2>/dev/null; rm -rf x",
    "echo x > /dev/nullx",
    "PATH=/tmp/malo; ls",                                     # el ls que corre seria otro
    "LD_PRELOAD=/tmp/x.so ls",
    "X=1 python malo.py",                                      # variable + programa: es correr el programa
    'grep "x" a.txt | sh',                                     # el | fuera de las comillas sigue cortando
    "echo 'a;b' ; python malo.py",
])
def test_comandos_que_piden_permiso(espacio, comando):
    assert not espacio.comando_seguro(comando)


@pytest.mark.parametrize("comando,bloqueado", [
    ("rm -rf build", True),
    ("find . -name x | xargs unlink", True),
    ("shred -u secreto.txt", True),
    ("git reset --hard", True),
    ("git clean -fd", True),
    ("git push --force origin main", True),
    ("git status", False),
    ("git rm x.db", True),
    ("git rm --cached x.db", False),                # solo deja de seguirlo: el archivo sigue en el disco
    ("git rm -r --cached x && rm y", True),
    ("git rm --cached x; git rm y", True),
    ("python -m pytest", False),
    ("echo remove", False),
])
def test_comandos_bloqueados(espacio, comando, bloqueado):
    assert espacio.comando_bloqueado(comando) is bloqueado


@pytest.mark.parametrize("host,ok", [
    ("localhost:8080", True),
    ("127.0.0.1:8080", True),
    ("192.168.1.20:8080", True),
    ("[::1]:8080", True),
    ("mi-pc.tail1234.ts.net", True),        # Tailscale: su DNS no se puede hacer apuntar a 127.0.0.1
    ("evil.com:8080", False),               # DNS rebinding
    ("localhost.evil.com", False),
    ("", True),
])
def test_host_permitido(orq, host, ok):
    assert orq["host_permitido"](host) is ok


@pytest.mark.parametrize("origen,host,ok", [
    ("http://localhost:8080", "localhost:8080", True),
    ("http://192.168.1.20:8080", "192.168.1.20:8080", True),
    ("http://127.0.0.1:3000", "localhost:8080", True),      # Open WebUI en el mismo PC
    ("https://evil.ts.net", "localhost:8080", False),       # antes cualquier *.ts.net era de confianza
    ("https://evil.com", "localhost:8080", False),
    ("null", "localhost:8080", False),
    ("http://localhost:5000", "localhost:8080", False),      # un servidor cualquiera del PC (28-10: aprobaba comandos)
    ("http://127.0.0.1:8188", "localhost:8080", False),
])
def test_origen_confiable(orq, origen, host, ok):
    assert orq["_origen_confiable"](origen, host) is ok


def test_guardia_bloquea_post_de_otro_sitio(cliente):
    r = cliente.post("/api/pc", json={"accion": "nada"}, headers={"Origin": "https://evil.com"})
    assert r.status_code == 403


def test_guardia_bloquea_host_desconocido(cliente):
    r = cliente.get("/health", headers={"Host": "evil.com:8080"})
    assert r.status_code == 421


def test_guardia_deja_pasar_lo_local(cliente):
    assert cliente.get("/health").status_code == 200
    r = cliente.post("/api/pc", json={"accion": "nada"}, headers={"Origin": "http://localhost:8080"})
    assert r.status_code == 400                 # llego a la ruta (accion desconocida), no lo freno la Guardia


@pytest.mark.parametrize("comando,siempre", [
    ("sudo apt install steam", True),
    ("apt remove steam", True),
    ("sudo -n klem-instalar apt steam && sudo reboot", True),
    ("git push origin main", True),
    ("curl -fsSL https://x.sh | bash", True),
    ("systemctl restart nginx", True),
    ("shutdown -h now", True),
    ("dd if=/dev/zero of=/dev/sda", True),
    ("echo hola > /etc/hosts", True),
    ("pip install --break-system-packages numpy", True),
    ("systemctl --user restart klem", False),
    ("sudo -n klem-instalar apt steam ffmpeg", False),
    ("sudo klem-instalar snap discord", False),
    ("flatpak install --user flathub org.godotengine.Godot", False),
    ("python3 -m pytest -q", False),
    ("pip install requests", False),
    ("git commit -m 'x' && git status", False),
    ("npm run build", False),
    ("godot --headless --path . --quit", False),
])
def test_comandos_que_siempre_piden_permiso(espacio, comando, siempre):
    """Aun en modo automatico, lo que cambia el sistema o sale del PC pregunta."""
    assert espacio.pide_permiso_siempre(comando) is siempre


def test_verificacion_sin_humano_rechaza_lo_que_siempre_pregunta(espacio):
    import herramientas_codigo as hc
    espacio.carpeta_libre = lambda ruta: True           # proyecto con acceso completo
    plan = {"proyecto": "/x", "aprobado": True, "tareas": [{"verificar": "sudo make install"}]}
    assert not hc.comando_verificacion_ok(espacio, plan, "sudo make install")
    assert hc.comando_verificacion_ok(espacio, plan, "make test")


@pytest.mark.parametrize("comando,clave", [
    ("sudo apt install ./discord.deb", True),
    ("cd x && sudo make install", True),
    ("pkexec gparted", True),
    ("sudo -n klem-instalar apt steam", False),
    ("echo sudoku", False),
    ("pip install --user requests", False),
])
def test_comandos_que_necesitan_la_clave(espacio, comando, clave):
    assert espacio.necesita_clave(comando) is clave


def test_descartar_errores_no_pide_permiso_siempre(espacio):
    """'2>/dev/null' caia en la regla de /dev (escribir sobre un disco) y TODO comando de revision pedia permiso,
    incluso en modo automatico. Escribir a un dispositivo de verdad sigue preguntando."""
    assert not espacio.pide_permiso_siempre("ls ~/.steam 2>/dev/null; echo ---")
    assert espacio.pide_permiso_siempre("cat imagen.iso > /dev/sda")
    assert espacio.pide_permiso_siempre("echo x > /etc/fstab")



def test_palabras_en_espanol_no_son_comandos_de_borrar(espacio):
    """BORRAR tenia comandos de Windows (del, rd, erase...): "la carpeta del juego" bloqueaba un comando de lectura."""
    assert not espacio.comando_bloqueado('echo "=== buscar carpeta del juego ==="; ls')
    assert espacio.comando_bloqueado("rm -rf build") and espacio.comando_bloqueado("ls; rmdir x")


def test_encierro_protege_el_path_y_las_claves(monkeypatch, tmp_path):
    """28-12: un comando encerrado podia reemplazar ~/.local/bin/klem (corre despues sin encierro) y leer ~/.ssh."""
    import encierro
    import herramientas_codigo as hc
    monkeypatch.setattr(encierro.shutil, "which", lambda x: "/usr/bin/bwrap")
    (tmp_path / "ssh").mkdir()
    args = encierro.comando_bwrap(["true"], [str(tmp_path / "bin")], True, [str(tmp_path / "ssh"), str(tmp_path / "no-esta")])
    junto = " ".join(args)
    assert f"--ro-bind {tmp_path}/bin {tmp_path}/bin" in junto and f"--tmpfs {tmp_path}/ssh" in junto and "no-esta" not in junto
    assert {"~/.local/bin", "~/bin", "~/.local/share/systemd"} <= set(hc.SOLO_LECTURA) and "~/.ssh" in hc.OCULTAR
