# TODOS

## P2 — Movement Tracking (`--compare` flag)
**What:** Save each run's output to `~/.spendmap/history/` and compare
current vs. previous run to show trend arrows (Mumbai: SCALE ↑ from HOLD, score +8).
**Why:** Single-run scores are less actionable than trend direction — marketers want
to know if a city is improving or declining, not just its current status.
**How to apply:** Adds a local state store (~/.spendmap/history/). Keep it
simple: store CSV per run, keyed by date. Read last run on --compare flag.
**Effort:** M (human: ~2 days / CC: ~20 min)
**Depends on:** 4+ weeks of scored data to be meaningful. Do after MVP is validated.
**Priority:** P2
