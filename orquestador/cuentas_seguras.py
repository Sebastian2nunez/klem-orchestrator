"""Decide si un codigo de la herramienta "calcular" es SOLO cuentas: asi corre sin preguntar donde no hay encierro (Windows).

No busca lo peligroso (siempre se escapa algo): deja pasar una lista corta de cosas y rechaza todo lo demas. Lo rechazado
no se pierde, solo pide permiso antes de correr. Permite aritmetica, listas, funciones propias y unos pocos modulos de la
biblioteca estandar que no tocan archivos, red ni procesos; nada de atributos con guion bajo ni modulos dentro de modulos
(statistics.sys.modules... llega a todo)."""
from __future__ import annotations

import ast



def _publicos(nombre: str) -> set[str]:
    """Lo que un modulo ofrece a proposito, sin los modulos que el mismo importa."""
    import importlib
    import types
    m = importlib.import_module(nombre)
    todos = getattr(m, "__all__", None) or dir(m)
    return {n for n in todos if not n.startswith("_") and not isinstance(getattr(m, n, None), types.ModuleType)}


MODULOS = ("math", "cmath", "statistics", "decimal", "fractions", "datetime", "calendar", "itertools", "random")
FUNCIONES = {"abs", "all", "any", "bin", "bool", "complex", "dict", "divmod", "enumerate", "filter", "float", "format",
             "frozenset", "hex", "int", "isinstance", "len", "list", "map", "max", "min", "oct", "pow", "print", "range",
             "repr", "reversed", "round", "set", "slice", "sorted", "str", "sum", "tuple", "zip", "True", "False", "None",
             "Exception", "ValueError", "ZeroDivisionError", "TypeError", "KeyError", "IndexError", "StopIteration"}


def _atributos() -> set[str]:
    """Metodos y datos publicos de los tipos con que se hacen cuentas. Es una lista y no "todo menos lo malo" porque hay
    caminos sin guion bajo hacia afuera: (x for x in y).gi_frame.f_builtins."""
    import datetime
    import decimal
    import fractions
    import statistics
    tipos = (str, list, dict, set, frozenset, tuple, int, float, complex, range, decimal.Decimal, decimal.Context,
             fractions.Fraction, statistics.NormalDist, datetime.date, datetime.datetime, datetime.time, datetime.timedelta,
             datetime.timezone)
    return {a for t in tipos for a in dir(t) if not a.startswith("_")}


ATRIBUTOS = _atributos()
_NODOS_NO = (ast.AsyncFunctionDef, ast.AsyncFor, ast.AsyncWith, ast.Await, ast.ClassDef, ast.Global, ast.Nonlocal, ast.With,
             ast.Delete)


def solo_cuentas(codigo: str) -> bool:
    """True solo si TODO el codigo esta en la lista. Ante la duda, False."""
    try:
        arbol = ast.parse(codigo)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    alias: dict[str, str] = {}                   # nombre en el codigo -> modulo
    propios: set[str] = set()                    # variables, funciones y argumentos que define el codigo
    nodos = list(ast.walk(arbol))
    for n in nodos:
        if isinstance(n, _NODOS_NO):
            return False
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name not in MODULOS:
                    return False
                alias[a.asname or a.name] = a.name
        elif isinstance(n, ast.ImportFrom):
            if n.level or n.module not in MODULOS or any(a.name == "*" or a.name not in _publicos(n.module) for a in n.names):
                return False
            propios |= {a.asname or a.name for a in n.names}
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            propios.add(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.ExceptHandler)):
            propios.add(n.name or "e")
        elif isinstance(n, ast.arg):
            propios.add(n.arg)
        elif isinstance(n, (ast.MatchAs, ast.MatchStar, ast.MatchMapping)):
            return False
    if set(alias) & propios or any(x.startswith("_") and x != "_" for x in propios | set(alias)):
        return False
    bases_modulo = set()
    for n in nodos:
        if isinstance(n, ast.Attribute):
            if n.attr.startswith("_") or not isinstance(n.ctx, ast.Load):
                return False
            if isinstance(n.value, ast.Name) and n.value.id in alias:
                bases_modulo.add(id(n.value))
                if n.attr not in _publicos(alias[n.value.id]):
                    return False
            elif n.attr not in ATRIBUTOS:
                return False
    for n in nodos:
        if isinstance(n, ast.Name) and id(n) not in bases_modulo:
            if n.id in alias or n.id not in propios and n.id not in FUNCIONES:      # un modulo suelto podria pasarse a otra cosa
                return False
    return True
