"""Config loading from config.yaml (optional).

In MVP (CSV-only mode), config is used only for scoring weight overrides.
API credentials are not used until connectors are added in v1.1.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

try:
    import yaml
    _YAML_AVAILABLE = True
except ImportError:
    _YAML_AVAILABLE = False


DEFAULT_CONFIG: dict[str, Any] = {
    "scoring": {
        "weights": {
            "roas": 0.35,
            "cpa": 0.30,
            "conversion_rate": 0.20,
            "tam_share": 0.15,
        },
        "tier_multipliers": {
            "Metro": 1.00,
            "T1": 0.95,
            "T2": 0.90,
            "T3": 0.85,
        },
        "status_thresholds": {
            "SCALE": 70,
            "HOLD": 50,
            "REDUCE": 30,
        },
    }
}


def load_config(config_path: str | None = None) -> dict[str, Any]:
    """Load config.yaml if present, else return defaults."""
    if not _YAML_AVAILABLE:
        return DEFAULT_CONFIG

    path = Path(config_path) if config_path else Path("config.yaml")
    if not path.exists():
        return DEFAULT_CONFIG

    with open(path) as f:
        user_config = yaml.safe_load(f) or {}

    merged = {**DEFAULT_CONFIG}
    if "scoring" in user_config:
        merged["scoring"] = {**DEFAULT_CONFIG["scoring"], **user_config["scoring"]}
    return merged
