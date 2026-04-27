"""Output formatters: rich terminal table, CSV, and JSON."""

from __future__ import annotations

import csv
import io
import json
from typing import Literal

from rich.console import Console
from rich.table import Table
from rich import box
from rich.text import Text

from spendmap.scoring.city_scorer import CityResult, ScoringResult

OutputFormat = Literal["table", "csv", "json"]

STATUS_STYLES = {
    "SCALE": "bold green",
    "HOLD": "yellow",
    "REDUCE": "bold red",
    "LOW": "dim red",
}

QUALITY_STYLES = {
    "SUFFICIENT": "green",
    "LOW_SIGNAL": "yellow",
    "INSUFFICIENT": "dim",
}

# Abbreviated labels so the table fits in a standard 120-char terminal
QUALITY_SHORT = {
    "SUFFICIENT": "SUFF",
    "LOW_SIGNAL": "LOW_SIG",
    "INSUFFICIENT": "INSUF",
}


def print_table(result: ScoringResult, total_budget: float | None = None, verbose: bool = False) -> None:
    console = Console(width=None)  # use full terminal width

    # Warnings
    for w in result.warnings:
        console.print(f"[bold yellow]⚠ {w}[/bold yellow]")

    # Main results table
    table = Table(
        title="[bold]City Ad Performance Rankings[/bold]",
        box=box.SIMPLE_HEAVY,
        show_header=True,
        header_style="bold cyan",
        padding=(0, 1),
    )

    table.add_column("#", style="dim", width=3, no_wrap=True)
    table.add_column("City", min_width=20, max_width=28, no_wrap=True)
    table.add_column("Score", justify="right", width=6, no_wrap=True)
    table.add_column("Status", width=7, no_wrap=True)
    table.add_column("Quality", width=8, no_wrap=True)
    table.add_column("ROAS", justify="right", width=6, no_wrap=True)
    table.add_column("CPA", justify="right", width=7, no_wrap=True)
    table.add_column("Conv%", justify="right", width=6, no_wrap=True)
    table.add_column("Bgt%", justify="right", width=5, no_wrap=True)
    if total_budget is not None:
        table.add_column("Budget (₹)", justify="right", width=11, no_wrap=True)
    if verbose:
        table.add_column("nROAS", justify="right", width=6, no_wrap=True)
        table.add_column("nCPA↓", justify="right", width=6, no_wrap=True)
        table.add_column("nConv", justify="right", width=6, no_wrap=True)
        table.add_column("nTAM", justify="right", width=6, no_wrap=True)

    for i, r in enumerate(result.scored, start=1):
        status_text = Text(r.status, style=STATUS_STYLES.get(r.status, ""))
        quality_label = QUALITY_SHORT.get(r.data_quality, r.data_quality)
        quality_text = Text(quality_label, style=QUALITY_STYLES.get(r.data_quality, ""))

        row = [
            str(i),
            r.city,
            f"{r.score:.1f}",
            status_text,
            quality_text,
            f"{r.roas:.2f}x",
            f"₹{r.cpa:.0f}",
            f"{r.conversion_rate * 100:.1f}%",
            f"{r.budget_share_pct:.1f}%",
        ]
        if total_budget is not None:
            row.append(f"₹{r.recommended_budget:,.0f}" if r.recommended_budget else "-")
        if verbose:
            row += [
                f"{r.norm_roas:.3f}" if r.norm_roas is not None else "-",
                f"{r.norm_cpa_inv:.3f}" if r.norm_cpa_inv is not None else "-",
                f"{r.norm_conv_rate:.3f}" if r.norm_conv_rate is not None else "-",
                f"{r.norm_tam_share:.3f}" if r.norm_tam_share is not None else "-",
            ]

        table.add_row(*row)

    console.print(table)

    # Per-city warnings after table
    city_warnings = [(r.city, w) for r in result.scored for w in r.warnings]
    if city_warnings:
        console.print()
        for city, w in city_warnings:
            console.print(f"  [yellow]⚠ {city}:[/yellow] {w}")

    # Excluded section
    if result.excluded:
        console.print()
        ex_table = Table(
            title="[dim]Cities with insufficient data (excluded from ranking)[/dim]",
            box=box.SIMPLE,
            header_style="dim",
        )
        ex_table.add_column("City")
        ex_table.add_column("Conversions", justify="right")
        ex_table.add_column("Spend (₹)", justify="right")
        for r in result.excluded:
            ex_table.add_row(r.city, str(int(r.conversions)), f"₹{r.spend:,.0f}")
        console.print(ex_table)

    # Multi-campaign caveat
    if total_budget is not None:
        console.print(
            "\n[dim]Note: v1 assumes a single total budget. "
            "Multi-campaign / multi-objective allocation is not yet supported.[/dim]"
        )


def to_csv_string(result: ScoringResult, total_budget: float | None = None, verbose: bool = False) -> str:
    output = io.StringIO()
    fieldnames = [
        "rank", "city", "score", "status", "data_quality", "tier",
        "roas", "cpa", "conversion_rate_pct", "spend", "conversions",
        "budget_share_pct",
    ]
    if total_budget is not None:
        fieldnames.append("recommended_budget_inr")
    if verbose:
        fieldnames += ["norm_roas", "norm_cpa_inv", "norm_conv_rate", "norm_tam_share"]

    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()

    for i, r in enumerate(result.scored, start=1):
        row: dict = {
            "rank": i,
            "city": r.city,
            "score": r.score,
            "status": r.status,
            "data_quality": r.data_quality,
            "tier": r.tier,
            "roas": r.roas,
            "cpa": r.cpa,
            "conversion_rate_pct": round(r.conversion_rate * 100, 4),
            "spend": r.spend,
            "conversions": int(r.conversions),
            "budget_share_pct": r.budget_share_pct,
        }
        if total_budget is not None:
            row["recommended_budget_inr"] = r.recommended_budget or ""
        if verbose:
            row["norm_roas"] = r.norm_roas
            row["norm_cpa_inv"] = r.norm_cpa_inv
            row["norm_conv_rate"] = r.norm_conv_rate
            row["norm_tam_share"] = r.norm_tam_share
        writer.writerow(row)

    return output.getvalue()


def to_json_string(result: ScoringResult, total_budget: float | None = None, verbose: bool = False) -> str:
    cities = []
    for i, r in enumerate(result.scored, start=1):
        entry: dict = {
            "rank": i,
            "city": r.city,
            "score": r.score,
            "status": r.status,
            "data_quality": r.data_quality,
            "tier": r.tier,
            "roas": r.roas,
            "cpa": r.cpa,
            "conversion_rate_pct": round(r.conversion_rate * 100, 4),
            "spend": r.spend,
            "conversions": int(r.conversions),
            "budget_share_pct": r.budget_share_pct,
            "warnings": r.warnings,
        }
        if total_budget is not None:
            entry["recommended_budget_inr"] = r.recommended_budget
        if verbose:
            entry["signals"] = {
                "norm_roas": r.norm_roas,
                "norm_cpa_inv": r.norm_cpa_inv,
                "norm_conv_rate": r.norm_conv_rate,
                "norm_tam_share": r.norm_tam_share,
            }
        cities.append(entry)

    payload = {
        "cities": cities,
        "excluded": [
            {"city": r.city, "conversions": int(r.conversions), "spend": r.spend}
            for r in result.excluded
        ],
        "warnings": result.warnings,
        "single_city_warning": result.single_city_warning,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)
