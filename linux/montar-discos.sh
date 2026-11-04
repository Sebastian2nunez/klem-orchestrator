#!/usr/bin/env bash
# Ayuda a montar el disco de datos (modelos, voces, medios: la carpeta IA) para que quede montado siempre al arrancar.
# NO cambia nada: muestra las particiones de datos y la linea que tendrias que agregar a /etc/fstab.
set -euo pipefail

echo "Particiones de datos encontradas (NTFS, exFAT, ext4 que no son del sistema):"
lsblk -Pno NAME,FSTYPE,SIZE,LABEL,UUID,MOUNTPOINT | while read -r linea; do
  eval "$linea"                                   # NAME="..." FSTYPE="..." ... (lsblk -P ya los entrega entre comillas)
  case "$FSTYPE" in ntfs|ntfs3|exfat|ext4) ;; *) continue ;; esac
  case "$MOUNTPOINT" in /|/boot*) continue ;; esac
  printf "  /dev/%-10s %-6s %8s  %-16s UUID=%s  %s\n" "$NAME" "$FSTYPE" "$SIZE" "$LABEL" "$UUID" \
    "${MOUNTPOINT:+(montada en $MOUNTPOINT)}"
done
echo
cat <<FIN
Para montarla siempre en /mnt/d (cambia el UUID por el de tu particion):

  NTFS:  UUID=XXXXXXXXXXXXXXXX  /mnt/d  ntfs3  uid=$(id -u),gid=$(id -g),windows_names,nofail,noatime  0 0
  ext4:  UUID=xxxxxxxx-xxxx-...  /mnt/d  ext4   defaults,nofail,noatime  0 2

Agregala a /etc/fstab con:   echo 'LA_LINEA' | sudo tee -a /etc/fstab
y luego:                     sudo mkdir -p /mnt/d && sudo systemctl daemon-reload && sudo mount -a && ls /mnt/d

nofail: si el disco falla o no esta, el PC arranca igual. El orquestador busca la carpeta IA en /mnt/d
(cambia KLEM_DISCOS en ~/.config/klem/entorno si la montas en otro lado).

Consejos:
  - Los modelos (.gguf) se leen bien desde NTFS. Si el disco ya no lo compartes con otro sistema, formatearlo a ext4
    es mas rapido (borra todo: copia antes lo que quieras guardar).
  - Lo que se escribe mucho conviene en ext4 (tu carpeta personal): en orquestador.json
    "kvDir": "/home/$(whoami)/ia/kv-cache"  (cache de conversaciones).
  - Los venvs de Python van en ~/ia/venvs (los crea linux/instalar-multimedia.sh).
FIN
