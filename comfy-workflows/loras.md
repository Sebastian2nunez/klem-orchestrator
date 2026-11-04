# LoRAs: una linea por LoRA (o por uso) instalada en ComfyUI\models\loras
# Formato:  archivo | nombre: corto | base: qwen o sdxl | fuerza: 0.8 | palabras: palabras clave | para: cuando usarla
# - nombre: opcional; sirve para usar el MISMO archivo de varias formas (ej una LoRA con 2 personajes).
# - base: para que modelo sirve. Tus workflows: qwen-2.1 (Qwen Image 2.1, generar y editar) y sdxl (WAI Illustrious).
#   OJO: las LoRAs de Qwen Image 1 / 2509 / 2512 (la mayoria en Civitai) NO sirven con Qwen Image 2.1: es otro tamano
#   de modelo. Busca las que digan Qwen Image 2.1, o usa LoRAs de Illustrious con WAI.
# - fuerza: intensidad recomendada (normalmente 0.6 a 1.0).
# - palabras: trigger words (se agregan solas al prompt).
# - En la guia de un workflow puedes poner "loras: nombre:0.8" arriba del --- para que la use siempre.

rem-ram-v1.safetensors | nombre: rem | base: qwen-image-1 | fuerza: 0.9 | palabras: 1girl, rem \(re:zero\), blue hair, blue eyes, short hair, hair ornament, x hair ornament, hair over one eye, maid, roswaal mansion maid uniform, hair ribbon, frills, maid headdress, dress | para: NO SIRVE con Qwen Image 2.1 (es de Qwen Image 1). Para Rem usa WAI sin LoRA
rem-ram-v1.safetensors | nombre: ram | base: qwen-image-1 | fuerza: 0.9 | palabras: 1girl, ram \(re:zero\), pink hair, red eyes, short hair, hair ornament, x hair ornament, hair over one eye, ribbon, maid, roswaal mansion maid uniform, hair ribbon, maid headdress, dress | para: NO SIRVE con Qwen Image 2.1 (es de Qwen Image 1). Para Ram usa WAI sin LoRA
rem-ram-v1.safetensors | nombre: rem-y-ram | base: qwen-image-1 | fuerza: 0.9 | palabras: 2girls, rem \(re:zero\), ram \(re:zero\), twins, blue hair, pink hair, maid, roswaal mansion maid uniform, maid headdress | para: NO SIRVE con Qwen Image 2.1 (es de Qwen Image 1)
