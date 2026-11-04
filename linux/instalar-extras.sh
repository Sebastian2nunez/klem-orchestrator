#!/usr/bin/env bash
# Descargas e instalaciones de una sola vez (modelos y programas opcionales del Estudio y del chat).
# Uso:  bash linux/instalar-extras.sh estudio|modelo-3d|loras-h3|docs-godot|searxng|escalador|calc|qwen-turbo|tailscale
# Todo se puede cortar y volver a correr: las descargas siguen donde quedaron.
set -euo pipefail

KLEM="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$HOME/.config/klem/entorno" ] && set -a && . "$HOME/.config/klem/entorno" && set +a
IA="${KLEM_IA_LINUX:-$HOME/ia}"
COMFY="${ORQ_COMFY_DIR:-$IA/ComfyUI}"
HF="https://huggingface.co"
TORCH_INDEX="https://download.pytorch.org/whl/cu130"      # CUDA 13: RTX 5060 (Blackwell)

# Datos en el disco grande si esta montado (igual que carpeta_ia() del orquestador); si no, en ~/ia
DISCO_D="$(printf '%s' "${KLEM_DISCOS:-D=/mnt/d}" | tr ';' '\n' | sed -n 's/^ *[Dd] *= *//p' | head -1)"
if [ -n "$DISCO_D" ] && [ -d "$DISCO_D/IA" ]; then DATOS="$DISCO_D/IA"; else DATOS="$IA"; fi
# Modelos extra de ComfyUI: los de extra_model_paths.yaml (base_path), o <datos>/comfy-modelos
MODELOS="$(sed -n 's/^ *base_path: *//p' "$COMFY/extra_model_paths.yaml" 2>/dev/null | head -1)"
MODELOS="${MODELOS:-$DATOS/comfy-modelos}"

paso() { printf '\n\033[36m== %s\033[0m\n' "$*"; }
falta() { command -v "$1" >/dev/null || { echo "Falta $1: $2"; exit 1; }; }
bajar() {  # bajar destino url  (retoma con .parcial)
  if [ -f "$1" ] && [ ! -f "$1.parcial" ]; then echo "  ya estaba $(basename "$1")"; return; fi
  mkdir -p "$(dirname "$1")"
  echo "  descargando $(basename "$1") ..."
  if curl -L --fail -C - -o "$1.parcial" "$2"; then mv -f "$1.parcial" "$1"
  else echo "  FALLO $(basename "$1") (vuelve a correr esto para retomarla)"; fi
}
venv_uv() {  # venv_uv carpeta  -> crea el venv con uv o con python3 -m venv
  [ -x "$1/bin/python" ] && return
  if command -v uv >/dev/null; then uv venv "$1" --python 3.12; else python3 -m venv "$1"; fi
}
pip_en() {  # pip_en venv paquetes...
  local v="$1"; shift
  if command -v uv >/dev/null; then uv pip install --python "$v/bin/python" "$@"; else "$v/bin/python" -m pip install "$@"; fi
}

estudio() {
  paso "Estudio: video Wan 2.2 TI2V 5B (~18 GB) y musica ACE-Step 1.5 -> $MODELOS"
  bajar "$MODELOS/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors" "$HF/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors"
  bajar "$MODELOS/vae/wan2.2_vae.safetensors" "$HF/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan2.2_vae.safetensors"
  bajar "$MODELOS/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors" "$HF/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors"
  bajar "$MODELOS/checkpoints/ace_step_1.5_turbo_aio.safetensors" "$HF/Comfy-Org/ace_step_1.5_ComfyUI_files/resolve/main/checkpoints/ace_step_1.5_turbo_aio.safetensors"
}

modelo_3d() {
  paso "Trellis.2 (imagen -> modelo 3D con textura): ~9 GB"
  bajar "$MODELOS/diffusion_models/trellis_2_int8_convrot.safetensors" "$HF/Comfy-Org/TRELLIS.2/resolve/main/diffusion_models/trellis_2_int8_convrot.safetensors"
  bajar "$MODELOS/vae/trellis_2_shape_vae_bf16.safetensors" "$HF/Comfy-Org/Pixal3D/resolve/main/vae/trellis_2_shape_vae_bf16.safetensors"
  bajar "$MODELOS/vae/trellis_2_texture_vae_bf16.safetensors" "$HF/Comfy-Org/Pixal3D/resolve/main/vae/trellis_2_texture_vae_bf16.safetensors"
  bajar "$COMFY/models/clip_vision/dino_v3_L_naf_fp32.safetensors" "$HF/Comfy-Org/Pixal3D/resolve/main/clip_vision/dino_v3_L_naf_fp32.safetensors"
  bajar "$COMFY/models/background_removal/birefnet.safetensors" "$HF/Comfy-Org/BiRefNet/resolve/main/background_removal/birefnet.safetensors"
  echo "Reinicia ComfyUI (o klem reiniciar) para que vea los modelos nuevos."
}

loras_h3() {
  local F; F="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('freevideoDir',''))" "$KLEM/orquestador/orquestador.json" 2>/dev/null || true)"
  F="${F:-$DATOS/FreeVideo}"
  local SCRIPT="$DATOS/habla/descargar_loras.py" PY="$IA/venvs/habla/bin/python"
  paso "LoRAs de MiniMax H3 -> $F/ComfyUI/models/loras/h3"
  [ -f "$SCRIPT" ] || { echo "No encuentro $SCRIPT"; exit 1; }
  [ -x "$PY" ] || { echo "Primero: bash linux/instalar-multimedia.sh habla (trae el Python para descargar)"; exit 1; }
  mkdir -p "$F/ComfyUI/models/loras/h3"
  "$PY" "$SCRIPT" "$F/ComfyUI/models/loras/h3"
  echo "Si alguna pide aceptar la licencia, aceptala en huggingface.co y vuelve a correr esto."
}

docs_godot() {
  local G; G="$(command -v godot4 || command -v godot || true)"
  [ -n "$G" ] || { echo "No encuentro godot ni godot4 en el PATH (o instala:  flatpak install org.godotengine.Godot)"; exit 1; }
  paso "Documentacion offline de Godot -> $KLEM/docs/godot (la usa doc_godot)"
  mkdir -p "$KLEM/docs/godot"
  rm -f "$KLEM/docs/godot/indice.json"
  "$G" --headless --doctool "$KLEM/docs/godot"
}

searxng() {
  falta docker "sudo apt install docker.io && sudo usermod -aG docker \$USER (y cierra sesion)"
  paso "SearXNG en Docker (busquedas web del chat) -> http://localhost:8888"
  docker rm -f searxng >/dev/null 2>&1 || true
  docker run -d --name searxng --restart unless-stopped -p 127.0.0.1:8888:8080 \
    -v "$KLEM/searxng:/etc/searxng" searxng/searxng
  echo 'En orquestador.json:  "searxng": "http://127.0.0.1:8888"'
}

escalador() {
  local DIR="$DATOS/seedvr2" V="$IA/venvs/seedvr2"
  falta git "sudo apt install git"
  paso "SeedVR2 3B (mejorar nitidez de videos): codigo en $DIR/app, entorno en $V"
  mkdir -p "$DIR/modelos"
  if [ -d "$DIR/app/.git" ]; then git -C "$DIR/app" pull --ff-only
  else git clone --depth 1 https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler.git "$DIR/app"; fi
  venv_uv "$V"
  pip_en "$V" torch torchvision --index-url "$TORCH_INDEX"
  pip_en "$V" -r "$DIR/app/requirements.txt"
  bajar "$DIR/modelos/seedvr2_ema_3b-Q8_0.gguf" "$HF/AInVFX/SeedVR2_comfyUI/resolve/main/seedvr2_ema_3b-Q8_0.gguf"
  bajar "$DIR/modelos/ema_vae_fp16.safetensors" "$HF/numz/SeedVR2_comfyUI/resolve/main/ema_vae_fp16.safetensors"
  "$V/bin/python" -c "import torch; print('Tarjeta:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'NO VE LA TARJETA')"
}

calc() {
  local V="$IA/venvs/calc"
  paso "Python para la herramienta de calculos del chat -> $V (archivos en $DATOS/calc/trabajo)"
  mkdir -p "$DATOS/calc/trabajo"
  venv_uv "$V"
  pip_en "$V" numpy pandas matplotlib sympy scipy openpyxl tabulate
  "$V/bin/python" -c "import numpy, pandas; print('Listo: numpy', numpy.__version__, '- pandas', pandas.__version__)"
}

qwen_turbo() {
  local PY="$COMFY/.venv/bin/python" BF16="$DATOS/salidas/qwen_image_2.1_turbo_bf16.safetensors"
  local NVFP4="$COMFY/models/diffusion_models/qwen-image-2.1-turbo-NVFP4.safetensors"
  local Q5="$COMFY/models/unet/qwen-image-2.1-turbo-Q5_K_M.gguf"
  [ -x "$PY" ] || { echo "Primero: bash linux/instalar-multimedia.sh comfyui"; exit 1; }
  paso "Qwen Image Turbo: Q5_K_M (5,4 GB) y NVFP4 convertido del bf16 oficial (14 GB temporales)"
  bajar "$Q5" "$HF/unsloth/Qwen-Image-2.1-Turbo-GGUF/resolve/main/qwen-image-2.1-turbo-Q5_K_M.gguf"
  if [ -f "$NVFP4" ]; then echo "  ya estaba el NVFP4"; return; fi
  bajar "$BF16" "$HF/Comfy-Org/Qwen-Image-2.1/resolve/main/diffusion_models/qwen_image_2.1_turbo_bf16.safetensors"
  "$PY" "$KLEM/conversion/convertir_nvfp4.py" "$BF16" "$NVFP4"
  echo "Listo. Cuando funcione, puedes borrar a mano $BF16 (14 GB)."
}

tailscale() {
  falta tailscale "sudo snap install tailscale  (o https://tailscale.com/download/linux), y luego: sudo tailscale up"
  paso "Publicar Klem Orchestrator solo dentro de tu red Tailscale (HTTPS, nadie mas puede entrar)"
  tailscale status >/dev/null || { echo "Inicia sesion primero:  sudo tailscale up"; exit 1; }
  echo "(si dice 'access denied', corre una vez:  sudo tailscale set --operator=\$USER)"
  tailscale serve --bg --https=443 http://127.0.0.1:8080
  tailscale serve --bg --https=8443 http://127.0.0.1:3000
  tailscale serve --bg --https=10000 http://127.0.0.1:8188
  tailscale serve status
  echo "En el celular (con Tailscale) abre la direccion https://....ts.net/app y elige 'Instalar app'."
  echo "Pon esa direccion en orquestador.json como \"urlPublica\". Para dejar de publicarlo: tailscale serve reset"
}

case "${1:-}" in
  estudio) estudio ;; modelo-3d) modelo_3d ;; loras-h3) loras_h3 ;; docs-godot) docs_godot ;;
  searxng) searxng ;; escalador) escalador ;; calc) calc ;; qwen-turbo) qwen_turbo ;; tailscale) tailscale ;;
  *) echo "Uso: bash linux/instalar-extras.sh estudio|modelo-3d|loras-h3|docs-godot|searxng|escalador|calc|qwen-turbo|tailscale"; exit 1 ;;
esac
