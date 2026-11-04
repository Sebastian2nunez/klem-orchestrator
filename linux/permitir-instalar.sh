#!/usr/bin/env bash
# Deja que la IA instale programas sin pedirte la contrasena, SOLO a traves de klem-instalar (apt, snap, flatpak).
# Copia linux/klem-instalar a /usr/local/sbin (de root, nadie mas lo puede cambiar) y agrega una regla en
# /etc/sudoers.d/klem-instalar que permite "sudo klem-instalar" sin contrasena a tu usuario. Nada mas queda sin clave.
# Uso:  sudo bash linux/permitir-instalar.sh            (activar)
#       sudo bash linux/permitir-instalar.sh --quitar   (deshacer)
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Correlo con sudo:  sudo bash $0 ${1:-}"; exit 1; }
USUARIO="${SUDO_USER:-}"
[ -n "$USUARIO" ] && [ "$USUARIO" != root ] || { echo "Correlo con sudo desde tu usuario (no como root directo)."; exit 1; }
REGLA=/etc/sudoers.d/klem-instalar
EXE=/usr/local/sbin/klem-instalar

if [ "${1:-}" = "--quitar" ]; then
  rm -f "$REGLA" "$EXE"
  echo "Listo: la IA ya no puede instalar sin tu contrasena."
  exit 0
fi

AQUI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
install -o root -g root -m 755 "$AQUI/klem-instalar" "$EXE"
TMP="$(mktemp)"
echo "$USUARIO ALL=(root) NOPASSWD: $EXE" > "$TMP"
visudo -cf "$TMP" >/dev/null || { rm -f "$TMP"; echo "La regla de sudo salio invalida: no cambie nada."; exit 1; }
install -o root -g root -m 440 "$TMP" "$REGLA"
rm -f "$TMP"
echo "Listo: $USUARIO puede correr  sudo -n klem-instalar apt|snap|snap-clasico|flatpak PAQUETE  sin contrasena."
echo "Registro de lo que se instala: /var/log/klem-instalar.log   Para deshacer: sudo bash $0 --quitar"
