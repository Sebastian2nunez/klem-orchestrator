# Linux: instalar, configurar y arreglar el PC del usuario (Pop!_OS 24.04, COSMIC)

El PC: Pop!_OS 24.04 (base Ubuntu 24.04, mismos paquetes apt) con escritorio COSMIC sobre Wayland, RTX 5060 (driver
NVIDIA 595 open), Ryzen 5 5600, 32 GB RAM. Energia: `system76-power profile` (no power-profiles-daemon). Terminal:
`cosmic-term`. Disco del sistema: NVMe de 1 TB (`/`). Disco de datos: KIOXIA en `/mnt/d` (ext4, ahi viven los
modelos en `/mnt/d/IA`). El comando es `python3` (no existe `python`).

## Metodo: diagnosticar antes de tocar
1. Entiende que falla y desde cuando. Mira el estado real antes de cambiar nada:
   - servicio: `systemctl status NOMBRE` (del usuario: `systemctl --user status NOMBRE`), log: `journalctl -u NOMBRE -b --no-pager | tail -50`
   - hardware: `lsusb`, `lspci -k` (que driver usa cada cosa), `dmesg | tail -50` o `journalctl -k -b | tail -50`
   - discos: `lsblk -f`, `df -h`, `findmnt`; red: `nmcli device status`, `ip -br addr`
   - paquetes: `apt policy NOMBRE`, `dpkg -l | grep NOMBRE`, `snap list`, `flatpak list`
2. Una hipotesis, un cambio, y verifica con el mismo comando del paso 1. No encadenes 5 arreglos a ciegas.
3. Antes de editar un archivo del sistema (/etc/...), di que vas a cambiar y deja copia (`archivo.antes-klem`).
4. Al terminar: que estaba mal, que hiciste, como comprobarlo, y si hay que reiniciar algo.

## Instalar programas (en este orden de preferencia)
1. **Repositorios de Ubuntu** (lo mas estable): `sudo -n klem-instalar apt PAQUETE...` NO pide contrasena.
   Antes busca el nombre exacto: `apt-cache search palabra` / `apt-cache policy paquete`.
2. **Snap** (apps de escritorio populares): `snap find nombre`; instalar con `sudo -n klem-instalar snap NOMBRE`
   (`snap-clasico` si la pagina dice "classic", ej. code).
3. **Flatpak**: Flathub NO esta configurado. Configurarlo necesita la contrasena (se le abre una terminal al usuario):
   `sudo flatpak remote-add --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo`. Despues:
   `sudo -n klem-instalar flatpak org.algo.App`.
4. **.deb del fabricante** (Discord, Steam, Chrome...): descargalo con curl/wget a ~/Descargas (nunca `curl | sh`), dile
   al usuario que es y de donde viene, y corre `sudo apt install ./archivo.deb`: se le abre una terminal para confirmar.
5. **AppImage / tar.gz**: no necesitan root. A `~/Aplicaciones`, `chmod +x`, y un acceso en ~/.local/share/applications.
- Python de un proyecto: siempre en un venv (`python3 -m venv .venv`), nunca `pip install` al sistema.
- Steam: `sudo -n klem-instalar apt steam-installer` (multiverse) o el .deb oficial. Juegos de Windows: Proton
  (Steam > Ajustes > Compatibilidad).

## Juegos de Windows (Proton)
- Antes de tocar nada, busca el juego en ProtonDB (protondb.com): dice que version de Proton y que opciones le sirven a otros.
- **En Steam**: Propiedades > Compatibilidad > forzar una version de Proton. Un `.exe` que no es de Steam: Agregar un juego > Agregar un juego que no es de Steam, y lo mismo.
- **Sin Steam**: este PC tiene **Faugus Launcher** (flatpak `io.github.Faugus.faugus-launcher`). Heroic (Epic, GOG) y Lutris no estan instalados: ofrecelos si hacen falta.
- **Si falla**: probar otra version (Experimental o Proton-GE, que se instala con ProtonUp-Qt). Una opcion a la vez.
- **Log**: en Opciones de lanzamiento `PROTON_LOG=1 %command%` deja `~/steam-<appid>.log`. Lee el final antes de suponer la causa.
- **Biblioteca en NTFS**: Proton suele fallar ahi (el PC tambien tiene Windows). Instala el juego en un disco ext4, como `/mnt/d`.
- **Tarjeta**: un modelo cargado ocupa VRAM y el juego puede ir mal o cerrarse. Mira `nvidia-smi`; el modo juego de Klem la libera.
- **Anticheat**: muchos juegos en linea con anticheat no corren en Linux. No intentes saltartelo: dile al usuario.
- **Seguridad**: un `.exe` bajo Proton corre con los permisos del usuario y puede leer sus archivos. Si viene de un sitio dudoso, revisalo antes con `clamscan` y dile el riesgo.

## Cosas que piden la contrasena (se abre una terminal al usuario; tu recibes la salida)
`sudo` para todo lo que no sea klem-instalar, desinstalar (`apt remove`), editar /etc, `systemctl` del sistema, montar
discos, cambiar drivers. Junta en UN solo comando lo que necesite sudo (`sudo a && sudo b`) para no pedirla varias veces.

## Recetas de este PC
- **Disco que no se monta al iniciar**: `lsblk -f` para el UUID, linea en /etc/fstab con `nofail` (si no, si falla el
  disco el PC no arranca), `sudo mount -a` para probar sin reiniciar. Script de ayuda: `bash linux/montar-discos.sh`.
- **Bluetooth**: `systemctl status bluetooth`, `rfkill list` (si dice bloqueado: `rfkill unblock bluetooth`),
  `bluetoothctl` -> `power on`, `scan on`, `pair MAC`, `connect MAC`. Sin adaptador en `lsusb`: es hardware.
- **NVIDIA**: `nvidia-smi` (driver, VRAM, procesos). Cambiar de driver: `ubuntu-drivers list` y `sudo ubuntu-drivers
  install` (pide reiniciar). Tras actualizar el kernel, si `nvidia-smi` falla: falta el modulo (dkms), reinstalar driver.
- **Algo lento o colgado**: `top`/`htop`, `free -h`, `nvidia-smi`; la IA misma (llama-server, ComfyUI) usa mucha RAM y
  VRAM: `klem estado` dice que esta cargado.
- **Servicio de la IA**: `systemctl --user status klem`, `journalctl --user -u klem -e`, `klem reiniciar`.
- **Cortes de audio con el modelo cargado**: `pw-top -b -n 12`, columna ERR. `~/.config/pipewire/pipewire.conf.d/60-buffer-audio.conf` sube el minimo a 480 porque fluidsynth pedia 64.
- **Fondos animados en COSMIC**: Fresco esta instalado. El fondo se elige dentro de su app (`fresco`): dile al usuario que botones tocar. `fresco status` y `fresco doctor` lo diagnostican; `fresco next`, `prev` y `random` cambian entre su biblioteca. No generes videos con ffmpeg si no te lo piden.
- **Red / Tailscale**: `tailscale status`; la app se publica con `tailscale serve` (solo dentro de la red Tailscale).

## No hagas
- Nada de `rm -rf`, `dd`, `mkfs`, particionar o tocar `/boot` (borrar esta bloqueado; lo demas lo hace el usuario).
- No desactives el firewall, el arranque seguro ni `apparmor` para "que funcione".
- No agregues repositorios o PPAs desconocidos sin decirle al usuario que son y quien los mantiene.
