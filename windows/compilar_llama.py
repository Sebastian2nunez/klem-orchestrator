"""Compila llama.cpp con CUDA para ESTE PC en Windows (lo mismo que linux/compilar-llama.sh).

  windows\\compilar-llama.cmd                        llama.cpp oficial en <ia>\\llama.cpp
  windows\\compilar-llama.cmd URL_DEL_REPO CARPETA   otro fork (ej. el que lee los Bonsai PTQ1_0, en <ia>\\llama-prism)

Necesita (lo instalas tu): Git, Visual Studio Build Tools 2022 con C++, CMake (viene con las Build Tools) y CUDA Toolkit
12.8 o mas nuevo (la RTX 5060 es sm_120)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "orquestador"))
import plataforma as p  # noqa: E402


def visual_studio() -> Path | None:
    vswhere = Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft Visual Studio/Installer/vswhere.exe"
    if not vswhere.exists():
        return None
    r = subprocess.run([str(vswhere), "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                        "-property", "installationPath"], capture_output=True, text=True)
    return Path(r.stdout.strip().splitlines()[0]) if r.stdout.strip() else None


def main() -> int:
    if any(x in ("-h", "--help") for x in sys.argv[1:]):
        print(__doc__)
        return 0
    repo = sys.argv[1] if len(sys.argv) > 1 else "https://github.com/ggml-org/llama.cpp"
    destino = Path(sys.argv[2]) if len(sys.argv) > 2 else p.IA_BASE / "llama.cpp"
    faltan = []
    vs = visual_studio()
    cmake = shutil.which("cmake") or (vs and next((str(f) for f in vs.glob("Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe")), ""))
    if not shutil.which("git"):
        faltan.append("Git:  winget install Git.Git")
    if not vs:
        faltan.append('Visual Studio Build Tools 2022 con "Desarrollo para el escritorio con C++":  winget install Microsoft.VisualStudio.2022.BuildTools')
    if not cmake:
        faltan.append("CMake:  winget install Kitware.CMake")
    if not (os.environ.get("CUDA_PATH") or shutil.which("nvcc")):
        faltan.append("CUDA Toolkit 12.8 o mas nuevo:  winget install Nvidia.CUDA")
    if faltan:
        print("Falta instalar:\n  - " + "\n  - ".join(faltan) + "\nDespues abre otra terminal y vuelve a correr esto.")
        return 1
    if (destino / ".git").is_dir():
        print(f"Actualizando {destino} ...")
        subprocess.run(["git", "-C", str(destino), "pull", "--ff-only"], check=True)
    else:
        print(f"Descargando {repo} en {destino} ...")
        destino.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--depth", "1", repo, str(destino)], check=True)
    # GGML_NATIVE=ON: se compila en el mismo PC, asi que usa todas las instrucciones de su procesador
    subprocess.run([cmake, "-S", ".", "-B", "build", "-A", "x64", "-DGGML_CUDA=ON", "-DCMAKE_CUDA_ARCHITECTURES=120", "-DGGML_NATIVE=ON",
                    "-DGGML_CUDA_FA_ALL_QUANTS=ON", "-DLLAMA_CURL=OFF", "-DLLAMA_BUILD_TESTS=OFF"], cwd=destino, check=True)
    subprocess.run([cmake, "--build", "build", "--config", "Release", "-j", str(os.cpu_count() or 4), "--target", "llama-server", "llama-bench"],
                   cwd=destino, check=True)
    exe = p.binario_llama(destino)
    print(f"\nListo: {exe}\nCorre windows\\instalar.cmd otra vez para que Klem lo anote, y despues: klem reiniciar")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as e:
        raise SystemExit(f"\nFallo (codigo {e.returncode}): {' '.join(map(str, e.cmd))[:200]}")
