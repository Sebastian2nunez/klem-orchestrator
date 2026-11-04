from notas import promedio_aprobadas, mejor_nota


def test_incluye_el_cuatro():
    assert promedio_aprobadas([4.0, 5.0]) == 4.5


def test_sin_aprobadas_devuelve_cero():
    assert promedio_aprobadas([2.0, 3.5]) == 0


def test_lista_vacia_devuelve_cero():
    assert promedio_aprobadas([]) == 0


def test_mejor_nota():
    assert mejor_nota([3.0, 6.5, 5.0]) == 6.5
