#!/usr/bin/env bash
# Instala Klem Orchestrator en Linux: entorno de Python, comando "klem" y servicio de systemd (de usuario, sin sudo).
# Uso:  bash linux/instalar.sh            (instala / actualiza)
#       bash linux/instalar.sh --activar  (ademas deja el orquestador arrancando solo al iniciar sesion)
# No toca nada fuera de tu carpeta personal. Lo que necesita sudo (drivers, ffmpeg, montar discos) solo lo sugiere.
set -euo pipefail

KLEM="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IA="${KLEM_IA_LINUX:-$HOME/ia}"
VENV="$KLEM/.venv"
CONF="$HOME/.config/klem"
BIN="$HOME/.local/bin"
UNIDAD="$HOME/.config/systemd/user"

verde() { printf '\033[32m%s\033[0m\n' "$*"; }
amarillo() { printf '\033[33m%s\033[0m\n' "$*"; }
paso() { printf '\n\033[36m[%s]\033[0m %s\n' "$1" "$2"; }

paso 1/5 "Python"
PY="$(command -v python3.12 || command -v python3.11 || command -v python3 || true)"
[ -n "$PY" ] || { echo "No encuentro python3. Instala:  sudo apt install python3 python3-venv"; exit 1; }
"$PY" -c 'import sys; assert sys.version_info >= (3, 10), "hace falta Python 3.10 o mas"'
echo "Usando $("$PY" --version) ($PY)"

paso 2/5 "Entorno en $VENV"
if [ ! -x "$VENV/bin/python" ]; then
  "$PY" -m venv "$VENV" || { echo "Falta venv:  sudo apt install python3-venv"; exit 1; }
fi
"$VENV/bin/python" -m pip install --quiet --upgrade pip
"$VENV/bin/python" -m pip install --quiet -r "$KLEM/requirements.txt"
verde "Dependencias listas"

paso 3/5 "Comando klem en $BIN"
mkdir -p "$BIN" "$CONF" "$IA"
cat > "$BIN/klem" <<EOF
#!/usr/bin/env bash
exec "$VENV/bin/python" "$KLEM/terminal/klem.py" "\$@"
EOF
chmod +x "$BIN/klem"
case ":$PATH:" in *":$BIN:"*) ;; *) amarillo "Agrega $BIN al PATH (en ~/.bashrc):  export PATH=\"\$HOME/.local/bin:\$PATH\"";; esac
if [ ! -f "$CONF/entorno" ]; then
  cp "$KLEM/linux/entorno.ejemplo" "$CONF/entorno"
  amarillo "Revisa $CONF/entorno (disco de datos, carpetas, binarios de llama.cpp)"
fi

paso 4/5 "Servicio de systemd (usuario)"
mkdir -p "$UNIDAD"
sed -e "s#@KLEM@#$KLEM#g" -e "s#@VENV@#$VENV#g" -e "s#@CONF@#$CONF#g" "$KLEM/linux/klem.service" > "$UNIDAD/klem.service"
if command -v systemctl >/dev/null && systemctl --user daemon-reload 2>/dev/null; then
  verde "Servicio instalado: systemctl --user start klem   (o simplemente: klem iniciar)"
  if [ "${1:-}" = "--activar" ]; then
    systemctl --user enable --now klem
    verde "Activado: arranca solo al iniciar sesion"
    amarillo "Para que siga corriendo sin sesion abierta:  sudo loginctl enable-linger $USER"
  fi
else
  amarillo "No hay systemd de usuario: usa  klem iniciar --aqui  para correrlo en esta terminal"
fi

paso 5/5 "Revision"
command -v nvidia-smi >/dev/null && nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader \
  || amarillo "No encuentro nvidia-smi: instala el driver de NVIDIA (en Pop!_OS ya viene en la ISO NVIDIA)"
command -v ffmpeg >/dev/null || amarillo "Falta ffmpeg (medios, video):  sudo apt install ffmpeg"
[ -x "$IA/llama-prism/build/bin/llama-server" ] || [ -n "${ORQ_LLAMA_EXE:-}" ] \
  || amarillo "Falta llama-server: corre  bash linux/compilar-llama.sh  (o pon ORQ_LLAMA_EXE en $CONF/entorno)"
[ -f "$KLEM/modelos.json" ] || amarillo "Falta modelos.json: copia modelos.ejemplo.json y ajusta las rutas de tus modelos"
echo
verde "Listo. Prueba:  klem estado   ·   klem tui   ·   http://localhost:8080/app"
