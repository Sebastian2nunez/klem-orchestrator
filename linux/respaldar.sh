#!/usr/bin/env bash
# Respaldo de lo que git NO guarda: chats y memoria (SQLite), configuraciones reales y el entorno del servicio.
# Va a OTRO disco que el repositorio (por defecto el de datos, /mnt/d/IA/respaldos-klem): si falla el NVMe del sistema,
# el respaldo sigue vivo. Guarda los ultimos 14. No sube nada a internet (los chats son privados).
# Uso:  bash linux/respaldar.sh            (un respaldo ahora)
#       bash linux/respaldar.sh --activar  (ademas uno automatico cada noche, con un timer de systemd de usuario)
set -euo pipefail
KLEM="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DESTINO="${KLEM_RESPALDOS:-/mnt/d/IA/respaldos-klem}"
GUARDAR=14

if [ "${1:-}" = "--activar" ]; then
  U="$HOME/.config/systemd/user"
  mkdir -p "$U"
  cat > "$U/klem-respaldo.service" <<FIN
[Unit]
Description=Respaldo de Klem Orchestrator (chats, memoria y configuraciones)
[Service]
Type=oneshot
ExecStart=/usr/bin/env bash $KLEM/linux/respaldar.sh
FIN
  cat > "$U/klem-respaldo.timer" <<FIN
[Unit]
Description=Respaldo diario de Klem Orchestrator
[Timer]
OnCalendar=*-*-* 04:30
Persistent=true
[Install]
WantedBy=timers.target
FIN
  systemctl --user daemon-reload
  systemctl --user enable --now klem-respaldo.timer
  echo "Respaldo automatico activado: todos los dias a las 04:30 (o al prender el PC si estaba apagado)."
fi

[ -d "$(dirname "$DESTINO")" ] || { echo "No esta el disco de datos ($(dirname "$DESTINO")): no respaldo."; exit 1; }
D="$DESTINO/$(date +%Y-%m-%d_%H%M)"
mkdir -p "$D"
# la base de chats se copia con la API de respaldo de SQLite: queda consistente aunque el orquestador este escribiendo
"$KLEM/.venv/bin/python" - "$KLEM/orquestador/datos/chats.sqlite3" "$D/chats.sqlite3" <<'PY'
import sqlite3, sys
from pathlib import Path
if Path(sys.argv[1]).exists():
    with sqlite3.connect(sys.argv[1]) as o, sqlite3.connect(sys.argv[2]) as d:
        o.backup(d)
    with sqlite3.connect(sys.argv[2]) as d:
        estado = d.execute("PRAGMA integrity_check").fetchone()[0]
    if estado != "ok":
        sys.exit(f"El respaldo de los chats salio danado: {estado}")
PY
R=orquestador/registros
for f in ESTADO.md modelos.json programador.json orquestador/orquestador.json $R/galeria.json \
         $R/series.json $R/curador_modelos.json $R/uso_modelos.json $R/recortes.json; do
  [ -f "$KLEM/$f" ] && install -D -m 600 "$KLEM/$f" "$D/$f"
done
# informes de los encargos y lo que esta en la cola de la noche (cola/_hechos no: ya se uso)
if [ -d "$KLEM/$R/encargos" ]; then mkdir -p "$D/$R"; cp -a "$KLEM/$R/encargos" "$D/$R/"; fi
if [ -d "$KLEM/orquestador/cola" ]; then
  mkdir -p "$D/orquestador/cola"
  find "$KLEM/orquestador/cola" -maxdepth 1 -type f -exec cp -a {} "$D/orquestador/cola/" \;
fi
[ -f "$HOME/.config/klem/oido.json" ] && install -D -m 600 "$HOME/.config/klem/oido.json" "$D/oido.json"
[ -f "$HOME/.config/klem/entorno" ] && install -D -m 600 "$HOME/.config/klem/entorno" "$D/entorno"
[ -f "$HOME/ia/ComfyUI/extra_model_paths.yaml" ] && install -D -m 600 "$HOME/ia/ComfyUI/extra_model_paths.yaml" "$D/extra_model_paths.yaml"
chmod 700 "$D"
# solo los ultimos $GUARDAR (los nombres van por fecha: se ordenan solos)
ls -1d "$DESTINO"/20??-??-??_???? 2>/dev/null | head -n -"$GUARDAR" | while read -r viejo; do rm -rf -- "$viejo"; done
echo "Respaldo listo: $D ($(du -sh "$D" | cut -f1))"
