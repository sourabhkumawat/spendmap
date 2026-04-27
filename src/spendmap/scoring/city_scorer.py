"""Core city scoring engine.

Pipeline:
  1. Validate & filter input rows (drop INSUFFICIENT, guard edge cases)
  2. Min-max normalise each signal across all remaining cities
  3. Weighted sum → raw score (0-1)
  4. Apply tier multiplier
  5. Scale to 0-100
  6. Assign status and data-quality flag
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import pandas as pd

from spendmap.scoring.tier_weights import get_multiplier, get_tier
from spendmap.scoring.benchmarks import warn_if_implausible

# Default signal weights — must sum to 1.0. Override via config.yaml.
DEFAULT_WEIGHTS = {
    "roas": 0.35,
    "cpa_inv": 0.30,   # CPA inverted: lower CPA → higher score
    "conv_rate": 0.20,
    "tam_share": 0.15,
}

# Default status thresholds (applied to 0-100 scaled score). Override via config.yaml.
DEFAULT_STATUS_THRESHOLDS = {
    "SCALE": 70,
    "HOLD": 50,
    "REDUCE": 30,
}

# Data quality thresholds (conversions count) — not configurable.
SUFFICIENT_MIN = 100
LOW_SIGNAL_MIN = 10

DataQualityFlag = Literal["SUFFICIENT", "LOW_SIGNAL", "INSUFFICIENT"]
StatusLabel = Literal["SCALE", "HOLD", "REDUCE", "LOW"]


@dataclass
class CityResult:
    city: str
    score: float                         # 0-100
    status: StatusLabel
    data_quality: DataQualityFlag
    budget_share_pct: float = 0.0        # filled by budget_allocator
    recommended_budget: float | None = None
    tier: str = "T3"
    roas: float = 0.0
    cpa: float = 0.0
    conversion_rate: float = 0.0
    spend: float = 0.0
    conversions: float = 0.0
    # per-signal normalised values — populated when --verbose
    norm_roas: float | None = None
    norm_cpa_inv: float | None = None
    norm_conv_rate: float | None = None
    norm_tam_share: float | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class ScoringResult:
    scored: list[CityResult]
    excluded: list[CityResult]           # INSUFFICIENT data
    warnings: list[str]
    single_city_warning: bool = False


def _classify_status(score: float, thresholds: dict[str, int]) -> StatusLabel:
    if score >= thresholds["SCALE"]:
        return "SCALE"
    if score >= thresholds["HOLD"]:
        return "HOLD"
    if score >= thresholds["REDUCE"]:
        return "REDUCE"
    return "LOW"


def _quality_flag(conversions: float) -> DataQualityFlag:
    if conversions >= SUFFICIENT_MIN:
        return "SUFFICIENT"
    if conversions >= LOW_SIGNAL_MIN:
        return "LOW_SIGNAL"
    return "INSUFFICIENT"


def _min_max(series: pd.Series) -> pd.Series:
    lo, hi = series.min(), series.max()
    if hi == lo:
        return pd.Series([0.5] * len(series), index=series.index)
    return (series - lo) / (hi - lo)


def score_cities(
    df: pd.DataFrame,
    granularity: Literal["city", "state"] = "city",
    tam_df: pd.DataFrame | None = None,
    verbose: bool = False,
    config: dict[str, Any] | None = None,
) -> ScoringResult:
    """Score cities from a validated DataFrame.

    Args:
        df: Input data. Required columns: {granularity}, roas, cpa, conversions,
            spend, clicks.
        granularity: Column to group by — ``"city"`` or ``"state"``.
        tam_df: Optional TAM reference table with columns {granularity} and
            ``urban_internet_share_pct``. When absent, the TAM signal weight is
            redistributed to ROAS.
        verbose: If True, populates per-signal normalised values on each
            ``CityResult`` (used by ``--verbose`` CLI flag).
        config: Optional dict loaded from ``config.yaml`` via
            :func:`spendmap.config.load_config`. Keys ``scoring.weights``,
            ``scoring.status_thresholds``, and ``scoring.tier_multipliers`` override
            the built-in defaults when present.

    Returns:
        :class:`ScoringResult` with ranked ``scored`` cities and ``excluded`` cities
        that had insufficient conversion data (< 10).

    Raises:
        ValueError: If required columns are missing from ``df``.
    """
    scoring_cfg = (config or {}).get("scoring", {})
    weights = {**DEFAULT_WEIGHTS, **scoring_cfg.get("weights", {})}
    # Remap user-facing key "cpa" → internal "cpa_inv"
    if "cpa" in weights and "cpa_inv" not in scoring_cfg.get("weights", {}):
        weights["cpa_inv"] = weights.pop("cpa")
    thresholds = {**DEFAULT_STATUS_THRESHOLDS, **scoring_cfg.get("status_thresholds", {})}

    required = {granularity, "roas", "cpa", "conversions", "spend", "clicks"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Input CSV is missing columns: {missing}")

    geo_col = granularity
    df = df.copy()
    for col in ["conversions", "spend", "clicks", "roas", "cpa"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)

    # Derive conversion_rate; guard divide-by-zero
    df["conv_rate"] = df.apply(
        lambda r: r["conversions"] / r["clicks"] if r["clicks"] > 0 else 0.0, axis=1
    )

    # Split included vs excluded
    df["_quality"] = df["conversions"].apply(_quality_flag)
    excluded_df = df[df["_quality"] == "INSUFFICIENT"].copy()
    included_df = df[df["_quality"] != "INSUFFICIENT"].copy()

    warnings: list[str] = []
    excluded = _build_excluded(excluded_df, geo_col)

    if included_df.empty:
        return ScoringResult(
            scored=[],
            excluded=excluded,
            warnings=["All cities have INSUFFICIENT data (< 10 conversions). Nothing to score."],
        )

    # TAM share signal: spend_share vs internet_share
    total_spend = included_df["spend"].sum()
    included_df["spend_share"] = (
        included_df["spend"] / total_spend if total_spend > 0 else 0.0
    )

    if tam_df is not None and geo_col in tam_df.columns:
        tam_lookup = dict(zip(
            tam_df[geo_col].str.strip().str.lower(),
            tam_df["urban_internet_share_pct"] / 100.0,
        ))
        included_df["tam_share_norm_raw"] = included_df[geo_col].apply(
            lambda c: tam_lookup.get(str(c).strip().lower(), 0.0)
        )
        included_df["tam_signal"] = (
            1.0 - (included_df["spend_share"] - included_df["tam_share_norm_raw"]).abs()
        ).clip(0, 1)
    else:
        warnings.append(
            "TAM data unavailable or column mismatch. "
            "Redistributing 15% TAM weight to ROAS (ROAS weight now 0.50)."
        )
        included_df["tam_signal"] = 0.0

    # Min-max normalise each signal
    included_df["norm_roas"] = _min_max(included_df["roas"])
    included_df["norm_cpa_inv"] = 1.0 - _min_max(included_df["cpa"])
    included_df["norm_conv_rate"] = _min_max(included_df["conv_rate"])
    included_df["norm_tam_share"] = _min_max(included_df["tam_signal"])

    # Determine effective weights (redistribute TAM weight to ROAS if unavailable)
    if included_df["tam_signal"].sum() == 0:
        w_roas = weights["roas"] + weights["tam_share"]
        w_cpa = weights["cpa_inv"]
        w_conv = weights["conv_rate"]
        w_tam = 0.0
    else:
        w_roas = weights["roas"]
        w_cpa = weights["cpa_inv"]
        w_conv = weights["conv_rate"]
        w_tam = weights["tam_share"]

    included_df["raw_score"] = (
        w_roas * included_df["norm_roas"]
        + w_cpa * included_df["norm_cpa_inv"]
        + w_conv * included_df["norm_conv_rate"]
        + w_tam * included_df["norm_tam_share"]
    )

    # Apply tier multiplier (city granularity only)
    if granularity == "city":
        included_df["tier_mult"] = included_df[geo_col].apply(
            lambda c: _get_tier_multiplier(c, scoring_cfg.get("tier_multipliers"))
        )
    else:
        included_df["tier_mult"] = 1.0

    included_df["score_100"] = (
        included_df["raw_score"] * included_df["tier_mult"] * 100
    ).clip(0, 100)

    single_city = len(included_df) == 1
    if single_city:
        included_df["score_100"] = 100.0
        warnings.append(
            "SINGLE_CITY_WARNING: Only one city in dataset. "
            "Score set to 100. Rankings are meaningless with a single city."
        )

    # Build results
    scored: list[CityResult] = []
    for _, row in included_df.iterrows():
        city_name = str(row[geo_col])
        score_val = float(row["score_100"])
        result = CityResult(
            city=city_name,
            score=round(score_val, 2),
            status=_classify_status(score_val, thresholds),
            data_quality=row["_quality"],
            tier=get_tier(city_name) if granularity == "city" else "N/A",
            roas=float(row["roas"]),
            cpa=float(row["cpa"]),
            conversion_rate=round(float(row["conv_rate"]), 4),
            spend=float(row["spend"]),
            conversions=float(row["conversions"]),
        )

        if verbose:
            result.norm_roas = round(float(row["norm_roas"]), 4)
            result.norm_cpa_inv = round(float(row["norm_cpa_inv"]), 4)
            result.norm_conv_rate = round(float(row["norm_conv_rate"]), 4)
            result.norm_tam_share = round(float(row["norm_tam_share"]), 4)

        # Implausibility warnings from benchmarks
        for field_name, value in [
            ("roas", result.roas),
            ("cpa", result.cpa),
            ("conversion_rate", result.conversion_rate),
        ]:
            w = warn_if_implausible(field_name, value)
            if w:
                result.warnings.append(w)

        # LOW_SIGNAL + LOW status → unreliable, warn before cutting budget
        if result.data_quality == "LOW_SIGNAL" and result.status == "LOW":
            result.warnings.append(
                "LOW_SIGNAL + LOW: run a test budget first — "
                "data is insufficient to confirm this city is truly low-performing."
            )

        scored.append(result)

    scored.sort(key=lambda r: r.score, reverse=True)
    return ScoringResult(
        scored=scored,
        excluded=excluded,
        warnings=warnings,
        single_city_warning=single_city,
    )


def _get_tier_multiplier(city: str, overrides: dict[str, float] | None) -> float:
    """Return the tier multiplier for a city, applying any config overrides."""
    from spendmap.scoring.tier_weights import TIER_MULTIPLIERS, get_tier
    tier = get_tier(city)
    effective = {**TIER_MULTIPLIERS, **(overrides or {})}
    return effective.get(tier, 0.85)


def _build_excluded(df: pd.DataFrame, geo_col: str) -> list[CityResult]:
    results = []
    for _, row in df.iterrows():
        results.append(CityResult(
            city=str(row[geo_col]),
            score=0.0,
            status="LOW",
            data_quality="INSUFFICIENT",
            conversions=float(row.get("conversions", 0)),
            spend=float(row.get("spend", 0)),
        ))
    return results
