"""Parte de orquestador.py: los archivos personales del usuario (Descargas, Documentos, Escritorio...) en SOLO LECTURA,
en todos los chats. 28-10: por voz pidio "mi curriculum esta en Descargas (un .zip), analizalo" y Klem no tenia como
verlo (las herramientas de archivos solo ven las carpetas de programador.json): le pedia que lo "subiera".
Lee texto, PDF (pdftotext), Word / OpenDocument (el XML de adentro) y .zip (lee lo de adentro sin descomprimir).
Dos herramientas nomas (buscar_mis_archivos, leer_mi_archivo): con muchas, el modelo rapido se enreda.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.
La parte 15 las agrega a cada chat y las despacha."""

CARPETAS_PERSONALES = ("Descargas", "Documentos", "Escritorio", "Imágenes", "Música", "Vídeos",
                       "Downloads", "Documents", "Desktop", "Pictures")
MIS_ARCHIVOS_MAX = 14000                  # caracteres que se le devuelven al modelo por lectura
EXT_TEXTO = {".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".html", ".htm", ".log", ".srt", ".vtt", ".ini", ".cfg",
             ".conf", ".yaml", ".yml", ".toml", ".py", ".js", ".ts", ".sh", ".gd", ".cs", ".css", ".sql", ".rtf"}

ESQ_MIS_ARCHIVOS = [
    _esq("buscar_mis_archivos", "Busca en las carpetas personales del usuario (Descargas, Documentos, Escritorio, "
         "Imagenes...), los mas recientes primero. Si el usuario habla de un archivo suyo (curriculum, PDF, .zip, "
         "\"lo deje en descargas\"), buscalo TU con esto: nunca le pidas que lo suba.",
         {"nombre": {"type": "string", "description": "parte del nombre (vacio = los ultimos archivos)"}}, []),
    _esq("leer_mi_archivo", "Lee un archivo personal del usuario (solo lectura): texto, PDF, Word (.docx), .odt, Excel "
         "(.xlsx/.xls/.ods, p. ej. cartolas del banco) y .zip "
         "(lee los documentos de adentro). Usa la ruta que dio buscar_mis_archivos.",
         {"ruta": _S, "dentro": {"type": "string", "description": "opcional, en un .zip: el archivo de adentro"}},
         ["ruta"]),
]


def carpetas_personales() -> list[Path]:
    """Las que existen. "misCarpetas" en orquestador.json las cambia (rutas absolutas o relativas a ~)."""
    nombres = leer_config().get("misCarpetas") or [*(plataforma.carpetas_conocidas() if WINDOWS else []), *CARPETAS_PERSONALES]
    salida = []
    for n in nombres:
        p = (Path.home() / str(n)).expanduser().resolve()
        if p.is_dir() and p != Path.home().resolve() and p not in salida:
            salida.append(p)
    return salida


def _bajo_home(c: Path, raices: list[Path]) -> tuple[str, ...]:
    """Las partes de la ruta bajo la carpeta del usuario (en Windows, Documentos o Descargas pueden vivir en otro disco)."""
    for base in [Path.home(), Path.home().resolve(), *raices]:
        if c == base or base in c.parents:
            return c.relative_to(base).parts
    return c.parts


def _corta(p: Path) -> str:
    """Relativa a la carpeta del usuario, con / (o entera, si esa carpeta personal vive en otro disco)."""
    return p.relative_to(Path.home()).as_posix() if Path.home() in p.parents else p.as_posix()


def _mi_ruta(ruta: str) -> Path:
    """Ruta dentro de una carpeta personal (los enlaces se resuelven antes de mirar: no se sale por un symlink)."""
    raices = carpetas_personales()
    texto = str(ruta or "").strip().strip('"')
    if not texto:
        raise ValueError("falta la ruta")
    p = Path(texto).expanduser()
    candidatos = [p] if p.is_absolute() else [Path.home() / p] + [r / p for r in raices]
    for c in candidatos:
        c = c.resolve()
        if any(c == r or r in c.parents for r in raices) and not any(x.startswith(".") for x in _bajo_home(c, raices)):
            if c.exists():
                return c
    raise ValueError(f"'{texto}' no esta en tus carpetas personales ({', '.join(r.name for r in raices)}). "
                     "Usa buscar_mis_archivos para encontrar la ruta.")


def _tamano(n: int) -> str:
    return f"{n / 2**20:.1f} MB" if n >= 2**20 else f"{max(1, n // 1024)} KB"


def buscar_mis_archivos(nombre: str = "") -> str:
    """Por nombre (cualquiera de las palabras). Si nada calza, igual muestra los mas recientes: 28-10, el modelo busco
    "curriculum", el archivo era "CV-2026...zip" y se rindio preguntando el nombre."""
    patron = _sin_tildes(str(nombre or "").lower().strip())
    palabras = [w for w in re.split(r"[\s,;]+", patron) if len(w) >= 2]
    todos, vistos = [], []
    for raiz in carpetas_personales():
        for p in raiz.rglob("*"):
            rel = p.relative_to(raiz)
            if len(rel.parts) > 4 or any(x.startswith(".") for x in rel.parts) or not p.is_file():
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            todos.append((st.st_mtime, st.st_size, p))
            if not palabras or any(w in _sin_tildes(str(rel).lower()) for w in palabras):
                vistos.append(todos[-1])
            if len(todos) > 5000:
                break
    aviso = ""
    if not vistos:
        if not todos:
            return f"Las carpetas personales estan vacias: {', '.join(str(r) for r in carpetas_personales())}"
        todos.sort(reverse=True)
        aviso, vistos = f"Ninguno se llama como '{nombre}'. Estos son los mas recientes (mira si es alguno):\n", todos[:15]
    vistos.sort(reverse=True)
    lineas = [f"{_corta(p)}  ({_tamano(t)}, {time.strftime('%d-%m-%Y %H:%M', time.localtime(m))})"
              for m, t, p in vistos[:30]]
    extra = f"\n(y {len(vistos) - 30} mas: afina el nombre)" if len(vistos) > 30 else ""
    return aviso + "Rutas relativas a la carpeta del usuario, mas recientes primero:\n" + "\n".join(lineas) + extra


def _sin_tildes(t: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


def _xml_a_texto(xml: bytes, parrafo: str) -> str:
    t = xml.decode("utf-8", errors="replace").replace(parrafo, "\n")
    import html as _html
    t = _html.unescape(re.sub(r"<[^>]+>", "", t))
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def _texto_de(nombre: str, datos: bytes) -> str:
    """El texto de un documento (por su extension). Lanza ValueError si no se puede leer como texto."""
    import io
    import zipfile
    ext = Path(nombre).suffix.lower()
    if ext == ".pdf":
        if shutil.which("pdftotext") or not WINDOWS:
            r = subprocess.run(["pdftotext", "-enc", "UTF-8", "-", "-"], input=datos, capture_output=True, timeout=60)
        elif PY_CALC.exists():                   # Windows no trae pdftotext: lo lee pypdf, del Python de calculos
            r = subprocess.run([str(PY_CALC), "-I", "-X", "utf8", "-c", LEER_PDF], input=datos, capture_output=True, timeout=120)
        else:
            raise ValueError(f"para leer PDF falta el Python de calculos ({plataforma.instalador('calc')})")
        texto = r.stdout.decode("utf-8", errors="replace").strip()
        if not texto:
            raise ValueError("el PDF no trae texto (es una imagen escaneada)")
        if len(texto) > 1500 and not re.search(r"f[il]|\ufb01|\ufb02", texto):
            # 28-10, CV del usuario (LaTeX con fuentes Type 3 sin tabla de texto): pdftotext pierde las ligaduras y
            # "Perfil" sale "Perl", "Certificate" sale "Certicate". Los filtros de CV (ATS) lo leen igual de mal.
            texto = ("(Aviso: este PDF tiene fuentes sin tabla de texto y se pierden las letras 'fi' y 'fl': 'Perl' = "
                     "'Perfil', 'Certicaciones' = 'Certificaciones', 'coeciente' = 'coeficiente'. No es un error del "
                     "autor al escribir, pero los programas que leen el PDF, como los filtros de CV, lo leen asi.)\n" + texto)
        return texto
    if ext in (".xlsx", ".xlsm", ".xls", ".ods"):
        return _planilla_a_texto(ext, datos)
    if ext in (".docx", ".odt", ".pptx", ".odp"):
        with zipfile.ZipFile(io.BytesIO(datos)) as z:
            if ext == ".docx":
                return _xml_a_texto(z.read("word/document.xml"), "</w:p>")
            if ext == ".pptx":
                diapos = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                                key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
                return "\n\n".join(f"[diapositiva {i}]\n" + _xml_a_texto(z.read(n), "</a:p>") for i, n in enumerate(diapos, 1))
            return _xml_a_texto(z.read("content.xml"), "</text:p>")
    if ext in EXT_TEXTO or (b"\0" not in datos[:4096] and ext not in (".zip", ".rar", ".7z", ".exe", ".iso")):
        return datos.decode("utf-8", errors="replace")
    raise ValueError(f"no se leer archivos {ext or 'sin extension'} como texto")


LEER_PDF = r"""
import io, sys, pypdf
for p in pypdf.PdfReader(io.BytesIO(sys.stdin.buffer.read())).pages:
    print(p.extract_text() or "")
"""
LEER_PLANILLA = r"""
import sys, pandas as pd
hojas = pd.read_excel(sys.argv[1], sheet_name=None, header=None)
for n, df in hojas.items():
    df = df.dropna(how="all").dropna(axis=1, how="all")
    print(f"[hoja '{n}': {len(df)} filas x {df.shape[1]} columnas" + (", se muestran las primeras 300]" if len(df) > 300 else "]"))
    print(df.head(300).to_csv(index=False, header=False))
"""


def _planilla_a_texto(ext: str, datos: bytes) -> str:
    """Excel / OpenDocument a texto (CSV por hoja) con el Python de calculos (parte 26: pandas + openpyxl/xlrd/odfpy).
    28-10: las cartolas de los bancos vienen en .xlsx o .xls."""
    py = globals().get("PY_CALC")
    if not py or not Path(py).exists():
        raise ValueError("falta el Python de calculos (~/ia/venvs/calc) para leer planillas")
    import tempfile
    with tempfile.TemporaryDirectory(prefix="klem-planilla-") as d:      # Windows no deja que otro abra un temporal abierto
        f = Path(d) / f"planilla{ext}"
        f.write_bytes(datos)
        r = subprocess.run([str(py), "-I", "-X", "utf8", "-c", LEER_PLANILLA, str(f)], capture_output=True, timeout=120)
    if r.returncode:
        raise ValueError("no pude abrir la planilla: " + r.stderr.decode("utf-8", "replace").strip().splitlines()[-1][:200])
    return (r.stdout.decode("utf-8", "replace").strip()
            + "\n(Para sumar, filtrar o graficar esta planilla usa calcular con pandas: pd.read_excel(ruta).)")


def leer_mi_archivo(ruta: str, dentro: str = "") -> str:
    import zipfile
    p = _mi_ruta(ruta)
    if p.is_dir():
        return buscar_mis_archivos(_corta(p))
    if p.stat().st_size > 200 * 2**20:
        return f"{p.name} pesa {_tamano(p.stat().st_size)}: es demasiado grande para leerlo."
    rel = _corta(p)
    if p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p) as z:
            miembros = [i for i in z.infolist() if not i.is_dir() and not Path(i.filename).name.startswith(".")]
            if dentro:
                elegidos = [i for i in miembros if i.filename == dentro or Path(i.filename).name == dentro]
                if not elegidos:
                    return f"{rel} no tiene '{dentro}'. Adentro: " + ", ".join(i.filename for i in miembros[:50])
            else:
                elegidos = miembros
            partes = [f"{rel} trae {len(miembros)} archivos: " + ", ".join(i.filename for i in miembros[:50])]
            resto = MIS_ARCHIVOS_MAX
            for i in elegidos[:20]:
                if resto < 500:
                    partes.append(f"(no alcance a leer el resto: pide uno con dentro=)")
                    break
                if i.file_size > 50 * 2**20:
                    partes.append(f"--- {i.filename}: muy grande ({_tamano(i.file_size)})")
                    continue
                try:
                    texto = _texto_de(i.filename, z.read(i)).strip()
                except Exception as e:
                    partes.append(f"--- {i.filename}: no lo pude leer ({e})")
                    continue
                cuota = max(500, min(resto, MIS_ARCHIVOS_MAX // max(1, min(len(elegidos), 20)) * 2))
                partes.append(f"--- {i.filename}\n{texto[:cuota]}" + ("\n(...recortado)" if len(texto) > cuota else ""))
                resto -= min(len(texto), cuota)
            return "\n\n".join(partes)
    try:
        texto = _texto_de(p.name, p.read_bytes())
    except Exception as e:
        return f"No pude leer {rel}: {e}"
    if len(texto) > MIS_ARCHIVOS_MAX:
        texto = texto[:MIS_ARCHIVOS_MAX] + f"\n(...recortado: tiene {len(texto)} caracteres)"
    return f"--- {rel}\n{texto}"


async def herramienta_mis_archivos(nombre: str, a: dict) -> str:
    try:
        if nombre == "buscar_mis_archivos":
            return await asyncio.to_thread(buscar_mis_archivos, str(a.get("nombre") or ""))
        return await asyncio.to_thread(leer_mi_archivo, str(a.get("ruta") or ""), str(a.get("dentro") or ""))
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        return f"Error: {e}"
    except Exception as e:                              # zip roto, etc.
        return f"Error: {type(e).__name__}: {e}"
