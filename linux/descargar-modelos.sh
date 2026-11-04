#!/usr/bin/env bash
# Baja de Hugging Face todos los modelos de modelos-descarga.json que falten (reanuda si se corta, no repite lo ya bajado).
# Uso:  bash linux/descargar-modelos.sh              todo
#       bash linux/descargar-modelos.sh llm          solo un grupo: llm | imagen | 3d | escalador
#       bash linux/descargar-modelos.sh --estado     que hay y que falta
#       bash linux/descargar-modelos.sh --probar     comprueba los enlaces sin bajar
# No necesita el venv: usa solo la biblioteca estandar de Python.
set -euo pipefail
exec python3 "$(dirname "${BASH_SOURCE[0]}")/descargar-modelos.py" "$@"
