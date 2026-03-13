# Balanza comercial petrolera vs no petrolera (Google Colab)

Este repositorio incluye un script en Python (`balanza_comercial_colab.py`) para:

1. Descargar series de **Banxico** e **INEGI**.
2. Consolidar datos en un archivo de Excel.
3. Graficar la balanza comercial **total, petrolera y no petrolera**.

## Uso recomendado en Google Colab

```python
!pip -q install pandas requests matplotlib seaborn openpyxl
!python balanza_comercial_colab.py \
  --banxico-token "TU_TOKEN_BANXICO" \
  --inegi-token "TU_TOKEN_INEGI" \
  --freq Q \
  --start-date 1993-01-01 \
  --output-dir output
```

## Archivos de salida

- `output/balanza_comercial_datos.xlsx`
  - Hoja `series_raw`: datos descargados y estandarizados.
  - Hoja `plot_data`: datos usados para la gráfica.
- `output/balanza_comercial_plot.png`: gráfica total vs petrolera vs no petrolera.

## Ajuste de series

La variable `SERIES_CATALOG` incluye métricas solicitadas:

- Balanza total, petrolera y no petrolera.
- Exportaciones/importaciones totales.
- Exportaciones/importaciones de maquila.
- Balanza agropecuaria/agroindustria.

> Importante: valida/actualiza los IDs de INEGI y Banxico según tus series oficiales antes de un análisis final.

## Control de errores

El script está preparado para Colab con:

- Manejo de fechas en varios formatos (mensual, trimestral, anual).
- Manejo de valores faltantes (`N/E`, `N.D.`, etc.).
- Continuación del proceso aunque falle alguna serie individual.
