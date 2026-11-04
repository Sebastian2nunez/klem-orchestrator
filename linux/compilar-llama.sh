#!/usr/bin/env bash
# Compila llama.cpp para TU PC en Linux: RTX 5060 (Blackwell, sm_120) + Ryzen 5 5600 (Zen 3, AVX2/FMA/F16C).
# Uso:
#   bash linux/compilar-llama.sh                          -> llama.cpp oficial en ~/ia/llama.cpp
#   bash linux/compilar-llama.sh URL_DEL_REPO CARPETA     -> otro fork (ej. el de PrismML para Bonsai en ~/ia/llama-prism)
# Necesita (lo instalas tu):  sudo apt install git cmake build-essential  +  CUDA Toolkit 12.8 o mas nuevo (nvcc)
set -euo pipefail

IA="${KLEM_IA_LINUX:-$HOME/ia}"
REPO="${1:-https://github.com/ggml-org/llama.cpp}"
DEST="${2:-$IA/llama.cpp}"

for p in git cmake; do command -v "$p" >/dev/null || { echo "Falta $p:  sudo apt install git cmake build-essential"; exit 1; }; done
NVCC="$(command -v nvcc || ls /usr/local/cuda/bin/nvcc 2>/dev/null || true)"
[ -n "$NVCC" ] || { echo "No encuentro nvcc (CUDA Toolkit). En Pop!_OS:  sudo apt install nvidia-cuda-toolkit  o el de NVIDIA (12.8+ para sm_120)"; exit 1; }
echo "CUDA: $("$NVCC" --version | tail -1)"

if [ -d "$DEST/.git" ]; then
  echo "Actualizando $DEST ..."
  git -C "$DEST" pull --ff-only
else
  echo "Descargando $REPO en $DEST ..."
  mkdir -p "$(dirname "$DEST")"
  git clone --depth 1 "$REPO" "$DEST"
fi

cd "$DEST"
# GGML_NATIVE=ON: como se compila en el mismo PC, usa todas las instrucciones del Ryzen (igual que -march=native)
cmake -S . -B build -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=120 -DCMAKE_CUDA_COMPILER="$NVCC" \
  -DGGML_NATIVE=ON -DGGML_CUDA_FA_ALL_QUANTS=ON -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DCMAKE_BUILD_TYPE=Release
cmake --build build -j "$(nproc)" --target llama-server llama-bench

EXE="$DEST/build/bin/llama-server"
echo
echo "Listo: $EXE"
echo "Si no esta en ~/ia/llama-prism, agrega a ~/.config/klem/entorno:"
echo "  ORQ_LLAMA_EXE=$EXE"
