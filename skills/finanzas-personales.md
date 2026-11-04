# Finanzas personales (Chile): analizar cartolas y gastos, presupuesto, deudas y creditos, ahorro e impuestos

Para ordenar la plata propia: en que se va (cartolas), presupuesto, deudas y creditos, fondo de emergencia, boletas e
impuestos. Donde invertir: inversiones-personales. Planillas con formulas: excel. Programas de mercado: analisis-financiero.
Sigue el procedimiento que corresponda EN ORDEN y termina SIEMPRE con recomendaciones concretas.

## Reglas que no se rompen
1. **Toda cuenta con la herramienta calcular** (`import finanzas as fz`, funciones probadas). Nunca sumes ni calcules
   intereses o porcentajes de cabeza. Copia los numeros del resultado, no los redondees de memoria.
2. **Cifras legales y de mercado: buscalas con fecha y fuente** (investigar): tramos de impuesto y valor UTM (sii.cl),
   UF/dolar/IPC (mindicador.cl/api o bcentral.cl), tasas maximas y CAE (cmfchile.cl), retencion de boletas (sii.cl),
   comisiones de AFP (spensiones.cl). Lo de esta guia son criterios, no cifras vigentes.
3. **Los archivos del usuario los buscas tu**: buscar_mis_archivos("cartola"), ("estado de cuenta"), ("liquidacion").
   Nunca le pidas que los suba.
4. **Recomienda**: cada analisis termina con 3-5 acciones concretas con monto y fecha ("cancelar X: ahorras $Y al ano",
   "transferir $Z el dia de pago a..."). Ordenadas por impacto en pesos.
5. Separa dato (de la cartola o la fuente), calculo (de calcular) y opinion (tu recomendacion).

## Procedimiento A: "¿en que se me va la plata?" (cartolas)
```python
import finanzas as fz
df = fz.leer_cartola("~/Descargas/cartola.xlsx")      # xlsx, xls, ods o csv; varias: pd.concat de cada una
print(len(df), df.fecha.min(), df.fecha.max()); df.head(10)       # 1) revisa que leyo bien
df.categoria.value_counts()                                        # 2) cuanto quedo en "otros"
```
3. Si "otros" es mas de ~15% del gasto: mira esas descripciones (`df[df.categoria=="otros"].descripcion.value_counts()`)
   y agrega reglas: `fz.leer_cartola(ruta, reglas={"mascotas": r"veterinaria|petco", "arriendo": r"arriendo"})`.
4. `fz.resumen_gastos(df)` (por categoria y mes, sin transferencias, ingresos ni pagos de tarjeta para no contar
   dos veces), `fz.suscripciones(df)` (cobros que se repiten), `fz.grafico_gastos(df)` (sale en el chat).
5. Si hay tarjeta de credito aparte, el pago de la tarjeta en la cuenta corriente NO es un gasto: analiza el estado
   de cuenta de la tarjeta (sus compras) y excluye el pago, o se cuenta dos veces.
6. Ofrece el detalle en Excel: `fz.resumen_gastos(df).to_excel("resumen.xlsx")` (queda para descargar).
7. Respuesta: total gastado por mes y promedio; top 5 categorias (monto y %); suscripciones con su costo AL ANO;
   gastos que subieron vs el mes anterior; y las recomendaciones con el ahorro en pesos de cada una.

## Procedimiento B: presupuesto
1. Ingreso liquido mensual real (de la liquidacion o la cartola, no el bruto).
2. Gastos fijos (arriendo, servicios, deudas, suscripciones), variables (de la cartola, promedio de 3 meses) y ahorro.
3. Punto de partida 50/30/20 (necesidades / gustos / ahorro y deudas); compararlo con lo real (calcular) y ajustar.
4. Entregar: tabla categoria | real | propuesto | diferencia, y la regla de oro: el ahorro se transfiere
   AUTOMATICO el dia de pago, no "lo que sobre".

## Procedimiento C: deudas y creditos
1. Lista de deudas: saldo, cuota, cuotas que faltan y tasa o CAE. Si no sabe la tasa:
   `fz.costo_credito(monto_recibido, cuota, n)` la calcula desde lo que recibio y paga.
2. Comparar ofertas de credito SIEMPRE por costo total y tasa del mismo metodo, nunca por la cuota:
   `fz.comparar_creditos({"Banco A": dict(monto_recibido=..., cuota=..., n=...), "Banco B": ...})`.
   Ojo con seguros y gastos: el monto recibido es lo que llega a la cuenta.
3. Orden de pago: avalancha (mayor tasa primero, ahorra mas) vs bola de nieve (menor saldo primero, motiva):
   calcular ambos con sus numeros y recomendar uno.
4. Prepago o refinanciar: comparar intereses que se ahorran contra la comision de prepago (preguntar o buscar).
5. Señales de alarma que se dicen directo: pagar el minimo de la tarjeta, avances en efectivo, linea de credito
   usada todos los meses, deudas que suman mas del ~35-40% del ingreso liquido.

## Procedimiento D: fondo de emergencia y metas
- Meta: 3-6 meses de GASTOS (no de sueldo; 6 o mas si es independiente, a honorarios o esta sin trabajo), calculada
  con calcular: `meta = gasto_mensual * meses`. Si la cartola parece incompleta (no hay arriendo, servicios ni
  salud), NO uses ese gasto: pide el gasto mensual real o la cartola principal y deja el calculo para despues.
  `fz.meses_para_meta(meta, inicial, aporte_mensual)` dice cuando llega.
- Donde: liquido y que no pierda contra la inflacion (cuenta en UF, DAP renovable, fondo money market).

## Conceptos chilenos (verificar cifras vigentes)
- **UF**: sube con el IPC. Deuda en UF crece con la inflacion; ahorro en UF queda protegido.
- **AFP**: fondos A (mas riesgo) a E (menos). Joven: tolera mas riesgo. Cambiarse seguido persiguiendo
  rentabilidad suele salir mal. Comparar comisiones.
- **Boletas de honorarios**: retencion que sube por ley cada ano; en la Operacion Renta (abril) paga cotizaciones e
  impuesto; puede haber devolucion o pago. Revisar la propuesta del SII, no aceptarla a ciegas.
- **Impuesto unico / global complementario**: por tramos en UTM (sii.cl).
- **Sueldo liquido vs bruto**: del bruto salen AFP, salud (7% Fonasa o plan Isapre), seguro de cesantia e impuesto.

## Revision final (antes de enviar)
- [ ] ¿Todas las cifras salieron de calcular y estan bien copiadas?
- [ ] ¿Cada monto que recomiendo (fondo de emergencia, ahorro, metas) sale de un calculo, no de una estimacion?
- [ ] ¿Revise que la cartola se leyo bien (fechas, cantidad de movimientos, "otros" bajo)?
- [ ] ¿No conte dos veces (pago de tarjeta, transferencias entre cuentas propias)?
- [ ] ¿Las cifras legales tienen fuente y fecha?
- [ ] ¿Termine con 3-5 recomendaciones con monto en pesos?
