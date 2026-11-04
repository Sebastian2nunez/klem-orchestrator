# Excel (Chile / espanol)

## Dos idiomas distintos: no los mezcles
- **Cuando el usuario va a ESCRIBIR la formula en su Excel** (explicaciones, clases): nombres en ESPANOL y separador **punto y coma** `;`. Decimales con coma: `=REDONDEAR(A2*0,19;0)`.
- **Cuando TU creas el archivo con Python (openpyxl)**: el .xlsx guarda las formulas en INGLES con **coma** `,`: `ws["C2"] = "=ROUND(A2*0.19,0)"`. Excel las muestra traducidas al abrir. Si escribes `=BUSCARV(...)` con openpyxl, sale #NOMBRE?.
- Funciones nuevas (XLOOKUP, FILTER, UNIQUE, SORT, LET, LAMBDA, TEXTSPLIT...) en openpyxl llevan prefijo: `=_xlfn.XLOOKUP(...)`, `=_xlfn._xlws.FILTER(...)`, `=_xlfn.UNIQUE(...)`, `=_xlfn._xlws.SORT(...)`. Solo funcionan en Excel 2021/365: si el usuario tiene una version vieja, usa BUSCARV/INDICE+COINCIDIR.

## Nombres (espanol = ingles)
SUMA=SUM, PROMEDIO=AVERAGE, CONTAR=COUNT, CONTARA=COUNTA, CONTAR.SI=COUNTIF, CONTAR.SI.CONJUNTO=COUNTIFS,
SUMAR.SI=SUMIF, SUMAR.SI.CONJUNTO=SUMIFS, PROMEDIO.SI=AVERAGEIF, SI=IF, SI.CONJUNTO=IFS, SI.ERROR=IFERROR, Y=AND, O=OR, NO=NOT,
BUSCARV=VLOOKUP, BUSCARH=HLOOKUP, BUSCARX=XLOOKUP, INDICE=INDEX, COINCIDIR=MATCH, COINCIDIRX=XMATCH,
FILTRAR=FILTER, UNICOS=UNIQUE, ORDENAR=SORT, ORDENARPOR=SORTBY, SECUENCIA=SEQUENCE,
MAX=MAX, MIN=MIN, REDONDEAR=ROUND, REDONDEAR.MAS=ROUNDUP, REDONDEAR.MENOS=ROUNDDOWN, ENTERO=INT, RESIDUO=MOD, ABS=ABS,
CONCAT=CONCAT, UNIRCADENAS=TEXTJOIN, IZQUIERDA=LEFT, DERECHA=RIGHT, EXTRAE=MID, LARGO=LEN, ESPACIOS=TRIM, MAYUSC=UPPER,
MINUSC=LOWER, NOMPROPIO=PROPER, SUSTITUIR=SUBSTITUTE, HALLAR=SEARCH, ENCONTRAR=FIND, TEXTO=TEXT, VALOR=VALUE,
HOY=TODAY, AHORA=NOW, FECHA=DATE, ANO=YEAR, MES=MONTH, DIA=DAY, DIASEM=WEEKDAY, DIAS.LAB=NETWORKDAYS, DIA.LAB=WORKDAY,
SIFECHA=DATEDIF, FIN.MES=EOMONTH, FECHA.MES=EDATE, ESBLANCO=ISBLANK, ESNUMERO=ISNUMBER, ESERROR=ISERROR, PAGO=PMT, VF=FV, VA=PV.

## Recetas tipicas (como se escriben en Excel chileno)
- Buscar un dato: `=BUSCARX(A2;Clientes[RUT];Clientes[Nombre];"No existe")` (viejo: `=SI.ERROR(BUSCARV(A2;Clientes!A:C;2;FALSO);"No existe")`).
- Sumar con condiciones: `=SUMAR.SI.CONJUNTO(Ventas[Monto];Ventas[Mes];"Enero";Ventas[Vendedor];F2)`.
- Dias que pasaron: `=HOY()-B2` (formato numero) o `=SIFECHA(B2;HOY();"d")`.
- Lista sin repetidos ordenada: `=ORDENAR(UNICOS(A2:A200))`.
- Semaforo con formato condicional: Inicio > Formato condicional > Nueva regla > "Usar una formula": `=$D2>15` con relleno rojo.
- Lista desplegable: Datos > Validacion de datos > Lista > `Pendiente;Entrevista;Rechazado;Oferta`.
- Tabla dinamica: seleccionar datos > Insertar > Tabla dinamica > arrastrar campos a Filas / Valores.
- Siempre recomendar convertir el rango en Tabla (Ctrl+T): las formulas se copian solas y se pueden usar nombres como Ventas[Monto].

## Crear o arreglar archivos con Python
- Leer: `pd.read_excel("archivo.xlsx", sheet_name=None)` (todas las hojas, dict). Ver primero: hojas, `df.shape`, `df.head()`, `df.dtypes`.
- Limpiar: `df.columns = df.columns.str.strip()`, quitar filas vacias `dropna(how="all")`, duplicados `drop_duplicates()`,
  fechas `pd.to_datetime(col, dayfirst=True, errors="coerce")`, montos chilenos "$1.234.567" -> `col.astype(str).str.replace(r"[$.\s]", "", regex=True).str.replace(",", ".").astype(float)`.
- Juntar tablas: `pd.merge(a, b, on="RUT", how="left")`; resumen tipo tabla dinamica: `df.pivot_table(index="Mes", columns="Estado", values="Monto", aggfunc="sum", fill_value=0)`.
- Guardar NUEVO archivo (nunca sobrescribir el original del usuario): nombre como `original_limpio.xlsx`.
- Dejarlo lindo con openpyxl: encabezado en negrita con relleno, `ws.freeze_panes = "A2"`, filtro `ws.auto_filter.ref = ws.dimensions`,
  ancho de columnas segun el texto mas largo, formato pesos `cell.number_format = '"$"#,##0'`, fechas `'dd-mm-yyyy'`,
  o mejor una Tabla con estilo: `from openpyxl.worksheet.table import Table, TableStyleInfo`.
- Formato condicional: `from openpyxl.formatting.rule import CellIsRule, FormulaRule`; validacion: `from openpyxl.worksheet.datavalidation import DataValidation`.
- Graficos nativos de Excel: `from openpyxl.chart import BarChart, LineChart, PieChart, Reference`.
- Formulas con openpyxl quedan sin calcular hasta abrir en Excel; si necesitas el resultado en el chat, calculalo tambien con pandas.

## Al responder
- Explica el paso a paso en simple, con donde hacer clic. Si das una formula, di en que celda va y que hace cada parte.
- Si creaste un archivo, di que cambiaste y que hay en cada hoja; el enlace de descarga aparece solo en el chat.
