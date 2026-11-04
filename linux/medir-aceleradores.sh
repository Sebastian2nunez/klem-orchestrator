#!/usr/bin/env bash
# Mide los aceleradores nuevos con tus modelos y aplica lo que gane (laboratorio, fases 5 y 6):
#   - MoE con expertos en RAM (Tiel, Qwen3.6, MiroThinker): cache de expertos en la tarjeta (--moe-cache-mib, llama.cpp
#     oficial en ~/ia/llama.cpp), sola y con el MTP integrado, contra lo que se usa hoy (PrismML).
#   - Bonsai 2 27B (sin filtros, original, Swift): DFlash con los drafters de NOhhh, con y sin n-gramas.
# Usa la tarjeta entera ~1 hora: no lo corras jugando. Si hay un juego de Steam abierto, no arranca.
# Uso:  bash linux/medir-aceleradores.sh            todo
#       bash linux/medir-aceleradores.sh moe        solo los MoE
#       bash linux/medir-aceleradores.sh bonsai     solo los Bonsai
#       bash linux/medir-aceleradores.sh ID ID...   solo esos modelos (ids de modelos.json)
# Deja los resultados en laboratorio/resultados-*.csv y respaldo de modelos.json en para-borrar/.
set -euo pipefail
KLEM="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$KLEM/.venv/bin/python"
QUE="${1:-todo}"

for p in $(pgrep -x reaper 2>/dev/null); do        # el lanzador de juegos de Steam (no el texto de otro comando)
  if tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null | grep -q SteamLaunch; then
    echo "Hay un juego de Steam abierto: ciérralo antes (esto usa toda la tarjeta)."; exit 1
  fi
done
cp -p "$KLEM/modelos.json" "$KLEM/para-borrar/modelos.json.antes-aceleradores-$(date +%Y%m%d-%H%M)"
[ -f "$KLEM/orquestador/orquestador.json" ] && \
  cp -p "$KLEM/orquestador/orquestador.json" "$KLEM/para-borrar/orquestador.json.antes-aceleradores-$(date +%Y%m%d-%H%M)"

MOE=(auto-tiel-coder-35b-a3b-mtp-ud-q5-k-xl auto-qwen3.6-35b-a3b.apex-i-miniplus-v2.1-abliterated
     auto-mirothinker-1.7-mini.i1-q4-k-m)
BONSAI=(bonsai2-27b-abliterated swift-bonsai-2 bonsai2-27b)

medir() {   # modelo binario
  echo; echo "=================== $1"
  ( cd "$KLEM/motor" && "$PY" laboratorio.py --modelo "$1" --solo-aceleradores --aplicar --auto ${2:+--binario "$2"} ) \
    || echo "   ($1 fallo: sigo con el resto)"
}
case "$QUE" in
  todo|moe|bonsai)
    if [ "$QUE" != "bonsai" ]; then for m in "${MOE[@]}"; do medir "$m" mainline; done; fi
    if [ "$QUE" != "moe" ]; then for m in "${BONSAI[@]}"; do medir "$m" ""; done; fi ;;
  *)
    for m in "$@"; do
      if [[ " ${MOE[*]} " == *" $m "* ]]; then medir "$m" mainline; else medir "$m" ""; fi
    done ;;
esac
echo
echo "Listo. Lo aplicado quedo anotado en modelos.json (campo 'laboratorio' de cada modelo)."
echo "Reinicia el orquestador para usarlo:  systemctl --user restart klem"
