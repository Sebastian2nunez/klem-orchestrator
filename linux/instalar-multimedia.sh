#!/usr/bin/env bash
# Instala los servicios de imagen, video y voz del orquestador.
# Uso:  bash linux/instalar-multimedia.sh voz|habla|oido|separar|rvc|comfyui|freevideo|openwebui|todo
#
# Los venvs van en ~/ia/venvs/<servicio> (ext4). Los datos (modelos, voces) van en <disco de datos>/IA/... si esta
# montado (KLEM_DISCOS en ~/.config/klem/entorno, por defecto /mnt/d); si no, en ~/ia/<servicio>.
set -euo pipefail

KLEM="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$HOME/.config/klem/entorno" ] && set -a && . "$HOME/.config/klem/entorno" && set +a
IA="${KLEM_IA_LINUX:-$HOME/ia}"
TORCH_INDEX="https://download.pytorch.org/whl/cu130"      # CUDA 13: RTX 5060 (Blackwell)

# <disco de datos>/IA (o ~/ia si no esta montado). Igual que carpeta_ia() del orquestador.
DISCO_D="$(printf '%s' "${KLEM_DISCOS:-D=/mnt/d}" | tr ';' '\n' | sed -n 's/^ *[Dd] *= *//p' | head -1)"
if [ -n "$DISCO_D" ] && [ -d "$DISCO_D" ]; then DATOS="$DISCO_D/IA"; else DATOS="$IA"; fi

paso() { printf '\n\033[36m== %s\033[0m\n' "$*"; }
uv_o_pip() {   # uv es mucho mas rapido; si no esta, venv + pip
  if command -v uv >/dev/null; then echo uv; else echo pip; fi
}
crear_venv() {  # crear_venv nombre version_python
  local v="$IA/venvs/$1"
  mkdir -p "$IA/venvs"
  if [ ! -x "$v/bin/python" ]; then
    if [ "$(uv_o_pip)" = uv ]; then uv venv "$v" --python "${2:-3.12}"; else python3 -m venv "$v"; fi
  fi
  echo "$v"
}
instalar_en() {  # instalar_en venv paquetes...
  local v="$1"; shift
  if [ "$(uv_o_pip)" = uv ]; then uv pip install --python "$v/bin/python" "$@"
  else "$v/bin/python" -m pip install "$@"; fi
}

voz() {
  paso "Voz (Qwen3-TTS) -> datos en $DATOS/voz"
  mkdir -p "$DATOS/voz/voces" "$DATOS/voz/salidas" "$DATOS/voz/hf"
  cp "$KLEM/servicios/servidor_voz.py" "$DATOS/voz/servidor_voz.py"
  local v; v="$(crear_venv voz 3.12)"
  instalar_en "$v" torch torchaudio --index-url "$TORCH_INDEX"
  instalar_en "$v" qwen-tts soundfile fastapi uvicorn huggingface_hub imageio-ffmpeg --extra-index-url "$TORCH_INDEX"
  # version rapida (CUDA graphs): medida 23-10 en la RTX 5060: 2,9x tiempo real contra 0,82x. Con las versiones de torch y
  # transformers fijas, para que no las cambie (si no, a veces bajaba otro torch y fallaba)
  "$v/bin/python" -c "import importlib.metadata as m; print('\n'.join(p+'=='+m.version(p) for p in ['torch','torchaudio','transformers','accelerate','numpy']))" > /tmp/klem-voz-fijos.txt
  instalar_en "$v" -c /tmp/klem-voz-fijos.txt faster-qwen3-tts || echo "(faster-qwen3-tts no se instalo: la voz funciona igual, ~3x mas lenta)"
  HF_HOME="$DATOS/voz/hf" "$v/bin/python" -c "from huggingface_hub import snapshot_download as d; [print('OK', d(r)) for r in ('Qwen/Qwen3-TTS-Tokenizer-12Hz','Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice','Qwen/Qwen3-TTS-12Hz-1.7B-Base','Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign')]"
  "$v/bin/python" -c "import torch; print('torch', torch.__version__, 'CUDA', torch.cuda.is_available())"
}

separar() {
  paso "Separador de voz (Demucs htdemucs_ft) -> datos en $DATOS/separar"
  mkdir -p "$DATOS/separar/torch"
  cp "$KLEM/servicios/separar_voz.py" "$DATOS/separar/separar_voz.py"
  local v; v="$(crear_venv separar 3.12)"
  instalar_en "$v" torch torchaudio --index-url "$TORCH_INDEX"
  instalar_en "$v" demucs soundfile numpy --extra-index-url "$TORCH_INDEX"
  # baja el modelo ahora (~300 MB) para que el primer doblaje no espere
  TORCH_HOME="$DATOS/separar/torch" "$v/bin/python" -c "from demucs.pretrained import get_model; get_model('htdemucs_ft'); print('modelo listo')"
  "$v/bin/python" -c "import torch; print('torch', torch.__version__, 'CUDA', torch.cuda.is_available())"
}

rvc() {
  # Cambiar la voz de una cancion (Applio, RVC, licencia MIT). Sin su interfaz web ni run-install.sh, que pide paquetes del
  # sistema. Torch cu128 como pide Applio; la RTX 5060 necesita 12.8 o mas. Version fija para que no cambie sola.
  local version="3.7.1" d="$DATOS/rvc/Applio"
  paso "RVC (Applio $version) -> datos en $d"
  mkdir -p "$DATOS/rvc"
  [ -d "$d/.git" ] || git clone --depth 1 --branch "$version" https://github.com/IAHispano/Applio.git "$d"
  local v; v="$(crear_venv rvc 3.12)"
  local req="$d/requirements-engine.txt"; [ -f "$req" ] || req="$d/requirements.txt"
  instalar_en "$v" -r "$req" --extra-index-url https://download.pytorch.org/whl/cu128
  "$v/bin/python" -c "import torch; print('torch', torch.__version__, 'CUDA', torch.cuda.is_available())"
  (cd "$d" && "$v/bin/python" core.py prerequisites --no-exe)
}

habla() {
  paso "Habla (Whisper + Kokoro, en la CPU) -> datos en $DATOS/habla"
  mkdir -p "$DATOS/habla/modelos/kokoro"
  cp "$KLEM/servicios/servidor_habla.py" "$DATOS/habla/servidor_habla.py"
  local v; v="$(crear_venv habla 3.12)"
  instalar_en "$v" faster-whisper kokoro-onnx soundfile fastapi "uvicorn[standard]" python-multipart numpy huggingface_hub
  local K="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
  [ -f "$DATOS/habla/modelos/kokoro/kokoro-v1.0.int8.onnx" ] || curl -L --fail -o "$DATOS/habla/modelos/kokoro/kokoro-v1.0.int8.onnx" "$K/kokoro-v1.0.int8.onnx"
  [ -f "$DATOS/habla/modelos/kokoro/voices-v1.0.bin" ] || curl -L --fail -o "$DATOS/habla/modelos/kokoro/voices-v1.0.bin" "$K/voices-v1.0.bin"
  (cd "$DATOS/habla" && HF_HOME="$DATOS/habla/hf" "$v/bin/python" servidor_habla.py --descargar)
}

oido() {
  paso "Control por voz (palabra clave Klem: Whisper small en la CPU) -> datos en $DATOS/oido"
  local v; v="$(crear_venv oido 3.12)"
  instalar_en "$v" faster-whisper numpy httpx
  mkdir -p "$DATOS/oido/modelos/whisper"
  # baja Whisper small (~480 MB) ahora para que el servicio no espere la primera vez
  "$v/bin/python" -c "from faster_whisper import WhisperModel as W; W('small', device='cpu', compute_type='int8', download_root='$DATOS/oido/modelos/whisper'); print('Whisper small listo')"
  local U="$HOME/.config/systemd/user"
  mkdir -p "$U"
  sed -e "s#@KLEM@#$KLEM#g" -e "s#@VENV@#$v#g" -e "s#@CONF@#$HOME/.config/klem#g" -e "s#@DATOS@#$DATOS#g" \
    "$KLEM/linux/klem-oido.service" > "$U/klem-oido.service"
  systemctl --user daemon-reload && systemctl --user enable --now klem-oido && echo "Escuchando: di 'Klem, ...' (log: journalctl --user -u klem-oido -f)"
}

comfyui() {
  local C="${ORQ_COMFY_DIR:-$IA/ComfyUI}"
  paso "ComfyUI en $C (modelos en $DATOS/comfy-modelos)"
  if [ -d "$C/.git" ]; then git -C "$C" pull --ff-only; else git clone https://github.com/comfyanonymous/ComfyUI "$C"; fi
  if [ ! -x "$C/.venv/bin/python" ]; then
    if [ "$(uv_o_pip)" = uv ]; then uv venv "$C/.venv" --python 3.12; else python3 -m venv "$C/.venv"; fi
  fi
  instalar_en "$C/.venv" torch torchvision torchaudio --index-url "$TORCH_INDEX"
  instalar_en "$C/.venv" -r "$C/requirements.txt"
  # SageAttention 1 (Triton, sin compilar): atencion 1,74x, imagen Qwen Turbo 6,2 -> 5,7 s (medido 23-10). El
  # orquestador agrega --use-sage-attention solo si esta instalado ("comfySage": false lo apaga)
  instalar_en "$C/.venv" sageattention || echo "(sageattention no se instalo: ComfyUI funciona igual, algo mas lento)"
  # modelos extra del Estudio (comfy-extra-paths.yaml) en la carpeta de datos
  sed "s#@DATOS@#$DATOS#g" "$KLEM/comfy-extra-paths.yaml" > "$C/extra_model_paths.yaml"
  echo "Modelos extra: $C/extra_model_paths.yaml"
}

freevideo() {
  local F="$DATOS/FreeVideo-linux"
  paso "FreeVideo (MiniMax H3) en $F"
  echo "FreeVideo trae su propio instalador para Linux. Se clona y se corre su setup.sh:"
  if [ -d "$F/.git" ]; then git -C "$F" pull --ff-only; else git clone https://github.com/FlashML-org/FreeVideo.git "$F"; fi
  (cd "$F" && ./setup.sh)
  echo "Despues agrega a orquestador.json:  \"linux\": {\"freevideoDir\": \"$F\"}"
}

openwebui() {
  paso "Open WebUI (opcional: el orquestador ya trae su propio chat en /app)"
  local v; v="$(crear_venv openwebui 3.11)"
  instalar_en "$v" open-webui
  ln -sf "$v" "$IA/venv-openwebui"
}

[ $# -gt 0 ] || set -- ayuda
for parte in "$@"; do            # varias de una vez: instalar-multimedia.sh habla voz comfyui
  case "$parte" in
    voz) voz ;; habla) habla ;; comfyui) comfyui ;; freevideo) freevideo ;; openwebui) openwebui ;; separar) separar ;; rvc) rvc ;; oido) oido ;;
    todo) habla; voz; separar; comfyui; freevideo ;;
    *) echo "Uso: bash linux/instalar-multimedia.sh voz|habla|oido|separar|rvc|comfyui|freevideo|openwebui|todo (una o varias)"; exit 1 ;;
  esac
done
echo
echo "Listo. Reinicia el orquestador:  klem reiniciar"
