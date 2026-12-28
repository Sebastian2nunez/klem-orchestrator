"""Junta orquestador.py y sus partes en un solo archivo, en el orden en que se cargan: lo usa pyflakes para encontrar nombres
sin definir (sueltas, cada parte usa cosas de las anteriores). Uso: python tests/unir_partes.py > unido.py"""
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent / "orquestador"
inicio, _ = (RAIZ / "orquestador.py").read_text(encoding="utf-8").split("PARTES = sorted(", 1)
sys.stdout.reconfigure(encoding="utf-8")
print(inicio + "\n" + "\n\n".join(f.read_text(encoding="utf-8") for f in sorted((RAIZ / "partes").glob("[0-9][0-9]_*.py"))))
