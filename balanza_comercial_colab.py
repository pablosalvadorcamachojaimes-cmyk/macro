"""
Script compatible con Google Colab para descargar, limpiar y graficar series de
balanza comercial de México (total, petrolera y no petrolera), usando APIs de
Banxico e INEGI.

Uso rápido en Colab:
    !pip -q install pandas requests matplotlib seaborn openpyxl
    !python balanza_comercial_colab.py --banxico-token "$BANXICO_TOKEN" --inegi-token "$INEGI_TOKEN"

Notas:
- Los IDs de series incluidos en SERIES_CATALOG son una plantilla editable.
- Si una serie no se descarga, el script continúa con el resto y reporta errores.
"""

from __future__ import annotations

import argparse
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import matplotlib.pyplot as plt
import pandas as pd
import requests
import seaborn as sns


BANXICO_URL = "https://www.banxico.org.mx/SieAPIRest/service/v1/series/{series_ids}/datos"
INEGI_URL = (
    "https://www.inegi.org.mx/app/api/indicadores/desarrolladores/jsonxml/"
    "INDICATOR/{indicator}/es/0700/false/BISE/2.0/{token}?type=json"
)

# Plantilla de series. Recomendación: sustituir "series_id" por los códigos
# oficiales que uses en tu análisis.
SERIES_CATALOG = [
    {
        "metric": "trade_balance_total",
        "source": "banxico",
        "series_id": "SF43718",
        "description": "Balanza comercial total",
    },
    {
        "metric": "trade_balance_oil",
        "source": "banxico",
        "series_id": "SF43720",
        "description": "Balanza comercial petrolera",
    },
    {
        "metric": "trade_balance_non_oil",
        "source": "banxico",
        "series_id": "SF43719",
        "description": "Balanza comercial no petrolera",
    },
    {
        "metric": "exports_total",
        "source": "banxico",
        "series_id": "SF43706",
        "description": "Exportaciones totales",
    },
    {
        "metric": "imports_total",
        "source": "banxico",
        "series_id": "SF43707",
        "description": "Importaciones totales",
    },
    {
        "metric": "exports_maquila",
        "source": "inegi",
        "series_id": "6207063524",
        "description": "Exportaciones de maquiladoras (ejemplo, verificar ID)",
    },
    {
        "metric": "imports_maquila",
        "source": "inegi",
        "series_id": "6207063525",
        "description": "Importaciones de maquiladoras (ejemplo, verificar ID)",
    },
    {
        "metric": "trade_balance_agro",
        "source": "inegi",
        "series_id": "6207063532",
        "description": "Balanza agropecuaria/agroindustria (ejemplo, verificar ID)",
    },
]


@dataclass
class FetchResult:
    data: pd.DataFrame
    errors: List[str]


def _parse_number(value: str) -> Optional[float]:
    """Parsea números con comas y texto ND/N.A."""
    if value is None:
        return None
    text = str(value).strip()
    if text in {"", "N/E", "N.D.", "NA", "N.A.", "null", "None"}:
        return None
    text = text.replace(",", "")
    try:
        return float(text)
    except ValueError:
        return None


def _parse_date(value: str) -> Optional[pd.Timestamp]:
    if not value:
        return None
    value = value.strip()
    formats = ["%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d", "%Y-%m", "%Y/%m", "%Y"]
    for fmt in formats:
        try:
            dt = pd.to_datetime(value, format=fmt)
            # Normalizamos al final de mes para homologar periodicidades.
            return dt.to_period("M").to_timestamp("M")
        except Exception:
            continue

    # Fallback: trimestres tipo 2020/01 o 2020-T1
    quarter_match = re.match(r"^(\d{4})[-/]?T?([1-4])$", value.replace(" ", ""))
    if quarter_match:
        year, q = quarter_match.groups()
        dt = pd.Period(f"{year}Q{q}", freq="Q").to_timestamp("Q")
        return dt

    return None


def fetch_banxico_series(series_map: Dict[str, str], token: str) -> FetchResult:
    errors: List[str] = []
    if not series_map:
        return FetchResult(pd.DataFrame(columns=["date", "metric", "value", "source", "series_id"]), errors)

    series_ids = ",".join(series_map.values())
    url = BANXICO_URL.format(series_ids=series_ids)
    headers = {"Bmx-Token": token}

    try:
        response = requests.get(url, headers=headers, timeout=60)
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:
        errors.append(f"Banxico API error: {exc}")
        return FetchResult(pd.DataFrame(columns=["date", "metric", "value", "source", "series_id"]), errors)

    rows: List[Dict[str, object]] = []
    rev_map = {v: k for k, v in series_map.items()}

    series_payload = payload.get("bmx", {}).get("series", [])
    for series in series_payload:
        sid = series.get("idSerie")
        metric = rev_map.get(sid, sid)
        for obs in series.get("datos", []):
            date = _parse_date(obs.get("fecha"))
            value = _parse_number(obs.get("dato"))
            if date is None or value is None:
                continue
            rows.append(
                {
                    "date": date,
                    "metric": metric,
                    "value": value,
                    "source": "banxico",
                    "series_id": sid,
                }
            )

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values(["metric", "date"]).drop_duplicates(["metric", "date"], keep="last")

    return FetchResult(df, errors)


def fetch_inegi_series(series_map: Dict[str, str], token: str) -> FetchResult:
    rows: List[Dict[str, object]] = []
    errors: List[str] = []

    for metric, indicator in series_map.items():
        url = INEGI_URL.format(indicator=indicator, token=token)
        try:
            response = requests.get(url, timeout=60)
            response.raise_for_status()
            payload = response.json()
        except Exception as exc:
            errors.append(f"INEGI API error ({metric}/{indicator}): {exc}")
            continue

        series = payload.get("Series") or payload.get("series") or []
        if not series:
            errors.append(f"INEGI sin datos ({metric}/{indicator}).")
            continue

        observations = series[0].get("OBSERVATIONS") or series[0].get("observations") or []
        for obs in observations:
            date = _parse_date(obs.get("TIME_PERIOD") or obs.get("time_period"))
            value = _parse_number(obs.get("OBS_VALUE") or obs.get("obs_value"))
            if date is None or value is None:
                continue
            rows.append(
                {
                    "date": date,
                    "metric": metric,
                    "value": value,
                    "source": "inegi",
                    "series_id": indicator,
                }
            )

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values(["metric", "date"]).drop_duplicates(["metric", "date"], keep="last")

    return FetchResult(df, errors)


def build_plot_frame(data: pd.DataFrame, freq: str = "Q") -> pd.DataFrame:
    selected = data[data["metric"].isin(["trade_balance_total", "trade_balance_oil", "trade_balance_non_oil"])].copy()
    if selected.empty:
        return pd.DataFrame()

    pivot = selected.pivot_table(index="date", columns="metric", values="value", aggfunc="last").sort_index()
    if freq.upper() == "Q":
        pivot = pivot.resample("Q").sum(min_count=1)
    elif freq.upper() == "A":
        pivot = pivot.resample("A").sum(min_count=1)

    return pivot.reset_index()


def export_excel(raw: pd.DataFrame, plot_df: pd.DataFrame, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        raw.sort_values(["metric", "date"]).to_excel(writer, sheet_name="series_raw", index=False)
        if not plot_df.empty:
            plot_df.to_excel(writer, sheet_name="plot_data", index=False)


def plot_trade_balance(plot_df: pd.DataFrame, output_path: Path) -> None:
    if plot_df.empty:
        raise ValueError("No hay datos para graficar trade_balance_total/oil/non_oil")

    sns.set_theme(style="whitegrid")
    fig, ax = plt.subplots(figsize=(12, 6))

    for metric, label in [
        ("trade_balance_total", "Balanza total"),
        ("trade_balance_oil", "Balanza petrolera"),
        ("trade_balance_non_oil", "Balanza no petrolera"),
    ]:
        if metric in plot_df.columns:
            ax.plot(plot_df["date"], plot_df[metric], marker="o", linewidth=2, label=label)

    ax.axhline(0, color="black", linewidth=1)
    ax.set_title("Balanza comercial de México: total vs petrolera vs no petrolera")
    ax.set_xlabel("Fecha")
    ax.set_ylabel("Millones de USD")
    ax.legend()
    fig.autofmt_xdate()

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def load_catalog() -> pd.DataFrame:
    return pd.DataFrame(SERIES_CATALOG)


def run_pipeline(
    banxico_token: str,
    inegi_token: str,
    freq: str,
    output_dir: Path,
    start_date: Optional[str] = None,
) -> Tuple[Path, Path, List[str]]:
    catalog = load_catalog()
    banxico_map = dict(catalog[catalog["source"] == "banxico"][["metric", "series_id"]].values)
    inegi_map = dict(catalog[catalog["source"] == "inegi"][["metric", "series_id"]].values)

    results = []
    errors: List[str] = []

    if banxico_token:
        bmx = fetch_banxico_series(banxico_map, banxico_token)
        results.append(bmx.data)
        errors.extend(bmx.errors)
    else:
        errors.append("No se proporcionó BANXICO token.")

    if inegi_token:
        ing = fetch_inegi_series(inegi_map, inegi_token)
        results.append(ing.data)
        errors.extend(ing.errors)
    else:
        errors.append("No se proporcionó INEGI token.")

    raw = pd.concat(results, ignore_index=True) if results else pd.DataFrame()
    if start_date and not raw.empty:
        raw = raw[raw["date"] >= pd.to_datetime(start_date)]

    excel_path = output_dir / "balanza_comercial_datos.xlsx"
    plot_data = build_plot_frame(raw, freq=freq)
    plot_path = output_dir / "balanza_comercial_plot.png"

    export_excel(raw, plot_data, excel_path)
    if plot_data.empty:
        msg = "No hay datos suficientes para graficar balanza total/petrolera/no petrolera."
        errors.append(msg)
        create_placeholder_plot(plot_path, msg)
    else:
        plot_trade_balance(plot_data, plot_path)

    return excel_path, plot_path, errors




def create_placeholder_plot(output_path: Path, message: str) -> None:
    fig, ax = plt.subplots(figsize=(12, 4))
    ax.text(0.5, 0.5, message, ha="center", va="center", wrap=True)
    ax.axis("off")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Descarga y grafica balanza comercial (Banxico/INEGI)")
    parser.add_argument("--banxico-token", default="", help="Token API Banxico")
    parser.add_argument("--inegi-token", default="", help="Token API INEGI")
    parser.add_argument("--freq", default="Q", choices=["Q", "A"], help="Frecuencia de agregación")
    parser.add_argument("--output-dir", default="output", help="Directorio de salida")
    parser.add_argument("--start-date", default=None, help="Fecha inicial, ejemplo 1993-01-01")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    excel, plot, errors = run_pipeline(
        banxico_token=args.banxico_token,
        inegi_token=args.inegi_token,
        freq=args.freq,
        output_dir=Path(args.output_dir),
        start_date=args.start_date,
    )

    print(f"Excel generado: {excel}")
    print(f"Gráfica generada: {plot}")
    if errors:
        print("\nAdvertencias/errores detectados:")
        for e in errors:
            print(f" - {e}")


if __name__ == "__main__":
    main()
