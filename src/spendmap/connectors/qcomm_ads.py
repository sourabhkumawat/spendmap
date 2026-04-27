"""Quick commerce ads CSV → scorer-ready CSV transformer.

Expects a city-level ads export with columns:
  CITY_NAME, SPEND, REVENUE, ORDERS, CLICKS

Aggregates all rows per city across the full date range, then derives
the four signals the scorer needs: roas, cpa, conversions, spend, clicks.

CLI usage:
    spendmap-transform --input ads_export.csv --output spendmap_city_ready.csv

Programmatic usage:
    from spendmap.connectors.qcomm_ads import transform
    df = transform(Path("ads_export.csv"))
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import pandas as pd
import typer
from rich.console import Console

app = typer.Typer(
    name="spendmap-transform",
    help="Transform a quick commerce ads CSV export into scorer-ready city-level CSV.",
    add_completion=False,
)
console = Console()
err_console = Console(stderr=True)

REQUIRED_COLS = {"CITY_NAME", "SPEND", "REVENUE", "ORDERS", "CLICKS"}


def transform(input_path: Path, output_path: Path | None = None) -> pd.DataFrame:
    """Aggregate a quick commerce ads export to one row per city with scorer-ready columns.

    Args:
        input_path: Path to the raw ads CSV export (city-level, any date range).
        output_path: If provided, write the result to this path as CSV.

    Returns:
        DataFrame with columns: city, roas, cpa, conversions, spend, clicks.

    Raises:
        ValueError: If required columns are missing from the input file.
    """
    df = pd.read_csv(input_path)

    missing = REQUIRED_COLS - set(df.columns)
    if missing:
        raise ValueError(f"Ads CSV missing required columns: {missing}")

    for col in ["SPEND", "REVENUE", "ORDERS", "CLICKS"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)

    agg = df.groupby("CITY_NAME", as_index=False).agg(
        spend=("SPEND", "sum"),
        revenue=("REVENUE", "sum"),
        conversions=("ORDERS", "sum"),
        clicks=("CLICKS", "sum"),
    )

    agg["roas"] = agg.apply(
        lambda r: round(r["revenue"] / r["spend"], 4) if r["spend"] > 0 else 0.0,
        axis=1,
    )
    agg["cpa"] = agg.apply(
        lambda r: round(r["spend"] / r["conversions"], 2) if r["conversions"] > 0 else 0.0,
        axis=1,
    )

    result = agg.rename(columns={"CITY_NAME": "city"})[
        ["city", "roas", "cpa", "conversions", "spend", "clicks"]
    ]

    if output_path:
        result.to_csv(output_path, index=False)
        console.print(f"[green]Saved {len(result)} cities → {output_path}[/green]")

    return result


@app.command()
def main(
    input: Path = typer.Option(
        ..., "--input", "-i", help="Path to quick commerce ads CSV export.", exists=True, readable=True
    ),
    output: Optional[Path] = typer.Option(
        "spendmap_city_ready.csv", "--output", "-o", help="Output CSV path."
    ),
) -> None:
    try:
        transform(input, output)
    except ValueError as e:
        err_console.print(f"[bold red]Transform error: {e}[/bold red]")
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
