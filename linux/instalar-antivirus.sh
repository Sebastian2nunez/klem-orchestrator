#!/usr/bin/env bash
# Instala ClamAV para que Klem escanee lo que descarga. clamav-freshclam mantiene las firmas al dia.
# Uso: sudo bash linux/instalar-antivirus.sh
set -e
apt-get update
apt-get install -y clamav clamav-freshclam
systemctl enable --now clamav-freshclam
echo "Esperando la primera descarga de firmas..."
for i in $(seq 90); do
  ls /var/lib/clamav/*.c?d >/dev/null 2>&1 && break
  sleep 2
done
ls -la /var/lib/clamav/
clamscan --version
