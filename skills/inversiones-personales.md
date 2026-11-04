# Inversiones personales (Chile): donde poner la plata segun plazo y riesgo, costos, impuestos y un plan concreto

Para decidir donde invertir o ahorrar (deposito a plazo, fondos mutuos, Fintual, ETF, acciones, APV, dolares, cripto)
y dar una RECOMENDACION concreta con los numeros del usuario. Presupuesto, deudas y cartolas: finanzas-personales.
Programas con precios y backtesting: analisis-financiero. Sigue el procedimiento EN ORDEN; no te saltes pasos.

## Reglas que no se rompen
1. **Toda cuenta con la herramienta calcular** (`import finanzas as fz`). Nunca sumes, compongas intereses ni
   calcules porcentajes de cabeza: los modelos se equivocan y aqui un error cuesta plata.
2. **Tasas, costos, topes y reglas de impuestos: de la fuente y con fecha** (investigar). Lo que esta en esta guia
   son criterios, no cifras vigentes. Fuentes: cmfchile.cl (fondos, AGF, corredoras reguladas, comparador),
   sii.cl (impuestos), bcentral.cl / mindicador.cl (UF, dolar, IPC, TPM), la pagina de cada institucion (costos).
3. **Recomienda.** El usuario pidio recomendaciones: termina SIEMPRE con un plan concreto (cuanto, en que tipo de
   producto, donde comparar, que hacer esta semana). "Depende" solo vale seguido de "en tu caso, X, porque Y".
4. Recomienda **tipos de producto y criterios**, y nombra 2-3 opciones reales para comparar (con su costo vigente
   buscado). No prometas rentabilidades: son supuestos. No recomiendes concentrar en una accion o una cripto.
5. Una linea al final basta como advertencia ("es analisis con tus datos, no asesoria regulada; para montos grandes
   o herencias, un asesor independiente que cobre por hora y no por producto"). Sin parrafos de descargo.

## Paso 1: perfil (si falta algo, pregunta TODO junto en un solo mensaje, maximo 6 preguntas)
- Objetivo y **plazo** de cada monto (emergencia, viaje en 1 ano, pie de departamento en 4, jubilacion).
- Monto disponible hoy y cuanto puede aportar al mes.
- Ingreso estable o variable / a honorarios / buscando trabajo.
- Deudas y su tasa (tarjeta, linea, consumo, CAE).
- Fondo de emergencia actual (en meses de gastos).
- Si la inversion cae 30% en un ano, ¿vende, espera o compra mas? (tolerancia real, no la que dice tener).

## Paso 2: los filtros previos (en este orden; si uno falla, la recomendacion empieza por arreglarlo)
| Si... | Entonces primero... |
|---|---|
| Tiene deuda cara (tarjeta, linea, avance, consumo sobre ~15-20% anual) | Pagarla: es una "rentabilidad" segura igual a su tasa. Calcular con fz.costo_credito |
| No tiene fondo de emergencia | Armarlo: 3 meses (6 si es independiente, a honorarios o sin trabajo), en algo liquido |
| Necesita la plata en menos de 1 ano | Nada de renta variable: solo instrumentos sin riesgo de mercado |
| No entiende el producto | No invertir en el hasta entenderlo (explicaselo) |

## Paso 3: reparto segun plazo (punto de partida; ajusta por tolerancia del paso 1)
| Plazo del objetivo | Renta variable (acciones/ETF) | Resto | Productos tipicos |
|---|---|---|---|
| < 1 ano o emergencia | 0% | 100% | Deposito a plazo (renovable), fondo mutuo money market, cuenta/ahorro en UF |
| 1 a 3 anos | 0-25% | 75-100% | DAP en UF, fondos de deuda de corto plazo, fondos conservadores |
| 3 a 7 anos | 30-60% | 40-70% | Fondos balanceados / moderados, mezcla ETF + renta fija |
| > 7 anos | 60-100% | 0-40% | ETF o fondos indexados globales de bajo costo, fondos "riesgosos" de Fintual o similar, APV |
- Tolerancia baja (vende si cae 30%): bajar un escalon. Joven con ingreso estable y plazo largo: puede ir al tope.
- Cripto: opcional, maximo 5% del total invertido, solo plazo largo y plata que puede perder entera.
- Acciones individuales: si quiere, maximo 10-20% como "satelite"; el nucleo, diversificado.

## Paso 4: elegir el producto concreto (compara SIEMPRE costo total y liquidez)
- **Deposito a plazo (DAP)**: sin riesgo de mercado; en pesos (tasa nominal) o en UF (protege de la inflacion,
  plazo minimo mas largo). Comparar la tasa de 2-3 bancos el mismo dia (investigar). Convertir a tasa real con
  fz.tasa_real(nominal, inflacion_esperada).
- **Fondos mutuos**: mirar la **remuneracion/TAC anual** (se descuenta todos los dias), la serie que corresponde, el
  plazo de rescate y si cobra comision por salir antes. Comparar en el comparador de la CMF.
- **Fintual / AGF digitales**: fondos por nivel de riesgo, sin comision de salida; ver su costo anual vigente.
- **Corredoras / Racional / brokers internacionales (ETF y acciones)**: costo por compra, custodia, spread del
  cambio a dolares. Para ETF: el TER (gasto anual). En brokers extranjeros: riesgo cambiario, domicilio del ETF
  (los de EE.UU. tienen retenciones e impuesto a la herencia de EE.UU. sobre ciertos montos; los UCITS de Irlanda
  son la alternativa habitual) y declararlo en Chile: verificar reglas vigentes (sii.cl) antes de recomendarlo.
- **APV**: conveniente si tiene contrato y paga impuesto; regimen A (bonificacion) con sueldos medios/bajos, B
  (rebaja de impuesto) con altos. Plata poco liquida (retirarla tiene costo): solo para largo plazo. Topes: sii.cl.
- **Costo, siempre en pesos**: `fz.costo_comision(inicial, aporte, tasa_bruta, comision, anos)`. Un 1% anual de
  diferencia a 20 anos se come cerca de un quinto del resultado: mostrarlo con el numero del usuario.

## Paso 5: numeros del plan (con calcular)
```python
import finanzas as fz
fz.escenarios(inicial, aporte_mensual, anos, {"pesimista": 0.0, "base": 0.03, "optimista": 0.05})  # tasas REALES
fz.tabla_ahorro(inicial, aporte_mensual, 0.03, anos)            # ano a ano
fz.meses_para_meta(meta, inicial, aporte_mensual, 0.03)          # cuando llega
fz.costo_comision(inicial, aporte_mensual, 0.06, 0.012, anos)    # cuanto cuesta un 1,2% anual
```
- Usa tasas REALES (sobre inflacion) para que el resultado este en "pesos de hoy". Di los supuestos.
- Muestra tambien la peor caida tipica del reparto propuesto (renta variable global: caidas de 30-50% han pasado;
  con 60% en acciones, una caida del 40% es ~24% del total) y pregunta si la aguantaria.

## Paso 6: la respuesta (este formato)
1. **Recomendacion en 2-3 lineas** ("Con tu plazo de 5 anos y tu fondo de emergencia listo: 50% fondo balanceado de
   bajo costo, 50% DAP en UF, aportando $150.000 al mes").
2. Tabla del plan: monto o % | tipo de producto | donde comparar (2-3 opciones con costo vigente y fecha) | liquidez.
3. Numeros: escenarios (de calcular) y costo de las comisiones en pesos.
4. Pasos de esta semana (abrir cuenta, transferencia automatica el dia de pago, etc.).
5. Cuando revisar: una vez al ano o si el reparto se corre mas de 5-10 puntos (rebalancear); y que cambiaria la
   recomendacion (pierde el trabajo, cambia el plazo).
6. La linea de advertencia.

## Errores tipicos que debes evitar (y corregir si el usuario los propone)
- Elegir por la rentabilidad del ultimo ano (persigue lo que ya subio). Mirar costo, riesgo y plazo.
- Intentar adivinar el momento de entrar/salir; mejor aportes mensuales automaticos (promedia el precio).
- Comparar tasas nominales con reales, o en pesos contra en UF, sin convertir.
- Ignorar el costo anual del fondo o el spread del dolar.
- Invertir la plata de la emergencia o la del pie de corto plazo en renta variable.
- Cambiar de fondo (o de multifondo de AFP) cada vez que cae: suele vender barato.

## Revision final (antes de enviar, revisa cada punto)
- [ ] ¿Toda cifra calculada salio de calcular y la copie bien?
- [ ] ¿Las tasas y costos que cite tienen fuente y fecha?
- [ ] ¿Pase los filtros del paso 2 (deudas, emergencia, plazo)?
- [ ] ¿Hay una recomendacion concreta con montos y pasos, no solo opciones?
- [ ] ¿Esta claro que las rentabilidades son supuestos?
