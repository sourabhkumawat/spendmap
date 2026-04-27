"""CLI entry point.

Usage:
    spendmap --input city_data.csv --output report.csv
    spendmap --input city_data.csv --format json --verbose
    spendmap --input city_data.csv --total-budget 5000000
    spendmap --input city_data.csv --granularity state
    spendmap --input city_data.csv --config config.yaml

Required CSV columns (city mode):  city, roas, cpa, conversions, spend, clicks
Required CSV columns (state mode): state, roas, cpa, conversions, spend, clicks
"""

from __future__ import annotations

import importlib.resources
import sys
from enum import Enum
from pathlib import Path
from typing import Optional

import pandas as pd
import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn

from spendmap.config import load_config
from spendmap.output.budget_allocator import allocate
from spendmap.output.formatter import print_table, to_csv_string, to_json_string
from spendmap.scoring.city_scorer import score_cities

app = typer.Typer(
    name="spendmap",
    help="City-level ad performance scorer for quick commerce marketers.",
    add_completion=False,
)
console = Console()
err_console = Console(stderr=True)


class Granularity(str, Enum):
    city = "city"
    state = "state"


class OutputFormat(str, Enum):
    table = "table"
    csv = "csv"
    json = "json"


def _load_tam(granularity: str) -> pd.DataFrame | None:
    """Load bundled TAM reference CSV. Returns None if unavailable."""
    try:
        pkg = importlib.resources.files("spendmap.data")
        with importlib.resources.as_file(pkg.joinpath("india_city_internet_pop.csv")) as p:
            df = pd.read_csv(p)
        if granularity not in df.columns:
            return None
        return df
    except FileNotFoundError:
        return None
    except Exception as e:
        err_console.print(f"[yellow]Warning: could not load TAM data: {e}. TAM signal disabled.[/yellow]")
        return None


@app.command()
def main(
    input: Path = typer.Option(
        ..., "--input", "-i", help="Path to input CSV file.", exists=True, readable=True
    ),
    granularity: Granularity = typer.Option(
        Granularity.city, "--granularity", "-g",
        help="Data granularity: 'city' or 'state'.",
    ),
    format: OutputFormat = typer.Option(
        OutputFormat.table, "--format", "-f",
        help="Output format: table (terminal), csv, or json.",
    ),
    output: Optional[Path] = typer.Option(
        None, "--output", "-o",
        help="Write output to this file path (csv/json only).",
    ),
    total_budget: Optional[float] = typer.Option(
        None, "--total-budget",
        help="Total ad budget in INR. Shows recommended spend per city.",
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v",
        help="Show per-signal normalised values for each city.",
    ),
    config: Optional[Path] = typer.Option(
        None, "--config", "-c",
        help="Path to config.yaml for custom weights and thresholds.",
    ),
) -> None:
    if total_budget is not None and total_budget <= 0:
        err_console.print("[bold red]--total-budget must be a positive number.[/bold red]")
        raise typer.Exit(1)

    cfg = load_config(str(config) if config else None)

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        transient=True,
        console=console,
    ) as progress:
        progress.add_task("Loading data...", total=None)
        try:
            df = pd.read_csv(input)
        except Exception as e:
            err_console.print(f"[bold red]Error reading {input}: {e}[/bold red]")
            raise typer.Exit(1)

        progress.add_task("Scoring cities...", total=None)
        tam_df = _load_tam(granularity.value)

        try:
            result = score_cities(
                df,
                granularity=granularity.value,
                tam_df=tam_df,
                verbose=verbose,
                config=cfg,
            )
        except ValueError as e:
            err_console.print(f"[bold red]Scoring error: {e}[/bold red]")
            raise typer.Exit(1)

        result = allocate(result, total_budget=total_budget)

    if format == OutputFormat.table:
        print_table(result, total_budget=total_budget, verbose=verbose)

    elif format == OutputFormat.csv:
        content = to_csv_string(result, total_budget=total_budget, verbose=verbose)
        if output:
            output.write_text(content, encoding="utf-8")
            console.print(f"[green]Saved to {output}[/green]")
        else:
            sys.stdout.write(content)

    elif format == OutputFormat.json:
        content = to_json_string(result, total_budget=total_budget, verbose=verbose)
        if output:
            output.write_text(content, encoding="utf-8")
            console.print(f"[green]Saved to {output}[/green]")
        else:
            sys.stdout.write(content + "\n")

    if not result.scored:
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
