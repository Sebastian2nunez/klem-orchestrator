"""Convierte Qwen Image 2.1 (bf16, formato ComfyUI) a NVFP4 nativo de ComfyUI, opcionalmente fusionando LoRAs antes.
Uso (con el python de ComfyUI):
  python convertir_nvfp4.py entrada_bf16.safetensors salida_nvfp4.safetensors [--lora archivo.safetensors[:fuerza]] ...
Las LoRAs se suman en bf16/fp32 ANTES de cuantizar (una sola perdida de precision, no dos)."""
import re
import sys
import time

import torch
from safetensors import safe_open
from safetensors.torch import load_file, save_file

import comfy_kitchen as ck
from comfy_kitchen import float_utils as fu

PATRON = re.compile(r"^(?:model\.diffusion_model\.)?transformer_blocks\.\d+\.(attn\.to_q|attn\.to_k|attn\.to_v|attn\.to_out\.0|img_mlp\.gate_up|img_mlp\.out)\.weight$")
MARCA = torch.tensor(list(b'{"format":"nvfp4"}'), dtype=torch.uint8)
PREFIJOS = ("diffusion_model.", "model.diffusion_model.", "transformer.", "base_model.model.", "lora_unet_", "unet.")


def limpiar(nombre: str) -> str:
    cambiado = True
    while cambiado:
        cambiado = False
        for p in PREFIJOS:
            if nombre.startswith(p):
                nombre, cambiado = nombre[len(p):], True
    return nombre


def leer_lora(ruta: str, fuerza: float, claves_modelo: list[str]) -> dict:
    """Devuelve {clave_del_modelo: (down, up, escala)}."""
    sd = load_file(ruta)
    por_nombre = {}
    for k in claves_modelo:
        b = limpiar(k[:-len(".weight")]) if k.endswith(".weight") else None
        if b:
            por_nombre[b] = k
            por_nombre[b.replace(".", "_")] = k
    pares = {}
    for k, t in sd.items():
        for sufA, sufB in ((".lora_A.weight", ".lora_B.weight"), (".lora_down.weight", ".lora_up.weight"),
                           (".lora_A.default.weight", ".lora_B.default.weight")):
            if k.endswith(sufA):
                base = k[:-len(sufA)]
                up = sd.get(base + sufB)
                if up is not None:
                    pares[base] = (t, up, sd.get(base + ".alpha"))
    res, sin = {}, []
    for base, (down, up, alpha) in pares.items():
        clave = por_nombre.get(limpiar(base))
        if clave is None:
            sin.append(base)
            continue
        rango = down.shape[0]
        escala = fuerza * ((float(alpha) / rango) if alpha is not None else 1.0)
        res[clave] = (down, up, escala)
    print(f"  LoRA {ruta}: {len(res)} capas aplicables, {len(sin)} sin pareja" + (f" (ej: {sin[0]})" if sin else ""))
    if not res:
        sys.exit("ERROR: ninguna capa de la LoRA coincide con el modelo.")
    return res


def main(entrada: str, salida: str, loras: list[tuple[str, float]]) -> None:
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Leyendo {entrada}\nUsando {dev}")
    out, n_q, n_l, t0 = {}, 0, 0, time.time()
    with safe_open(entrada, framework="pt", device="cpu") as f:
        claves = list(f.keys())
        if not any(PATRON.match(k) for k in claves):
            sys.exit("ERROR: los nombres de capas no son los esperados (no es el formato ComfyUI de Qwen Image 2.1).")
        deltas = [leer_lora(r, s, claves) for r, s in loras]
        for i, k in enumerate(claves, 1):
            t = f.get_tensor(k)
            aplicar = [d[k] for d in deltas if k in d]
            if aplicar:
                w = t.to(dev, torch.float32)
                for down, up, esc in aplicar:
                    w += esc * (up.to(dev, torch.float32) @ down.to(dev, torch.float32))
                t = w.to(torch.bfloat16)
                n_l += 1
            if PATRON.match(k) and t.dim() == 2 and t.shape[0] % 16 == 0 and t.shape[1] % 16 == 0:
                x = t.to(dev, torch.bfloat16)
                escala = (x.abs().amax().float() / (fu.F8_E4M3_MAX * fu.F4_E2M1_MAX)).clamp(min=1e-12)
                q, bs = ck.quantize_nvfp4(x, escala)
                base = k[: -len(".weight")]
                out[k] = q.cpu().contiguous()
                out[base + ".weight_scale"] = bs.cpu().contiguous()
                out[base + ".weight_scale_2"] = escala.cpu().reshape(())
                out[base + ".comfy_quant"] = MARCA.clone()
                n_q += 1
            else:
                out[k] = t.cpu().contiguous()
            if i % 50 == 0 or i == len(claves):
                print(f"  {i}/{len(claves)} tensores ({n_q} cuantizados, {n_l} con LoRA) {time.time() - t0:.0f} s")
    print(f"Guardando {salida} ...")
    save_file(out, salida, metadata={"format": "pt", "conversion": "Qwen-Image-2.1 -> NVFP4 nativo ComfyUI (Klem Orchestrator)"
                                     + (f" + LoRA {', '.join(r for r, _ in loras)}" if loras else "")})
    print(f"Listo: {n_q} capas en NVFP4, {n_l} con LoRA, {time.time() - t0:.0f} s")


if __name__ == "__main__":
    args, loras = [], []
    it = iter(sys.argv[1:])
    for a in it:
        if a == "--lora":
            v = next(it, "")
            m = re.match(r"^(.*?):([-\d.]+)$", v)
            loras.append((m.group(1), float(m.group(2))) if m else (v, 1.0))
        else:
            args.append(a)
    if len(args) != 2:
        sys.exit(__doc__)
    main(args[0], args[1], loras)
