"""Parte de orquestador.py: herramienta `calcular` del chat propio (Python de verdad, en todos los chats).

28-10: para finanzas (y cualquier cuenta) los modelos locales se equivocan sumando de cabeza. La herramienta Python
existia solo en Open WebUI (que el usuario no usa) y apuntaba a un venv que en Linux no existia. Aqui:
- corre el codigo con ~/ia/venvs/calc (numpy, pandas, matplotlib, openpyxl/xlrd/odfpy para Excel, scipy, sympy,
  numpy-financial, yfinance, duckdb) ENCERRADO como los comandos (encierro.py: escribe solo en su carpeta, /tmp y
  caches; puede LEER los archivos del usuario, p. ej. ~/Descargas/cartola.xlsx);
- como una consola: muestra la ultima expresion; los graficos de matplotlib salen como imagen en el chat y los
  archivos que cree (xlsx, csv...) como descarga (/calc/...);
- una carpeta por chat (calcDir/<chat>): lo guardado en un paso (un CSV limpio) sirve en el siguiente.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

PY_CALC = python_de(IA_BASE / "venvs" / "calc") if WINDOWS else Path.home() / "ia" / "venvs" / "calc" / "bin" / "python"
CALC_LIB = AQUI / "calc_lib"          # finanzas.py: funciones probadas (tests/test_finanzas.py) para no calcular de memoria
EJECUTOR_CALC = r'''
import ast, os, sys
os.environ.setdefault("MPLBACKEND", "Agg")
fuente = open("_codigo.py", encoding="utf-8").read()
arbol = ast.parse(fuente)
if arbol.body and isinstance(arbol.body[-1], ast.Expr):      # como una consola: muestra la ultima expresion
    ultima = arbol.body.pop()
    arbol.body.append(ast.Expr(ast.Call(ast.Name("__mostrar", ast.Load()), [ultima.value], [])))
    ast.fix_missing_locations(arbol)
def __mostrar(v):
    if v is not None:
        try:
            import pandas as pd
            pd.set_option("display.width", 160); pd.set_option("display.max_columns", 30)
        except Exception:
            pass
        print(v if isinstance(v, str) else repr(v) if not hasattr(v, "to_string") else v.to_string(max_rows=60))
g = {"__name__": "__main__", "__mostrar": __mostrar}
exec(compile(arbol, "codigo", "exec"), g)
try:
    import matplotlib.pyplot as plt
    for i, n in enumerate(plt.get_fignums()):
        plt.figure(n).savefig(f"_grafico_{i + 1}.png", dpi=110, bbox_inches="tight")
except Exception:
    pass
'''

from cuentas_seguras import solo_cuentas  # noqa: E402
ESQ_CALCULAR = _esq(
    "calcular", "Ejecuta Python para cuentas EXACTAS (nunca calcules de cabeza sumas, intereses, cuotas, porcentajes o "
    "fechas), tablas, estadisticas, graficos (matplotlib: salen en el chat) y leer Excel/CSV del usuario (pandas: "
    "pd.read_excel('~/Descargas/cartola.xlsx')). Trae numpy, pandas, matplotlib, scipy, sympy, numpy_financial (VAN, "
    "TIR), yfinance (precios de mercado), duckdb (SQL) y `import finanzas as fz` (PROBADA: fz.leer_cartola, "
    "fz.resumen_gastos, fz.suscripciones, fz.valor_futuro(inicial, aporte_mensual, tasa_anual, anos), fz.escenarios, "
    "fz.costo_comision, fz.cuota(monto, tasa_mensual, n), fz.costo_credito, fz.comparar_creditos; help(fz) lista todo). Muestra la ultima expresion, como una consola; lo que "
    "guardes (to_excel, to_csv) se puede descargar y sirve en la siguiente llamada.",
    {"codigo": {"type": "string", "description": "codigo Python completo"}}, ["codigo"])


def carpeta_calc(chat_id: str) -> Path:
    d = carpeta_ia("calcDir", "calc/trabajo") / re.sub(r"[^A-Za-z0-9_-]", "_", chat_id or "suelto")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _correr_calc(codigo: str, d: Path, aprobado: bool = False) -> tuple[str, list[dict]]:
    """Corre el codigo en d (encerrado, salvo que una persona o cuentas_seguras lo aprobaran). Devuelve (texto para el
    modelo, adjuntos nuevos)."""
    py = PY_CALC
    if not py.exists() and WINDOWS and solo_cuentas(codigo):
        py = Path(plataforma.python_actual())    # sin instalar nada: las cuentas simples solo usan la biblioteca estandar
    if not py.exists() and WINDOWS:
        return f"Error: falta el Python de calculos. Se instala con {plataforma.instalador('calc')}", []
    if not py.exists():
        return ("Error: falta el Python de calculos (~/ia/venvs/calc). Instalar: python3 -m venv ~/ia/venvs/calc && "
                "~/ia/venvs/calc/bin/pip install numpy pandas matplotlib openpyxl xlrd odfpy scipy sympy "
                "numpy-financial yfinance duckdb"), []
    for viejo in d.glob("_grafico_*.png"):
        viejo.unlink(missing_ok=True)
    antes = {f: f.stat().st_mtime for f in d.iterdir() if f.is_file()}
    (d / "_codigo.py").write_text(codigo, encoding="utf-8")
    (d / "_ejecutor.py").write_text(EJECUTOR_CALC, encoding="utf-8")
    hc = _hc()
    esp = hc.Espacio([str(d)])
    esp.maximo = 12000
    if WINDOWS:
        q = lambda x: "'" + str(x).replace("'", "''") + "'"
        linea = f"$env:PYTHONPATH = {q(CALC_LIB)}; & {q(py)} -X utf8 _ejecutor.py"
    else:
        linea = f"MPLCONFIGDIR=/tmp/klem-mpl PYTHONPATH='{CALC_LIB}' '{py}' _ejecutor.py"
    salida = esp.ejecutar(linea, str(d), encerrar=not aprobado)
    adjuntos, nuevos = [], []
    sub = d.name
    for f in sorted(d.iterdir()):
        if not f.is_file() or (f.name.startswith("_") and not f.name.startswith("_grafico_")):
            continue
        if f.name.startswith("_grafico_"):
            nombre = f"{sub}_{int(time.time())}_{f.name.lstrip('_')}"
            f.rename(d / nombre)
            adjuntos.append({"tipo": "imagen", "nombre": nombre, "url": f"/calc/{sub}/{nombre}"})
        elif f not in antes or f.stat().st_mtime > antes[f]:
            nuevos.append(f.name)
            adjuntos.append({"tipo": "archivo", "nombre": f.name, "url": f"/calc/{sub}/{f.name}"})
    extra = ""
    if adjuntos:
        extra = "\n[" + ", ".join(
            (f"grafico {a['nombre']} (el usuario ya lo ve en el chat)" if a["tipo"] == "imagen"
             else f"archivo {a['nombre']} (descarga: {a['url']})") for a in adjuntos) + "]"
    return salida + extra, adjuntos


async def herramienta_calcular(ctx, a: dict) -> tuple[str, list]:
    codigo = str(a.get("codigo") or "").strip()
    if not codigo:
        return "Error: falta el codigo", []
    aprobado = False
    if hc_exige_permiso():                       # Windows, sin encierro: las cuentas puras pasan solas, lo demas pregunta
        if not solo_cuentas(codigo) and not await ctx.pedir_permiso("Ejecutar Python", codigo):
            return ("El usuario no aprobo el codigo. Si alcanza con cuentas simples, usa solo math, statistics, decimal, "
                    "fractions, datetime o calendar: eso corre sin preguntar."), []
        aprobado = True
    ctx.aviso("Calculando en Python")
    return await asyncio.to_thread(_correr_calc, codigo, carpeta_calc(ctx.chat.get("id", "")), aprobado)
