# Ciencia de datos: pandas, SQL, analisis, ML sin errores tipicos, graficos y proyectos de portafolio

Para analizar datos, escribir SQL, entrenar modelos o armar un proyecto de datos para mostrar. Python general: python.
Planillas: excel. Mercados y backtesting: analisis-financiero.

## Antes de calcular
- Mira los datos antes de opinar: forma, tipos, nulos, duplicados, rangos raros (`df.info()`, `df.describe()`,
  `df.isna().sum()`, `df.duplicated().sum()`, `value_counts()` de las categorias). Di lo que encontraste.
- Pregunta (o deja escrito) cual es la pregunta de negocio y la metrica. Un analisis sin pregunta termina en graficos
  sin conclusion.
- Corre el codigo y muestra el resultado real; no describas lo que "deberia" salir.

## pandas: lo que mas se equivoca
- Vectorizar: nada de `iterrows` ni `apply` fila por fila para cuentas simples. `np.where`, `.str`, `.dt`, `merge`.
- `merge`: usar `validate="one_to_one"/"many_to_one"` y revisar el largo antes y despues (un join que duplica filas
  infla todas las sumas). `indicator=True` para ver lo que no calzo.
- Tipos: fechas con `pd.to_datetime(..., format=...)`; montos chilenos con punto de miles y coma decimal se limpian
  antes (`"1.234,5"` -> 1234.5); categorias con `astype("category")` si son muchas filas.
- `SettingWithCopyWarning`: usar `.loc[filas, col] = ...` o `.copy()` al filtrar.
- groupby: `as_index=False` o `reset_index()`; `agg` con nombres (`total=("monto", "sum")`).
- Archivos grandes: leer solo columnas necesarias (`usecols`), Parquet en vez de CSV, o DuckDB/Polars.

## SQL
- Orden logico: FROM/JOIN -> WHERE -> GROUP BY -> HAVING -> SELECT -> ORDER BY. Por eso un alias del SELECT no sirve
  en el WHERE.
- NULL: `= NULL` nunca es verdadero (usar `IS NULL`); `COUNT(col)` no cuenta nulos y `COUNT(*)` si; `NOT IN` con un
  NULL en la lista no devuelve nada (usar `NOT EXISTS`).
- Joins que duplican: contar filas antes y despues; LEFT JOIN + condicion en el WHERE sobre la tabla derecha lo
  vuelve INNER (ponerla en el ON).
- Funciones de ventana: `ROW_NUMBER()` (deduplicar, ultimo registro por cliente), `LAG/LEAD` (cambio vs periodo
  anterior), `SUM() OVER (PARTITION BY ... ORDER BY ...)` (acumulados). CTEs (`WITH`) para que se lea por pasos.
- Rendimiento: filtrar temprano, indices en columnas de join/filtro, `EXPLAIN`; no `SELECT *` en tablas grandes.
- Para practicar o analizar local: DuckDB lee CSV/Parquet directo con SQL (`duckdb.sql("select ... from 'x.csv'")`).

## Estadistica sin humo
- Media vs mediana (montos y tiempos suelen ser asimetricos: reportar mediana y percentiles).
- Correlacion no es causalidad; cuidado con la paradoja de Simpson (segmentar antes de concluir).
- A/B test: definir metrica y tamano de muestra ANTES; no mirar el p-valor todos los dias y parar cuando "da";
  reportar el efecto con intervalo de confianza, no solo "significativo".

## Machine learning: errores que invalidan el resultado
- Separar train/test ANTES de cualquier preprocesamiento; escalar, imputar y codificar dentro de un `Pipeline`
  (sklearn) para que no se filtre informacion del test (data leakage).
- Series de tiempo: dividir por fecha (`TimeSeriesSplit`), nunca al azar. Variables que no existirian al momento de
  predecir = fuga.
- Siempre un modelo base tonto (la media, la clase mayoritaria, "igual que la semana pasada") y comparar contra el.
- Clases desbalanceadas: accuracy engana; usar precision/recall, F1, PR-AUC y la matriz de confusion; elegir umbral
  segun el costo del error.
- Validacion cruzada para elegir; el test se mira UNA vez al final. Fijar semillas (`random_state`).
- Primero algo simple e interpretable (regresion, arboles, gradient boosting tipo LightGBM/XGBoost para tablas);
  deep learning solo si hay muchos datos o texto/imagenes.

## Graficos
- Uno por idea, con titulo que diga la conclusion ("Ventas cayeron 12% en marzo"), ejes con unidades, sin 3D ni
  tortas con muchas partes. Barras empiezan en cero. Lineas para tiempo, barras para comparar categorias,
  dispersion para relacion entre dos variables.

## Proyecto de portafolio que se vea profesional
- Un problema real con datos publicos (Chile: datos.gob.cl, INE, API del Banco Central, CMF, SII, Kaggle si no hay
  otra cosa). Pregunta clara, no "analisis exploratorio del dataset X".
- Estructura: `README.md` (problema, datos y fuente, metodo, resultados con 1-2 graficos, como correrlo), `data/` (o
  script que la descarga), `notebooks/` solo para explorar, `src/` con el codigo limpio, `requirements.txt`, tests
  basicos de las funciones de limpieza. Que corra de cero con dos comandos.
- Mostrar el impacto en palabras de negocio ("detecta 70% de los fraudes revisando 5% de las transacciones").
- Un dashboard (Streamlit, Power BI, Looker Studio) suma mucho para Data Analyst; un pipeline (ETL programado, SQL,
  orquestacion) para Data Engineer; un modelo con validacion bien hecha para Data Scientist.

## Este PC
- Python con venv por proyecto (`python3 -m venv .venv`). La GPU (RTX 5060, 8 GB) la comparte con los modelos de
  Klem: para entrenar en GPU, avisar que hay que descargar el modelo de texto; para tablas, la CPU alcanza.
