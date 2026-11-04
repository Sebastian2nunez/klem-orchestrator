import cajon
from menucito import Menu

caja = cajon.abrir("entrenamiento.cajon")
caja.registrar_esquema("ejercicios", cajon.Esquema({
    "nombre": cajon.Texto(max=60),
    "series": cajon.Entero(min=1),
    "peso_kg": cajon.Decimal(min=0),
    "archivado": cajon.Logico(defecto=False),
}))

menu = Menu("Registro de entrenamiento")


@menu.opcion("Ver ejercicios")
def ver_ejercicios(ctx):
    activos = caja.buscar("ejercicios", donde=lambda r: not r["archivado"])
    ctx.tabla(activos, columnas=["nombre", "series", "peso_kg"])


menu.correr()
caja.cerrar()
