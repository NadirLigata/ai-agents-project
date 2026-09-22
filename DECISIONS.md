# Decisions
2026-09-20: Temp 0 — all cells 1/12 distinct on both recording and live run; deterministic, matches.
2026-09-20: closed_short stays 1/12 even at temp 1.0 — answer is one near-certain token, so sampling still converges; temperature isn't "broken."
2026-09-20: Exact-string tests only pass reliably on temp 0 and closed_short; open_list/open_reasoning at temp 1.0 need meaning-based comparison, not exact match.

You can only trust exact output repetition when the task is closed/low-entropy or temperature is 0; open-ended prompts at higher temperature need meaning-based comparison, not string equality, to test reliably.