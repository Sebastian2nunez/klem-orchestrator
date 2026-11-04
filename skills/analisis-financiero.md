# Analisis financiero en Python (datos de mercado, indicadores, backtesting)

Para programas que bajan precios, calculan indicadores, prueban estrategias o muestran graficos.

## Datos
- Fuentes gratis: `yfinance` (acciones, ETF, cripto, divisas; Yahoo puede cortar o cambiar), Binance/CoinGecko por API
  para cripto, Banco Central de Chile / mindicador.cl para dolar, UF, IPC. Revisa el limite de pedidos de cada API.
- Guarda lo bajado en disco (CSV o Parquet por simbolo, `datos/<simbolo>_<intervalo>.parquet`) y baja solo lo que falta:
  no repitas la descarga completa en cada corrida.
- Usa precios **ajustados** (dividendos y splits) para rendimientos; los sin ajustar solo para mostrar el precio real.
- Siempre con zona horaria y fechas como indice (`DatetimeIndex`). Revisa huecos (`df.index.to_series().diff()`),
  duplicados y valores 0/NaN antes de calcular nada.
- Nunca pongas claves de API en el codigo: variables de entorno o un `.env` que no se sube a git.

## Calculos (pandas, vectorizado)
- Rendimientos: `r = precio.pct_change()`; log-rendimientos para sumar en el tiempo: `np.log(p).diff()`.
- Medias, RSI, MACD, Bollinger: con `rolling`/`ewm` de pandas (o `pandas-ta`); verifica 2-3 valores a mano.
- Riesgo: volatilidad anualizada `r.std() * sqrt(252)` (acciones; 365 en cripto), drawdown maximo
  `(p / p.cummax() - 1).min()`, Sharpe con la tasa libre de riesgo explicita.

## Backtesting: las trampas que invalidan todo
1. **Mirar el futuro (lookahead)**: la senal de hoy solo puede usar datos hasta HOY y se ejecuta MANANA.
   `posicion = senal.shift(1)`. Si el resultado es demasiado bueno, casi siempre es esto.
2. **Sobreajuste**: optimizar parametros en todo el historico. Separa entrenamiento y prueba por fechas (o
   walk-forward) y reporta el resultado SOLO en el tramo de prueba.
3. **Costos**: comision, spread y deslizamiento en cada operacion. Una estrategia que opera mucho suele morir aqui.
4. **Sesgo de supervivencia**: probar solo con acciones que existen hoy infla los resultados.
5. Compara siempre contra comprar y mantener (buy & hold) el mismo activo en el mismo periodo.
- Reporta: rendimiento total y anual, volatilidad, drawdown maximo, Sharpe, numero de operaciones, % ganadoras,
  y el periodo exacto. Un grafico de la curva de capital vs buy & hold.

## Codigo
- Separa: `datos.py` (bajar y limpiar), `indicadores.py`, `estrategia.py`, `backtest.py`, `reporte.py`. Funciones
  puras que reciben y devuelven DataFrames: se pueden probar con datos fijos.
- Tests con series pequenas armadas a mano (5-10 precios) donde sepas el resultado; sin internet en los tests.
- Graficos: matplotlib o plotly; guarda a archivo (`reporte.html` / `.png`) ademas de mostrar.
- Venv del proyecto (`python3 -m venv .venv`); dependencias en requirements.txt.

## Al responder al usuario
- Analisis rapido (precios, rendimiento, riesgo de un activo, comparar dos ETF): hazlo con la herramienta calcular
  (yfinance + pandas, graficos en el chat) sin armar un proyecto; un programa con archivos solo si lo pide.
- Termina con una CONCLUSION clara: si la estrategia le gana o no a comprar y mantener despues de costos, que activo
  tuvo mejor relacion rendimiento/riesgo en el periodo, y que harias tu con esa informacion y por que. Si pregunta
  que hacer con su plata, aplica inversiones-personales (plazo, riesgo, costos) y recomienda.
- Di el periodo, los supuestos (costos, ejecucion al dia siguiente) y los limites: lo pasado no garantiza lo futuro.
  No prometas ganancias ni recomiendes concentrar en una sola accion o cripto.
