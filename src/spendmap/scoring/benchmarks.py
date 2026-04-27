"""India quick commerce ROAS/CPA reference ranges.

These are conservative starting-point benchmarks derived from public qcomm industry
data. They are used only to sanity-check input data quality — they do NOT affect
the scoring formula. The scoring model is purely relative (min-max across your
dataset), so the benchmarks cannot distort rankings.

After 30 days of your own data, these numbers become irrelevant.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Benchmark:
    low: float
    median: float
    high: float
    unit: str


INDIA_QCOMM = {
    "roas": Benchmark(low=1.5, median=3.5, high=8.0, unit="x"),
    "cpa": Benchmark(low=40.0, median=120.0, high=400.0, unit="INR"),
    "conversion_rate": Benchmark(low=0.008, median=0.025, high=0.08, unit="ratio"),
}


def warn_if_implausible(field: str, value: float) -> str | None:
    """Return a warning string if value is outside expected range, else None."""
    bench = INDIA_QCOMM.get(field)
    if bench is None:
        return None
    if value < bench.low * 0.1:
        return (
            f"{field}={value:.2f} is unusually low "
            f"(India qcomm median: {bench.median} {bench.unit}). "
            "Check your data."
        )
    if value > bench.high * 10:
        return (
            f"{field}={value:.2f} is unusually high "
            f"(India qcomm median: {bench.median} {bench.unit}). "
            "Check your data."
        )
    return None
