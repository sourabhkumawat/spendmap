"""Unit tests for city scoring engine.

All tests use known-input → known-output. No API calls, no network, no external state.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from spendmap.scoring.city_scorer import (
    DEFAULT_STATUS_THRESHOLDS,
    _classify_status,
    _min_max,
    _quality_flag,
    score_cities,
)
from spendmap.output.budget_allocator import allocate

FIXTURES = Path(__file__).parent / "fixtures"


# ---------------------------------------------------------------------------
# _min_max normalisation
# ---------------------------------------------------------------------------

class TestMinMax:
    def test_normal_range(self):
        s = pd.Series([1.0, 3.0, 5.0])
        result = _min_max(s)
        assert result.iloc[0] == pytest.approx(0.0)
        assert result.iloc[1] == pytest.approx(0.5)
        assert result.iloc[2] == pytest.approx(1.0)

    def test_all_equal_returns_half(self):
        s = pd.Series([3.0, 3.0, 3.0])
        result = _min_max(s)
        assert all(v == pytest.approx(0.5) for v in result)

    def test_single_element_returns_half(self):
        s = pd.Series([7.0])
        result = _min_max(s)
        assert result.iloc[0] == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# _quality_flag
# ---------------------------------------------------------------------------

class TestQualityFlag:
    def test_sufficient(self):
        assert _quality_flag(100) == "SUFFICIENT"
        assert _quality_flag(500) == "SUFFICIENT"

    def test_low_signal(self):
        assert _quality_flag(10) == "LOW_SIGNAL"
        assert _quality_flag(99) == "LOW_SIGNAL"

    def test_insufficient(self):
        assert _quality_flag(9) == "INSUFFICIENT"
        assert _quality_flag(0) == "INSUFFICIENT"


# ---------------------------------------------------------------------------
# _classify_status boundaries
# ---------------------------------------------------------------------------

class TestClassifyStatus:
    T = DEFAULT_STATUS_THRESHOLDS

    def test_scale_boundary(self):
        assert _classify_status(70.0, self.T) == "SCALE"
        assert _classify_status(100.0, self.T) == "SCALE"
        assert _classify_status(69.9, self.T) == "HOLD"

    def test_hold_boundary(self):
        assert _classify_status(50.0, self.T) == "HOLD"
        assert _classify_status(49.9, self.T) == "REDUCE"

    def test_reduce_boundary(self):
        assert _classify_status(30.0, self.T) == "REDUCE"
        assert _classify_status(29.9, self.T) == "LOW"

    def test_low(self):
        assert _classify_status(0.0, self.T) == "LOW"
        assert _classify_status(15.0, self.T) == "LOW"


# ---------------------------------------------------------------------------
# score_cities — full pipeline with fixture CSV
# ---------------------------------------------------------------------------

class TestScoreCities:
    def _load(self, filename: str) -> pd.DataFrame:
        return pd.read_csv(FIXTURES / filename)

    def test_standard_city_data_returns_all_cities(self):
        df = self._load("sample_city_data.csv")
        result = score_cities(df)
        assert len(result.scored) == 8
        assert len(result.excluded) == 0

    def test_scores_are_sorted_descending(self):
        df = self._load("sample_city_data.csv")
        result = score_cities(df)
        scores = [r.score for r in result.scored]
        assert scores == sorted(scores, reverse=True)

    def test_highest_roas_lowest_cpa_scores_top(self):
        # Mumbai has highest ROAS + lowest CPA in sample → should be #1
        df = self._load("sample_city_data.csv")
        result = score_cities(df)
        assert result.scored[0].city == "Mumbai"

    def test_missing_column_raises_value_error(self):
        df = pd.DataFrame({"city": ["Mumbai"], "roas": [4.0]})
        with pytest.raises(ValueError, match="missing columns"):
            score_cities(df)

    def test_all_insufficient_returns_empty_scored(self):
        df = self._load("sample_all_insufficient.csv")
        result = score_cities(df)
        assert len(result.scored) == 0
        assert len(result.excluded) == 2
        assert any("INSUFFICIENT" in w for w in result.warnings)

    def test_single_city_score_is_100(self):
        df = self._load("sample_single_city.csv")
        result = score_cities(df)
        assert len(result.scored) == 1
        assert result.scored[0].score == pytest.approx(100.0)
        assert result.single_city_warning is True

    def test_low_signal_cities_included_in_scored(self):
        df = self._load("sample_low_signal.csv")
        result = score_cities(df)
        qualities = {r.city: r.data_quality for r in result.scored}
        assert qualities["Patna"] == "LOW_SIGNAL"
        assert qualities["Guwahati"] == "LOW_SIGNAL"

    def test_state_granularity_works(self):
        df = self._load("sample_state_data.csv")
        result = score_cities(df, granularity="state")
        assert len(result.scored) == 5
        assert result.scored[0].city in ["Maharashtra", "Karnataka", "Delhi"]


# ---------------------------------------------------------------------------
# Data quality flags
# ---------------------------------------------------------------------------

class TestDataQualityFlags:
    def _load(self, filename: str) -> pd.DataFrame:
        return pd.read_csv(FIXTURES / filename)

    def test_sufficient_flag_on_high_conversion_cities(self):
        df = self._load("sample_city_data.csv")
        result = score_cities(df)
        for r in result.scored:
            assert r.data_quality == "SUFFICIENT"

    def test_low_signal_flag_assigned_correctly(self):
        df = self._load("sample_low_signal.csv")
        result = score_cities(df)
        low_signal = [r for r in result.scored if r.data_quality == "LOW_SIGNAL"]
        assert len(low_signal) == 2

    def test_low_signal_plus_low_status_triggers_warning(self):
        # Build a city that has LOW_SIGNAL (10-99 conv) and low ROAS → should get LOW status + warning
        df = pd.DataFrame({
            "city": ["Mumbai", "TestCity"],
            "roas": [5.0, 0.5],  # TestCity has terrible ROAS
            "cpa": [80, 500],
            "conversions": [500, 15],  # TestCity: LOW_SIGNAL
            "spend": [200000, 10000],
            "clicks": [20000, 3000],
        })
        result = score_cities(df)
        test_city = next(r for r in result.scored if r.city == "TestCity")
        assert test_city.data_quality == "LOW_SIGNAL"
        assert test_city.status == "LOW"
        assert len(test_city.warnings) > 0


# ---------------------------------------------------------------------------
# Budget allocation
# ---------------------------------------------------------------------------

class TestBudgetAllocation:
    def _load(self, filename: str) -> pd.DataFrame:
        return pd.read_csv(FIXTURES / filename)

    def test_budget_shares_sum_to_100(self):
        df = self._load("sample_city_data.csv")
        result = allocate(score_cities(df))
        total = sum(r.budget_share_pct for r in result.scored)
        assert total == pytest.approx(100.0, abs=0.1)

    def test_total_budget_allocated_fully(self):
        df = self._load("sample_city_data.csv")
        total = 5_000_000.0
        result = allocate(score_cities(df), total_budget=total)
        allocated = sum(r.recommended_budget for r in result.scored if r.recommended_budget)
        assert allocated == pytest.approx(total, rel=0.01)

    def test_higher_score_gets_higher_budget_share(self):
        df = self._load("sample_city_data.csv")
        result = allocate(score_cities(df))
        for i in range(len(result.scored) - 1):
            assert result.scored[i].budget_share_pct >= result.scored[i + 1].budget_share_pct


# ---------------------------------------------------------------------------
# CLI smoke tests
# ---------------------------------------------------------------------------

class TestCLI:
    def test_cli_table_output_runs_without_error(self, tmp_path):
        from typer.testing import CliRunner
        from spendmap.cli import app

        runner = CliRunner()
        src = FIXTURES / "sample_city_data.csv"
        result = runner.invoke(app, ["--input", str(src), "--format", "table"])
        assert result.exit_code == 0

    def test_cli_csv_output_to_file(self, tmp_path):
        from typer.testing import CliRunner
        from spendmap.cli import app

        runner = CliRunner()
        src = FIXTURES / "sample_city_data.csv"
        out = tmp_path / "out.csv"
        result = runner.invoke(app, ["--input", str(src), "--format", "csv", "--output", str(out)])
        assert result.exit_code == 0
        assert out.exists()
        content = out.read_text()
        assert "Mumbai" in content
        assert "score" in content

    def test_cli_json_output(self, tmp_path):
        from typer.testing import CliRunner
        from spendmap.cli import app
        import json

        runner = CliRunner()
        src = FIXTURES / "sample_city_data.csv"
        out = tmp_path / "out.json"
        result = runner.invoke(app, ["--input", str(src), "--format", "json", "--output", str(out)])
        assert result.exit_code == 0
        payload = json.loads(out.read_text())
        assert "cities" in payload
        assert len(payload["cities"]) == 8

    def test_cli_verbose_flag_adds_signal_columns(self, tmp_path):
        from typer.testing import CliRunner
        from spendmap.cli import app
        import json

        runner = CliRunner()
        src = FIXTURES / "sample_city_data.csv"
        out = tmp_path / "out.json"
        result = runner.invoke(app, ["--input", str(src), "--format", "json", "--output", str(out), "--verbose"])
        assert result.exit_code == 0
        payload = json.loads(out.read_text())
        assert "signals" in payload["cities"][0]

    def test_cli_total_budget_flag(self, tmp_path):
        from typer.testing import CliRunner
        from spendmap.cli import app
        import json

        runner = CliRunner()
        src = FIXTURES / "sample_city_data.csv"
        out = tmp_path / "out.json"
        result = runner.invoke(app, [
            "--input", str(src), "--format", "json",
            "--output", str(out), "--total-budget", "5000000"
        ])
        assert result.exit_code == 0
        payload = json.loads(out.read_text())
        budgets = [c["recommended_budget_inr"] for c in payload["cities"] if c.get("recommended_budget_inr")]
        assert len(budgets) == 8

    def test_cli_state_granularity(self, tmp_path):
        from typer.testing import CliRunner
        from spendmap.cli import app
        import json

        runner = CliRunner()
        src = FIXTURES / "sample_state_data.csv"
        out = tmp_path / "out.json"
        result = runner.invoke(app, [
            "--input", str(src), "--format", "json",
            "--output", str(out), "--granularity", "state"
        ])
        assert result.exit_code == 0
        payload = json.loads(out.read_text())
        assert len(payload["cities"]) == 5
