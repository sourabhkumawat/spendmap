"""Budget allocation: converts city scores to recommended spend percentages.

Formula: budget_share = city_score / sum(all_city_scores)
Optional: multiply by total_budget to get absolute INR amounts.

Known v1 limitation: single total budget input. Multi-campaign / multi-objective
allocation is not supported — flagged in CLI output.
"""

from __future__ import annotations

from spendmap.scoring.city_scorer import CityResult, ScoringResult


def allocate(result: ScoringResult, total_budget: float | None = None) -> ScoringResult:
    """Mutates scored CityResult objects in-place with budget_share_pct and recommended_budget."""
    scored = result.scored
    if not scored:
        return result

    score_sum = sum(r.score for r in scored)
    if score_sum == 0:
        # Fallback: equal distribution
        share = 100.0 / len(scored)
        for r in scored:
            r.budget_share_pct = round(share, 2)
            if total_budget is not None:
                r.recommended_budget = round(total_budget * share / 100, 2)
        return result

    for r in scored:
        r.budget_share_pct = round((r.score / score_sum) * 100, 2)
        if total_budget is not None:
            r.recommended_budget = round(total_budget * r.budget_share_pct / 100, 2)

    return result
