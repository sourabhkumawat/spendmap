"""Tests for the quickCommerce Ads CSV transformer."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from spendmap.connectors.qcomm_ads import transform

FIXTURES = Path(__file__).parent / "fixtures"


class TestQuickCommerceTransform:
    def test_happy_path_shape_and_columns(self):
        result = transform(FIXTURES / "sample_qcomm_ads.csv")
        assert set(result.columns) == {
            "city",
            "roas",
            "cpa",
            "conversions",
            "spend",
            "clicks",
        }
        assert len(result) > 0

    def test_aggregates_across_dates_and_campaigns(self):
        # sample has 2 dates × 2 campaigns — Bengaluru appears 4 times, must collapse to 1 row
        result = transform(FIXTURES / "sample_qcomm_ads.csv")
        assert result["city"].duplicated().sum() == 0
        bengaluru = result[result["city"] == "Bengaluru"]
        assert len(bengaluru) == 1

    def test_roas_derived_correctly(self):
        result = transform(FIXTURES / "sample_qcomm_ads.csv")
        bengaluru = result[result["city"] == "Bengaluru"].iloc[0]
        (
            bengaluru["revenue"]
            if "revenue" in result.columns
            else (
                round(
                    pd.read_csv(FIXTURES / "sample_qcomm_ads.csv")
                    .query("CITY_NAME == 'Bengaluru'")["REVENUE"]
                    .sum()
                    / pd.read_csv(FIXTURES / "sample_qcomm_ads.csv")
                    .query("CITY_NAME == 'Bengaluru'")["SPEND"]
                    .sum(),
                    4,
                )
            )
        )
        raw = pd.read_csv(FIXTURES / "sample_qcomm_ads.csv")
        total_revenue = raw[raw["CITY_NAME"] == "Bengaluru"]["REVENUE"].sum()
        total_spend = raw[raw["CITY_NAME"] == "Bengaluru"]["SPEND"].sum()
        assert bengaluru["roas"] == pytest.approx(total_revenue / total_spend, rel=1e-3)

    def test_cpa_derived_correctly(self):
        result = transform(FIXTURES / "sample_qcomm_ads.csv")
        raw = pd.read_csv(FIXTURES / "sample_qcomm_ads.csv")
        for city in result["city"]:
            city_rows = raw[raw["CITY_NAME"] == city]
            total_spend = city_rows["SPEND"].sum()
            total_orders = city_rows["ORDERS"].sum()
            row = result[result["city"] == city].iloc[0]
            if total_orders > 0:
                assert row["cpa"] == pytest.approx(total_spend / total_orders, rel=1e-3)
            else:
                assert row["cpa"] == 0.0

    def test_city_with_zero_orders_gets_cpa_zero(self):
        df = pd.DataFrame(
            {
                "CITY_NAME": ["TestCity"],
                "SPEND": [5000],
                "REVENUE": [0],
                "ORDERS": [0],
                "CLICKS": [100],
                "DATE": ["2025-01-01"],
            }
        )
        import tempfile
        import os

        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False, mode="w") as f:
            df.to_csv(f, index=False)
            tmp_path = f.name
        try:
            result = transform(Path(tmp_path))
            assert result.iloc[0]["cpa"] == 0.0
            assert result.iloc[0]["conversions"] == 0
        finally:
            os.unlink(tmp_path)

    def test_malformed_numeric_values_coerced_to_zero(self):
        df = pd.DataFrame(
            {
                "CITY_NAME": ["Mumbai"],
                "SPEND": ["not_a_number"],
                "REVENUE": [1000],
                "ORDERS": [5],
                "CLICKS": [50],
                "DATE": ["2025-01-01"],
            }
        )
        import tempfile
        import os

        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False, mode="w") as f:
            df.to_csv(f, index=False)
            tmp_path = f.name
        try:
            result = transform(Path(tmp_path))
            assert result.iloc[0]["spend"] == 0.0
            assert result.iloc[0]["cpa"] == 0.0  # spend=0 → cpa=0
        finally:
            os.unlink(tmp_path)

    def test_missing_required_column_raises_value_error(self):
        df = pd.DataFrame(
            {
                "CITY_NAME": ["Mumbai"],
                "SPEND": [1000],
                "REVENUE": [2000],
                # ORDERS and CLICKS missing
            }
        )
        import tempfile
        import os

        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False, mode="w") as f:
            df.to_csv(f, index=False)
            tmp_path = f.name
        try:
            with pytest.raises(ValueError, match="missing required columns"):
                transform(Path(tmp_path))
        finally:
            os.unlink(tmp_path)

    def test_output_written_to_file(self, tmp_path):
        out = tmp_path / "out.csv"
        result = transform(FIXTURES / "sample_qcomm_ads.csv", output_path=out)
        assert out.exists()
        written = pd.read_csv(out)
        assert len(written) == len(result)
        assert list(written.columns) == list(result.columns)

    def test_end_to_end_with_scorer(self):
        """Transformer output feeds directly into score_cities without error."""
        from spendmap.scoring.city_scorer import score_cities

        result_df = transform(FIXTURES / "sample_qcomm_ads.csv")
        scoring = score_cities(result_df)
        assert len(scoring.scored) + len(scoring.excluded) == len(result_df)
