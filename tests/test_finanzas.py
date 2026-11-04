"""Libreria de finanzas de la herramienta calcular (orquestador/calc_lib/finanzas.py). Corre con el Python de calculos
(~/ia/venvs/calc, trae pandas); si no esta, se salta."""
import subprocess
import textwrap
from pathlib import Path

import pytest

PY = Path.home() / "ia" / "venvs" / "calc" / "bin" / "python"
LIB = Path(__file__).resolve().parent.parent / "orquestador" / "calc_lib"

VERIFICAR = textwrap.dedent('''
    import numpy_financial as npf, pandas as pd, sys
    import finanzas as fz
    cerca = lambda a, b, tol=1: abs(a - b) <= tol
    # ahorro
    assert fz.valor_futuro(0, 100_000, 0, 10) == 12_000_000
    assert cerca(fz.valor_futuro(1_000_000, 0, 0.05, 1), 1_050_000)
    r = (1.06) ** (1 / 12) - 1
    assert cerca(fz.valor_futuro(500_000, 50_000, 0.06, 5), npf.fv(r, 60, -50_000, -500_000))
    assert abs(fz.tasa_real(0.08, 0.04) - 0.038462) < 1e-5
    assert fz.meses_para_meta(1_200_000, 0, 100_000) == 12
    c = fz.costo_comision(1_000_000, 100_000, 0.07, 0.015, 20)
    assert c["pierdes"] > 0 and 10 < c["pierdes_pct"] < 30
    e = fz.escenarios(0, 100_000, 10)
    assert list(e.escenario) == ["pesimista", "base", "optimista"] and e.saldo_final.is_monotonic_increasing
    # creditos
    assert cerca(fz.cuota(1_000_000, 0.01, 12), 88_848.79, 0.01)
    t = fz.tabla_amortizacion(1_000_000, 0.01, 12)
    assert t.saldo.iloc[-1] == 0 and cerca(t.amortizacion.sum(), 1_000_000, 12)
    k = fz.costo_credito(1_000_000, 88_848.79, 12)
    assert abs(k["tasa_mensual_pct"] - 1.0) < 0.01 and cerca(k["anual_efectiva_pct"], 12.68, 0.01)
    comp = fz.comparar_creditos({"caro": dict(monto_recibido=950_000, cuota=90_000, n=12),
                                 "barato": dict(monto_recibido=1_000_000, cuota=88_849, n=12)})
    assert list(comp.oferta) == ["barato", "caro"]
    # numeros chilenos
    assert fz.numero_cl("$ -12.990") == -12990 and fz.numero_cl("1.234.567") == 1234567
    assert fz.numero_cl("1.234,5") == 1234.5 and fz.numero_cl(15000) == 15000 and fz.numero_cl("12.5") == 12.5
    # cartola con basura arriba, cargos/abonos separados y montos como texto
    filas = [["Banco Ejemplo", None, None, None], ["Cartola historica", None, None, None], [None] * 4,
             ["Fecha", "Descripción", "Cargos ($)", "Abonos ($)"]]
    for mes in ("01", "02", "03"):
        filas += [[f"05/{mes}/2026", "NETFLIX.COM", "$ 9.490", None], [f"10/{mes}/2026", "LIDER EXPRESS LAS CONDES", "45.320", None],
                  [f"15/{mes}/2026", "PAGO REMUNERACION EMPRESA", None, "1.500.000"], [f"20/{mes}/2026", "UBER EATS", "12.990", None],
                  [f"21/{mes}/2026", "UBER TRIP", "5.200", None]]
    pd.DataFrame(filas).to_excel("cartola_prueba.xlsx", header=False, index=False)
    df = fz.leer_cartola("cartola_prueba.xlsx", reglas={"supermercado": r"^nada$", "mi super": r"lider"})
    assert len(df) == 15 and df.monto.sum() == 3 * (1_500_000 - 9_490 - 45_320 - 12_990 - 5_200), df
    cats = dict(zip(df.descripcion, df.categoria))
    assert cats["NETFLIX.COM"] == "suscripciones" and cats["UBER EATS"] == "delivery" and cats["UBER TRIP"] == "transporte"
    assert cats["LIDER EXPRESS LAS CONDES"] == "mi super" and cats["PAGO REMUNERACION EMPRESA"] == "sueldo/ingresos"
    res = fz.resumen_gastos(df)
    assert res.loc["mi super", "promedio_mes"] == 45_320 and "sueldo/ingresos" not in res.index
    s = fz.suscripciones(df)
    assert "netflix com" in set(s.comercio) and s.set_index("comercio").loc["netflix com", "al_ano"] == 9_490 * 12
    assert fz.pesos(1234567.4) == "$1.234.567"
    print("ok")
''')


def test_finanzas(tmp_path):
    if not PY.exists():
        pytest.skip("falta ~/ia/venvs/calc")
    r = subprocess.run([str(PY), "-c", VERIFICAR], cwd=tmp_path, capture_output=True, text=True, timeout=120,
                       env={"PYTHONPATH": str(LIB), "MPLBACKEND": "Agg", "HOME": str(Path.home())})
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stderr[-3000:]


def test_calcular_de_punta_a_punta(orq, tmp_path, monkeypatch):
    """28-10: la herramienta calcular del chat corre Python (con finanzas), muestra la ultima expresion y devuelve los
    graficos y archivos nuevos como adjuntos."""
    if not PY.exists():
        pytest.skip("falta ~/ia/venvs/calc")
    monkeypatch.setitem(orq, "carpeta_ia", lambda clave, sub, cfg=None: tmp_path)
    d = orq["carpeta_calc"]("chat1")
    codigo = ("import finanzas as fz, matplotlib.pyplot as plt\nplt.plot([1, 2]); open('tabla.csv', 'w').write('a')\n"
              "fz.pesos(fz.valor_futuro(0, 100_000, 0, 1))")
    texto, adj = orq["_correr_calc"](codigo, d)
    assert "$1.200.000" in texto and "[codigo 0" in texto
    assert sorted(a["tipo"] for a in adj) == ["archivo", "imagen"] and all(a["url"].startswith("/calc/chat1/") for a in adj)
