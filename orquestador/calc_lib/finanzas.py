"""Finanzas personales (Chile) para la herramienta `calcular` del chat: funciones PROBADAS (tests/test_finanzas.py)
para que un modelo mediano no calcule de memoria. Uso dentro de calcular:  import finanzas as fz

Cartolas:   df = fz.leer_cartola("~/Descargas/cartola.xlsx")      -> fecha, descripcion, monto (gasto < 0), categoria
            fz.resumen_gastos(df)   fz.suscripciones(df)   fz.grafico_gastos(df)
Ahorro:     fz.valor_futuro(inicial, aporte_mensual, tasa_anual, anos)      fz.tabla_ahorro(...)
            fz.escenarios(inicial, aporte_mensual, anos)                     fz.tasa_real(nominal, inflacion)
            fz.costo_comision(inicial, aporte_mensual, tasa_bruta, comision_anual, anos)
            fz.meses_para_meta(meta, inicial, aporte_mensual, tasa_anual)
Creditos:   fz.cuota(monto, tasa_mensual, n)   fz.tabla_amortizacion(monto, tasa_mensual, n)
            fz.costo_credito(monto_recibido, cuota_mensual, n, pago_inicial=0)  -> tasa mensual, anual efectiva, total pagado
            fz.comparar_creditos({"Banco A": dict(monto_recibido=..., cuota=..., n=...), ...})
Todas las tasas en DECIMAL (5% = 0.05). Montos en pesos."""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

# ---------------------------------------------------------------- ahorro e inversion


def tasa_real(nominal: float, inflacion: float) -> float:
    """Rentabilidad descontando inflacion: (1+n)/(1+i) - 1. Ej. 8% nominal con 4% de IPC = 3,85% real."""
    return (1 + nominal) / (1 + inflacion) - 1


def _mensual(tasa_anual: float) -> float:
    return (1 + tasa_anual) ** (1 / 12) - 1


def valor_futuro(inicial: float, aporte_mensual: float, tasa_anual: float, anos: float) -> float:
    """Saldo final con un monto inicial y aportes a FIN de cada mes, capitalizacion mensual equivalente a tasa_anual."""
    n, r = round(anos * 12), _mensual(tasa_anual)
    if r == 0:
        return inicial + aporte_mensual * n
    return inicial * (1 + r) ** n + aporte_mensual * ((1 + r) ** n - 1) / r


def tabla_ahorro(inicial: float, aporte_mensual: float, tasa_anual: float, anos: int) -> pd.DataFrame:
    """Ano a ano: aportado acumulado, saldo e intereses ganados."""
    filas = []
    for a in range(1, int(anos) + 1):
        saldo = valor_futuro(inicial, aporte_mensual, tasa_anual, a)
        aportado = inicial + aporte_mensual * 12 * a
        filas.append({"ano": a, "aportado": round(aportado), "saldo": round(saldo), "ganancia": round(saldo - aportado)})
    return pd.DataFrame(filas)


def escenarios(inicial: float, aporte_mensual: float, anos: float, tasas: dict | None = None) -> pd.DataFrame:
    """Saldo final en varios escenarios de rentabilidad REAL anual (supuestos, no promesas; ajustarlos al producto).
    Por defecto: pesimista 0%, base 3%, optimista 5% real."""
    tasas = tasas or {"pesimista": 0.0, "base": 0.03, "optimista": 0.05}
    aportado = inicial + aporte_mensual * round(anos * 12)
    return pd.DataFrame([{"escenario": k, "tasa_real_anual": t, "aportado": round(aportado),
                          "saldo_final": round(valor_futuro(inicial, aporte_mensual, t, anos)),
                          "ganancia": round(valor_futuro(inicial, aporte_mensual, t, anos) - aportado)}
                         for k, t in tasas.items()])


def costo_comision(inicial: float, aporte_mensual: float, tasa_bruta: float, comision_anual: float, anos: float) -> dict:
    """Cuanto se come una comision anual (ej. remuneracion de un fondo 1,5%) en pesos al final del plazo."""
    sin = valor_futuro(inicial, aporte_mensual, tasa_bruta, anos)
    con = valor_futuro(inicial, aporte_mensual, (1 + tasa_bruta) * (1 - comision_anual) - 1, anos)
    return {"sin_comision": round(sin), "con_comision": round(con), "pierdes": round(sin - con),
            "pierdes_pct": round((sin - con) / sin * 100, 1) if sin else 0.0}


def meses_para_meta(meta: float, inicial: float, aporte_mensual: float, tasa_anual: float = 0.0) -> int | None:
    """Meses hasta juntar `meta` (None si no se llega en 100 anos)."""
    r, saldo = _mensual(tasa_anual), float(inicial)
    for mes in range(1, 1201):
        saldo = saldo * (1 + r) + aporte_mensual
        if saldo >= meta:
            return mes
    return None


# ---------------------------------------------------------------- creditos


def cuota(monto: float, tasa_mensual: float, n: int) -> float:
    """Cuota fija (sistema frances)."""
    if tasa_mensual == 0:
        return monto / n
    return monto * tasa_mensual / (1 - (1 + tasa_mensual) ** -n)


def tabla_amortizacion(monto: float, tasa_mensual: float, n: int) -> pd.DataFrame:
    c, saldo, filas = cuota(monto, tasa_mensual, n), float(monto), []
    for k in range(1, n + 1):
        interes = saldo * tasa_mensual
        saldo -= c - interes
        filas.append({"cuota_n": k, "cuota": round(c), "interes": round(interes), "amortizacion": round(c - interes),
                      "saldo": round(max(saldo, 0))})
    return pd.DataFrame(filas)


def _tir_mensual(flujos: list[float]) -> float:
    """TIR por biseccion (sin depender de numpy_financial)."""
    def van(r):
        return sum(f / (1 + r) ** t for t, f in enumerate(flujos))
    lo, hi = -0.99, 1.0
    if van(lo) * van(hi) > 0:
        raise ValueError("los flujos no tienen una tasa interna (revisa signos y montos)")
    for _ in range(200):
        mid = (lo + hi) / 2
        if van(lo) * van(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def costo_credito(monto_recibido: float, cuota_mensual: float, n: int, pago_inicial: float = 0.0) -> dict:
    """Costo real de un credito con lo que DE VERDAD recibes y pagas (seguros y gastos incluidos en la cuota o
    descontados del monto). Devuelve tasa mensual, anual efectiva y anual simple (x12; la CAE que informan los bancos
    se calcula a partir de la tasa mensual: comparar siempre con el mismo metodo)."""
    flujos = [monto_recibido - pago_inicial] + [-cuota_mensual] * n
    m = _tir_mensual(flujos)
    total = cuota_mensual * n + pago_inicial
    return {"tasa_mensual_pct": round(m * 100, 3), "anual_efectiva_pct": round(((1 + m) ** 12 - 1) * 100, 2),
            "anual_simple_pct": round(m * 12 * 100, 2), "total_pagado": round(total),
            "costo_total": round(total - monto_recibido)}


def comparar_creditos(ofertas: dict) -> pd.DataFrame:
    """ofertas = {"nombre": {"monto_recibido":..., "cuota":..., "n":..., "pago_inicial": 0}}. Ordena por costo total."""
    filas = []
    for nombre, o in ofertas.items():
        c = costo_credito(o["monto_recibido"], o["cuota"], int(o["n"]), o.get("pago_inicial", 0))
        filas.append({"oferta": nombre, "cuota": round(o["cuota"]), "cuotas": int(o["n"]), **c})
    return pd.DataFrame(filas).sort_values("costo_total").reset_index(drop=True)


# ---------------------------------------------------------------- cartolas

CATEGORIAS = {   # regex sobre la descripcion sin tildes y en minusculas; el orden importa (la primera que calza)
    "sueldo/ingresos": r"remuneracion|sueldo|liquidacion|honorario|abono de nomina|pago proveedores",
    "transferencias": r"transf|traspaso|tef\b|pago a terceros",
    "suscripciones": r"netflix|spotify|disney|hbo|\bmax\b|prime video|amazon prime|youtube|apple\.com|icloud|google (one|play|storage)|"
                     r"steam|playstation|xbox|nintendo|chatgpt|openai|crunchyroll|paramount|star\+|"
                     r"microsoft|office 365|adobe|canva|duolingo|patreon|twitch",
    "delivery": r"rappi|pedidosya|pedidos ya|uber ?eats|justo|cornershop|didi food",
    "supermercado": r"lider|jumbo|unimarc|santa isabel|tottus|acuenta|alvi|mayorista 10|ok market|oxxo|supermerc",
    "transporte": r"uber|didi|cabify|beat|metro|bip|red movilidad|copec|shell|petrobras|aramco|enex|esso|autopista|"
                  r"costanera|vespucio|tag|estacionamiento|parking|turbus|pullman|latam|sky airline|jetsmart",
    "servicios basicos": r"enel|cge|chilquinta|aguas andinas|esval|essbio|nuevosur|metrogas|abastible|lipigas|gasco",
    "telefono/internet": r"entel|movistar|claro|\bwom\b|vtr|mundo pacifico|gtd|telsur|virgin mobile",
    "salud": r"farmacia|cruz verde|salcobrand|ahumada|dr simi|isapre|fonasa|clinica|hospital|medico|dental|laboratorio",
    "comida fuera": r"restaurant|resto|starbucks|mcdonald|burger|kfc|domino|papa john|pizza|sushi|cafe|juan maestro|"
                    r"doggis|tarragona|dunkin|subway|telepizza|fuente de soda",
    "compras": r"falabella|paris|ripley|hites|la polar|mercadolibre|mercado libre|aliexpress|amazon|temu|shein|"
               r"sodimac|easy|ikea|pc factory|lider\.cl|abcdin|tienda",
    "educacion": r"universidad|instituto|colegio|udemy|coursera|platzi|matricula|arancel",
    "seguros": r"seguro|metlife|bci seguros|sura|zurich|chubb|mapfre|hdi",
    "banco/comisiones": r"comision|mantencion|impuesto|interes|cargo por|seguro de desgravamen|linea de credito|avance",
    "efectivo": r"giro|cajero|atm|redbanc",
    "creditos/cuotas": r"cuota|credito|pago tarjeta|pago tc|pac\b",
}


def _norm(t) -> str:
    t = unicodedata.normalize("NFD", str(t)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", t).strip()


def numero_cl(v) -> float:
    """'$ -12.990' / '1.234.567' / '1.234,5' / 12990 -> float (formato chileno: punto de miles, coma decimal)."""
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return np.nan
    if isinstance(v, (int, float, np.integer, np.floating)):
        return float(v)
    s = str(v).strip().replace("$", "").replace(" ", "").replace(" ", "")
    if not s or s in ("-", "--"):
        return np.nan
    negativo = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.strip("-()")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") >= 1 and all(len(p) == 3 for p in s.split(".")[1:]):
        s = s.replace(".", "")
    try:
        return -float(s) if negativo else float(s)
    except ValueError:
        return np.nan


def categorizar(descripcion: str, reglas: dict | None = None) -> str:
    d = _norm(descripcion)
    for fuente in (reglas or {}, CATEGORIAS):            # las propias primero, aunque usen el mismo nombre
        for cat, rx in fuente.items():
            if re.search(rx, d):
                return cat
    return "otros"


def leer_cartola(ruta, hoja=0, reglas: dict | None = None) -> pd.DataFrame:
    """Lee una cartola (xlsx, xls, ods o csv) de cualquier banco: busca la fila de titulos, une cargo/abono y devuelve
    fecha, descripcion, monto (gastos NEGATIVOS, ingresos positivos), mes y categoria. reglas: {"categoria": "regex"}
    propias, que van antes que las de siempre. Revisa el resultado (df.head(), df.categoria.value_counts())."""
    ruta = Path(str(ruta)).expanduser()
    if ruta.suffix.lower() in (".csv", ".txt"):
        crudo = pd.read_csv(ruta, header=None, sep=None, engine="python", dtype=str, encoding_errors="replace")
    else:
        crudo = pd.read_excel(ruta, sheet_name=hoja, header=None, dtype=object)
    claves = ("fecha", "descripcion", "detalle", "glosa", "movimiento", "cargo", "abono", "monto", "giro", "deposito")
    fila_tit = next((i for i in range(min(len(crudo), 60))
                     if sum(any(k in _norm(c) for k in claves) for c in crudo.iloc[i].tolist()) >= 2), None)
    if fila_tit is None:
        raise ValueError("no encontre la fila de titulos (fecha, descripcion, cargo/abono/monto): revisa la planilla")
    df = crudo.iloc[fila_tit + 1:].copy()
    df.columns = [_norm(c) for c in crudo.iloc[fila_tit].tolist()]
    col = lambda *ks: next((c for c in df.columns if any(k in c for k in ks)), None)      # noqa: E731
    c_fecha, c_desc = col("fecha"), col("descripcion", "detalle", "glosa", "movimiento", "concepto")
    c_cargo, c_abono = col("cargo", "giro", "debito"), col("abono", "deposito", "credito")
    c_monto = col("monto", "importe", "valor")
    if not c_fecha or not c_desc or not (c_monto or c_cargo or c_abono):
        raise ValueError(f"columnas no reconocidas: {list(df.columns)}")
    if c_cargo or c_abono:
        cargo = df[c_cargo].map(numero_cl).abs().fillna(0) if c_cargo else 0
        abono = df[c_abono].map(numero_cl).abs().fillna(0) if c_abono else 0
        monto = abono - cargo
    else:
        monto = df[c_monto].map(numero_cl)
    out = pd.DataFrame({"fecha": pd.to_datetime(df[c_fecha], dayfirst=True, errors="coerce"),
                        "descripcion": df[c_desc].astype(str).str.strip(), "monto": pd.to_numeric(monto, errors="coerce")})
    out = out.dropna(subset=["fecha"])
    out = out[out["monto"].fillna(0) != 0].reset_index(drop=True)
    out["mes"] = out["fecha"].dt.to_period("M").astype(str)
    out["categoria"] = out["descripcion"].map(lambda d: categorizar(d, reglas))
    return out


def resumen_gastos(df: pd.DataFrame, sin: tuple = ("transferencias", "sueldo/ingresos", "creditos/cuotas")) -> pd.DataFrame:
    """Gasto por categoria y mes (positivo), con total y promedio mensual, de mayor a menor. Por defecto deja fuera
    transferencias, ingresos y pagos de tarjeta/creditos (para no contar dos veces): revisalos aparte."""
    g = df[(df["monto"] < 0) & (~df["categoria"].isin(sin))].copy()
    g["gasto"] = -g["monto"]
    t = g.pivot_table(index="categoria", columns="mes", values="gasto", aggfunc="sum", fill_value=0)
    t["promedio_mes"] = t.mean(axis=1)
    t["total"] = t.drop(columns="promedio_mes").sum(axis=1)
    t = t.sort_values("total", ascending=False).round(0)
    t["pct"] = (t["total"] / t["total"].sum() * 100).round(1)
    return t


def suscripciones(df: pd.DataFrame, min_meses: int = 2, tolerancia: float = 0.15) -> pd.DataFrame:
    """Cobros que se repiten en distintos meses con monto parecido (suscripciones y cargos fijos que se olvidan)."""
    g = df[df["monto"] < 0].copy()
    g["comercio"] = g["descripcion"].map(lambda d: re.sub(r"[\d\W_]+", " ", _norm(d)).strip()[:30])
    filas = []
    for comercio, x in g.groupby("comercio"):
        if x["mes"].nunique() >= min_meses:
            m = -x["monto"]
            if m.std(ddof=0) <= tolerancia * m.mean():
                filas.append({"comercio": comercio, "meses": x["mes"].nunique(), "monto_tipico": round(m.median()),
                              "al_ano": round(m.median() * 12), "categoria": x["categoria"].iloc[0]})
    return pd.DataFrame(filas, columns=["comercio", "meses", "monto_tipico", "al_ano", "categoria"]) \
        .sort_values("al_ano", ascending=False).reset_index(drop=True)


def grafico_gastos(df: pd.DataFrame, titulo: str | None = None):
    """Barras horizontales del gasto promedio mensual por categoria (sale en el chat)."""
    import matplotlib.pyplot as plt
    r = resumen_gastos(df)["promedio_mes"].sort_values()
    fig, ax = plt.subplots(figsize=(8, max(3, 0.4 * len(r))))
    ax.barh(r.index, r.values, color="#3b6ea5")
    for i, v in enumerate(r.values):
        ax.text(v, i, f" ${v:,.0f}".replace(",", "."), va="center", fontsize=9)
    ax.set_xlabel("Gasto promedio mensual ($)")
    ax.set_title(titulo or f"En que se va la plata (promedio de {df['mes'].nunique()} meses)")
    ax.spines[["top", "right"]].set_visible(False)
    return fig


def pesos(v: float) -> str:
    """12345.6 -> '$12.346' (formato chileno)."""
    return f"${v:,.0f}".replace(",", ".")
