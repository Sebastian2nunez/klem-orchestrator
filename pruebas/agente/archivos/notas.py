def promedio_aprobadas(notas):
    total = 0
    for n in notas:
        if n > 4.0:
            total += n
    return total / len([n for n in notas if n > 4.0])


def mejor_nota(notas):
    if not notas:
        return None
    return max(notas)
