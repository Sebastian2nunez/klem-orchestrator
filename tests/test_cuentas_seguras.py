"""Lo que corre sin preguntar en Windows tiene que ser solo cuentas (orquestador/cuentas_seguras.py)."""
import pytest
from cuentas_seguras import solo_cuentas

CUENTAS = [
    "2 + 2", "import math\nmath.sqrt(2)", "from decimal import Decimal\nDecimal('1.1') * 3", "sum(x * 1.05 for x in [1, 2])",
    "def cuota(m, t, n):\n    return m * t / (1 - (1 + t) ** -n)\ncuota(1_000_000, 0.02, 12)",
    "import datetime\n(datetime.date(2026, 12, 28) - datetime.date(2026, 1, 1)).days",
    "import statistics as st\nprint(f'{st.mean([1, 2]):.2f}'.upper())",
    "total = {}\nfor i in range(3):\n    total[i] = i ** 2\nsorted(total.items())",
]
OTRA_COSA = [
    "import os", "open('x')", "__import__('os')", "eval('1')", "().__class__", "import numpy", "getattr(1, 'x')",
    "import statistics\nstatistics.sys.modules", "from statistics import sys", "from statistics import *",
    "import math as m\nx = m\nx.sin(1)", "import random\nrandom._os", "import calendar\ncalendar.sys", "x = 1\nx.y = 2",
    "(x for x in [1]).gi_frame.f_builtins", "def f(): pass\nf.func_globals", "with open('x') as f: pass", "import os.path",
    "async def f(): pass", "class A: pass", "print(__builtins__)", "from . import x", "1 +",
]


@pytest.mark.parametrize("codigo", CUENTAS)
def test_las_cuentas_corren_sin_preguntar(codigo):
    assert solo_cuentas(codigo)


@pytest.mark.parametrize("codigo", OTRA_COSA)
def test_lo_demas_pregunta(codigo):
    assert not solo_cuentas(codigo)
