"""Partes opcionales de Klem en Windows (lo mismo que linux/instalar-multimedia.sh e instalar-extras.sh).

  windows\\instalar-extras.cmd PARTE [PARTE...]

  llama        llama.cpp oficial ya compilado, con CUDA          habla       Whisper y Kokoro (voz a texto y lectura, CPU)
  voz          Qwen3-TTS (voces y clonar voz)                    oido        control por voz ("Klem, ...")
  comfyui      ComfyUI (si no usas ya su app de escritorio)      separar     separar la voz de la musica
  calc         Python para calculos, planillas y PDF             escalador   SeedVR2 (mejorar videos)
  estudio      video Wan 2.2 y musica ACE-Step (~18 GB)          modelo-3d   Trellis.2 (~9 GB)
  rvc          cantar con otra voz (Applio)                      qwen-turbo  imagen Qwen Turbo (5,4 GB + 14 temporales)
  openwebui    otro chat (opcional)                              docs-godot  documentacion de Godot sin internet
  loras-h3     LoRAs de MiniMax H3                               tailscale   entrar desde fuera de la casa

Se puede cortar y volver a correr: las descargas siguen donde quedaron."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

KLEM = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KLEM / "orquestador"))
import plataforma as p  # noqa: E402

p.colores_consola()
IA = p.IA_BASE
DATOS = Path(p.DISCOS["D"]) / "IA" if Path(p.DISCOS.get("D") or "/no/hay").is_dir() else IA      # igual que carpeta_ia()
COMFY = Path(os.environ.get("ORQ_COMFY_DIR") or IA / "ComfyUI")
MODELOS = DATOS / "comfy-modelos"
HF = "https://huggingface.co"
TORCH = "https://download.pytorch.org/whl/cu130"          # CUDA 13: RTX 5060 (Blackwell)


def paso(texto: str) -> None:
    print(f"\n\033[36m== {texto}\033[0m", flush=True)


def correr(*args, **kw) -> None:
    subprocess.run([str(a) for a in args], check=True, **kw)


def crear_venv(donde: Path, version: str = "3.12") -> Path:
    py = p.python_de(donde)
    if not py.exists():
        donde.parent.mkdir(parents=True, exist_ok=True)
        if shutil.which("uv"):
            correr("uv", "venv", donde, "--python", version)
        else:
            correr(sys.executable, "-m", "venv", donde)
    return py


def pip(py: Path, *paquetes) -> None:
    if shutil.which("uv"):
        correr("uv", "pip", "install", "--python", py, *paquetes)
    else:
        correr(py, "-m", "pip", "install", "--disable-pip-version-check", *paquetes)


def en_python(py: Path, codigo: str, **env) -> None:
    correr(py, "-X", "utf8", "-c", codigo, env=dict(os.environ, **{k: str(v) for k, v in env.items()}))


def bajar(destino: Path, url: str) -> None:
    """Con reanudacion (.parcial)."""
    if destino.exists():
        print(f"  ya estaba {destino.name}")
        return
    destino.parent.mkdir(parents=True, exist_ok=True)
    parcial = destino.with_name(destino.name + ".parcial")
    ya = parcial.stat().st_size if parcial.exists() else 0
    pedido = urllib.request.Request(url, headers={"User-Agent": "klem", **({"Range": f"bytes={ya}-"} if ya else {})})
    try:
        r = urllib.request.urlopen(pedido, timeout=60)
    except urllib.error.HTTPError as e:
        if e.code != 416 or not ya:              # 416: ya estaba completo, solo faltaba cambiarle el nombre
            raise
        p.reemplazar(parcial, destino)
        return
    with r, open(parcial, "ab" if ya and r.status == 206 else "wb") as f:
        ya = ya if r.status == 206 else 0
        total, hecho, dicho = ya + int(r.headers.get("Content-Length") or 0), ya, -1
        while bloque := r.read(1 << 20):
            f.write(bloque)
            hecho += len(bloque)
            pct = hecho * 100 // total if total else 0
            if pct != dicho:
                print(f"\r  {destino.name}: {pct}% de {total / 1e9:.1f} GB  ", end="", flush=True)
                dicho = pct
    print()
    if total and hecho < total:
        raise OSError(f"se corto la descarga de {destino.name}: vuelve a correr esto y sigue donde quedo")
    p.reemplazar(parcial, destino)


def clonar(url: str, destino: Path, *extra) -> None:
    if not shutil.which("git"):
        raise SystemExit("Falta Git:  winget install Git.Git")
    if (destino / ".git").is_dir():
        if not extra:
            correr("git", "-C", destino, "pull", "--ff-only")
    else:
        correr("git", "clone", *extra, url, destino)


VER_TARJETA = "import torch; print('torch', torch.__version__, '| tarjeta:', torch.cuda.is_available() and torch.cuda.get_device_name(0))"


# ---------------------------------------------------------------- partes
def llama() -> None:
    paso(f"llama.cpp oficial con CUDA -> {IA / 'llama.cpp'}")
    if (IA / "llama.cpp" / ".git").is_dir():
        raise SystemExit(f"{IA / 'llama.cpp'} es uno compilado por ti: actualizalo con windows\\compilar-llama.cmd")
    with urllib.request.urlopen(urllib.request.Request("https://api.github.com/repos/ggml-org/llama.cpp/releases/latest",
                                                       headers={"User-Agent": "klem"}), timeout=30) as r:
        archivos = {a["name"]: a["browser_download_url"] for a in json.load(r)["assets"]}
    versiones = {n: tuple(map(int, m[1].split("."))) for n in archivos
                 if (m := re.fullmatch(r"llama-b\d+-bin-win-cuda-([\d.]+)-x64\.zip", n))}
    if not versiones:
        raise SystemExit("La ultima version no trae el zip de CUDA para Windows. Usa windows\\compilar-llama.cmd")
    zip_llama = max(versiones, key=versiones.get)              # la CUDA mas nueva: la RTX 5060 necesita 12.8 o mas
    v = ".".join(map(str, versiones[zip_llama]))
    for n in (zip_llama, f"cudart-llama-bin-win-cuda-{v}-x64.zip"):
        if n not in archivos:
            continue
        z = IA / "descargas" / n
        bajar(z, archivos[n])
        with zipfile.ZipFile(z) as f:
            f.extractall(IA / "llama.cpp")
        z.unlink()
    exe = p.binario_llama(IA / "llama.cpp")
    correr(exe, "--version")
    print("Corre windows\\instalar.cmd otra vez para que Klem lo anote.")


def habla() -> None:
    d = DATOS / "habla"
    paso(f"Habla (Whisper + Kokoro, en la CPU) -> {d}")
    (d / "modelos" / "kokoro").mkdir(parents=True, exist_ok=True)
    shutil.copy2(KLEM / "servicios" / "servidor_habla.py", d)
    py = crear_venv(IA / "venvs" / "habla")
    pip(py, "faster-whisper", "kokoro-onnx", "soundfile", "fastapi", "uvicorn[standard]", "python-multipart", "numpy", "huggingface_hub")
    k = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
    for f in ("kokoro-v1.0.int8.onnx", "voices-v1.0.bin"):
        bajar(d / "modelos" / "kokoro" / f, f"{k}/{f}")
    correr(py, "-X", "utf8", "servidor_habla.py", "--descargar", cwd=d, env=dict(os.environ, HF_HOME=str(d / "hf")))


def voz() -> None:
    d = DATOS / "voz"
    paso(f"Voz (Qwen3-TTS) -> {d}")
    for s in ("voces", "salidas", "hf"):
        (d / s).mkdir(parents=True, exist_ok=True)
    shutil.copy2(KLEM / "servicios" / "servidor_voz.py", d)
    py = crear_venv(IA / "venvs" / "voz")
    pip(py, "torch", "torchaudio", "--index-url", TORCH)
    pip(py, "qwen-tts", "soundfile", "fastapi", "uvicorn", "huggingface_hub", "imageio-ffmpeg", "--extra-index-url", TORCH)
    fijos = subprocess.run([str(py), "-c", "import importlib.metadata as m; print('\\n'.join(x+'=='+m.version(x) for x in "
                            "['torch','torchaudio','transformers','accelerate','numpy']))"], capture_output=True, text=True, check=True).stdout
    (d / "versiones-fijas.txt").write_text(fijos, encoding="utf-8")
    try:                                         # version rapida: en Linux 2,9x tiempo real contra 0,82x; en Windows, sin medir
        pip(py, "-c", d / "versiones-fijas.txt", "faster-qwen3-tts", "--extra-index-url", TORCH)
    except subprocess.CalledProcessError:
        print("(faster-qwen3-tts no se instalo: la voz funciona igual, mas lenta)")
    en_python(py, "from huggingface_hub import snapshot_download as d; [print('OK', d(r)) for r in ('Qwen/Qwen3-TTS-Tokenizer-12Hz',"
              "'Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice','Qwen/Qwen3-TTS-12Hz-1.7B-Base','Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign')]", HF_HOME=d / "hf")
    en_python(py, VER_TARJETA)


def oido() -> None:
    d = DATOS / "oido"
    paso(f"Control por voz -> {d}")
    py = crear_venv(IA / "venvs" / "oido")
    pip(py, "faster-whisper", "numpy", "httpx", "sounddevice")
    (d / "modelos" / "whisper").mkdir(parents=True, exist_ok=True)
    en_python(py, f"from faster_whisper import WhisperModel as W; W('small', device='cpu', compute_type='int8', "
              f"download_root={str(d / 'modelos' / 'whisper')!r}); print('Whisper small listo')")
    print("Tambien necesita 'habla'. Se enciende en la app (Sistema) o con:  klem oido on")


def separar() -> None:
    d = DATOS / "separar"
    paso(f"Separador de voz (Demucs) -> {d}")
    (d / "torch").mkdir(parents=True, exist_ok=True)
    shutil.copy2(KLEM / "servicios" / "separar_voz.py", d)
    py = crear_venv(IA / "venvs" / "separar")
    pip(py, "torch", "torchaudio", "--index-url", TORCH)
    pip(py, "demucs", "soundfile", "numpy", "--extra-index-url", TORCH)
    en_python(py, "from demucs.pretrained import get_model; get_model('htdemucs_ft'); print('modelo listo')", TORCH_HOME=d / "torch")
    en_python(py, VER_TARJETA)


def rvc() -> None:
    d = DATOS / "rvc" / "Applio"
    paso(f"RVC (Applio 3.7.1) -> {d}")
    clonar("https://github.com/IAHispano/Applio.git", d, "--depth", "1", "--branch", "3.7.1")
    py = crear_venv(IA / "venvs" / "rvc")
    req = next(f for f in (d / "requirements-engine.txt", d / "requirements.txt") if f.exists())
    pip(py, "-r", req, "--extra-index-url", "https://download.pytorch.org/whl/cu128")
    en_python(py, VER_TARJETA)
    correr(py, "core.py", "prerequisites", "--no-exe", cwd=d)


def comfyui() -> None:
    paso(f"ComfyUI -> {COMFY} (modelos en {MODELOS})")
    clonar("https://github.com/comfyanonymous/ComfyUI", COMFY)
    py = crear_venv(COMFY / ".venv")
    pip(py, "torch", "torchvision", "torchaudio", "--index-url", TORCH)
    pip(py, "-r", COMFY / "requirements.txt")
    yaml = (KLEM / "comfy-extra-paths.yaml").read_text(encoding="utf-8").replace("@DATOS@", DATOS.as_posix())
    (COMFY / "extra_model_paths.yaml").write_text(yaml, encoding="utf-8")
    en_python(py, VER_TARJETA)


def openwebui() -> None:
    paso("Open WebUI (opcional: Klem ya trae su propio chat en /app)")
    pip(crear_venv(IA / "venvs" / "openwebui", "3.11"), "open-webui")


def calc() -> None:
    paso(f"Python de calculos -> {IA / 'venvs' / 'calc'}")
    (DATOS / "calc" / "trabajo").mkdir(parents=True, exist_ok=True)
    pip(crear_venv(IA / "venvs" / "calc"), "numpy", "pandas", "matplotlib", "sympy", "scipy", "openpyxl", "tabulate", "pypdf")


def escalador() -> None:
    d = DATOS / "seedvr2"
    paso(f"SeedVR2 3B (mejorar videos) -> {d}")
    clonar("https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler.git", d / "app")
    py = crear_venv(IA / "venvs" / "seedvr2")
    pip(py, "torch", "torchvision", "--index-url", TORCH)
    pip(py, "-r", d / "app" / "requirements.txt")
    bajar(d / "modelos" / "seedvr2_ema_3b-Q8_0.gguf", f"{HF}/AInVFX/SeedVR2_comfyUI/resolve/main/seedvr2_ema_3b-Q8_0.gguf")
    bajar(d / "modelos" / "ema_vae_fp16.safetensors", f"{HF}/numz/SeedVR2_comfyUI/resolve/main/ema_vae_fp16.safetensors")
    en_python(py, VER_TARJETA)


def estudio() -> None:
    paso(f"Estudio: video Wan 2.2 y musica ACE-Step -> {MODELOS}")
    wan22, wan21 = f"{HF}/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files", f"{HF}/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files"
    bajar(MODELOS / "diffusion_models/wan2.2_ti2v_5B_fp16.safetensors", f"{wan22}/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors")
    bajar(MODELOS / "vae/wan2.2_vae.safetensors", f"{wan22}/vae/wan2.2_vae.safetensors")
    bajar(MODELOS / "text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors", f"{wan21}/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors")
    bajar(MODELOS / "checkpoints/ace_step_1.5_turbo_aio.safetensors", f"{HF}/Comfy-Org/ace_step_1.5_ComfyUI_files/resolve/main/checkpoints/ace_step_1.5_turbo_aio.safetensors")


def modelo_3d() -> None:
    paso("Trellis.2 (imagen a modelo 3D con textura): ~9 GB")
    bajar(MODELOS / "diffusion_models/trellis_2_int8_convrot.safetensors", f"{HF}/Comfy-Org/TRELLIS.2/resolve/main/diffusion_models/trellis_2_int8_convrot.safetensors")
    for f in ("trellis_2_shape_vae_bf16", "trellis_2_texture_vae_bf16"):
        bajar(MODELOS / f"vae/{f}.safetensors", f"{HF}/Comfy-Org/Pixal3D/resolve/main/vae/{f}.safetensors")
    bajar(COMFY / "models/clip_vision/dino_v3_L_naf_fp32.safetensors", f"{HF}/Comfy-Org/Pixal3D/resolve/main/clip_vision/dino_v3_L_naf_fp32.safetensors")
    bajar(COMFY / "models/background_removal/birefnet.safetensors", f"{HF}/Comfy-Org/BiRefNet/resolve/main/background_removal/birefnet.safetensors")


def qwen_turbo() -> None:
    py, bf16 = p.python_de(COMFY / ".venv"), DATOS / "salidas" / "qwen_image_2.1_turbo_bf16.safetensors"
    nvfp4 = COMFY / "models/diffusion_models/qwen-image-2.1-turbo-NVFP4.safetensors"
    if not py.exists():
        raise SystemExit("Primero: windows\\instalar-extras.cmd comfyui")
    paso("Qwen Image Turbo: Q5_K_M y NVFP4 convertido del oficial")
    bajar(COMFY / "models/unet/qwen-image-2.1-turbo-Q5_K_M.gguf", f"{HF}/unsloth/Qwen-Image-2.1-Turbo-GGUF/resolve/main/qwen-image-2.1-turbo-Q5_K_M.gguf")
    if nvfp4.exists():
        return
    bajar(bf16, f"{HF}/Comfy-Org/Qwen-Image-2.1/resolve/main/diffusion_models/qwen_image_2.1_turbo_bf16.safetensors")
    correr(py, "-X", "utf8", KLEM / "conversion" / "convertir_nvfp4.py", bf16, nvfp4)
    print(f"Cuando funcione, puedes borrar a mano {bf16} (14 GB).")


def loras_h3() -> None:
    cfg = KLEM / "orquestador" / "orquestador.json"
    datos = json.loads(cfg.read_text(encoding="utf-8-sig")) if cfg.exists() else {}
    base = Path((datos.get("windows") or {}).get("freevideoDir") or datos.get("freevideoDir") or DATOS / "FreeVideo")
    guion, py = DATOS / "habla" / "descargar_loras.py", p.python_de(IA / "venvs" / "habla")
    if not guion.exists() or not py.exists():
        raise SystemExit(f"Hace falta {guion} y la parte 'habla'")
    destino = base / "ComfyUI" / "models" / "loras" / "h3"
    destino.mkdir(parents=True, exist_ok=True)
    correr(py, "-X", "utf8", guion, destino)


def docs_godot() -> None:
    g = shutil.which("godot4") or shutil.which("godot")
    if not g:
        raise SystemExit("No encuentro godot en el PATH:  winget install GodotEngine.GodotEngine")
    d = KLEM / "docs" / "godot"
    paso(f"Documentacion de Godot -> {d}")
    d.mkdir(parents=True, exist_ok=True)
    (d / "indice.json").unlink(missing_ok=True)
    correr(g, "--headless", "--doctool", d)


def tailscale() -> None:
    if not shutil.which("tailscale"):
        raise SystemExit("Falta Tailscale:  winget install Tailscale.Tailscale   (y entra con tu cuenta)")
    paso("Klem solo dentro de tu red Tailscale, con HTTPS")
    for fuera, dentro in ((443, 8080), (8443, 3000), (10000, 8188)):
        correr("tailscale", "serve", "--bg", f"--https={fuera}", f"http://127.0.0.1:{dentro}")
    correr("tailscale", "serve", "status")
    print('Anota la direccion https://....ts.net en orquestador.json como "urlPublica" y reinicia Klem.')


PARTES = {f.__name__.replace("_", "-"): f for f in (llama, habla, voz, oido, separar, rvc, comfyui, openwebui, calc, escalador, estudio,
                                                   modelo_3d, qwen_turbo, loras_h3, docs_godot, tailscale)}


def main() -> int:
    pedidas = sys.argv[1:]
    malas = [x for x in pedidas if x not in PARTES]
    if not pedidas or malas:
        print(__doc__ + (f"\nNo conozco: {', '.join(malas)}" if malas else ""))
        return 1 if malas else 0
    for x in pedidas:
        try:
            PARTES[x]()
        except (subprocess.CalledProcessError, OSError) as e:
            print(f"\nNo termino '{x}': {e}\nVuelve a correrlo: sigue donde quedo.")
            return 1
    print("\nListo. Para que Klem lo vea:  klem reiniciar")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
