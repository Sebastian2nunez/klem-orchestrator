# Python

- Verificar sintaxis rapido: `python3 -m py_compile archivo.py` (corre sin confirmacion).
- Tests: `python3 -m pytest -q` (si el proyecto usa pytest). Para un test: `python3 -m pytest -q ruta::nombre`.
- Antes de importar una libreria, revisa requirements.txt / pyproject.toml; si falta, dile al usuario o instala en el
  venv del proyecto, nunca en el Python global sin preguntar.
- Errores: lee el traceback de abajo hacia arriba; la ultima linea es el error, la ultima linea "File ..." de TU codigo
  es donde mirar.
- Rutas: usa `pathlib.Path` (`base / "carpeta" / "archivo"`), no armes rutas pegando strings.
- Archivos de texto: abre siempre con `encoding="utf-8"`.
- Async: no mezcles `asyncio.run` dentro de un loop que ya corre (FastAPI, Open WebUI).
- Estilo: el del archivo que editas; no reformatees codigo que no cambias.
