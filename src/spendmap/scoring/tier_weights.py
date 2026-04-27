"""India city tier classifications and multipliers.

Source: India Census 2011 Urban Agglomeration list, bundled as data/india_city_tiers.csv.
Multipliers are arbitrary starting defaults — recalibrate with your own data.
"""

from __future__ import annotations

import importlib.resources
import functools

import pandas as pd

TIER_MULTIPLIERS: dict[str, float] = {
    "Metro": 1.00,
    "T1": 0.95,
    "T2": 0.90,
    "T3": 0.85,
}
DEFAULT_MULTIPLIER = 0.85  # treat unknown cities as T3


@functools.lru_cache(maxsize=1)
def load_tier_lookup() -> dict[str, str]:
    """Return {normalised_city_name: tier} from bundled CSV."""
    pkg = importlib.resources.files("spendmap.data")
    with importlib.resources.as_file(pkg.joinpath("india_city_tiers.csv")) as path:
        df = pd.read_csv(path, usecols=["city", "tier"])
    return {row["city"].strip().lower(): row["tier"] for _, row in df.iterrows()}


def get_tier(city: str) -> str:
    lookup = load_tier_lookup()
    return lookup.get(city.strip().lower(), "T3")


def get_multiplier(city: str) -> float:
    tier = get_tier(city)
    return TIER_MULTIPLIERS.get(tier, DEFAULT_MULTIPLIER)
