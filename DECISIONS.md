# Decisions
2026-09-20: Temp 0 — all cells 1/12 distinct on both recording and live run; deterministic, matches.
2026-09-20: closed_short stays 1/12 even at temp 1.0 — answer is one near-certain token, so sampling still converges; temperature isn't "broken."
2026-09-20: Exact-string tests only pass reliably on temp 0 and closed_short; open_list/open_reasoning at temp 1.0 need meaning-based comparison, not exact match.

You can only trust exact output repetition when the task is closed/low-entropy or temperature is 0; open-ended prompts at higher temperature need meaning-based comparison, not string equality, to test reliably.

#Decisions week 2
2026-09-29: TODO 6a — Few-shot moved every field: category +1, urgency +3, due_date +3, quote +1. Nothing stayed flat. urgency and due_date moved most.
2026-09-29: TODO 6b — Nothing got worse this run. Quote stayed at 10/10 rather than regressing, likely because the few-shot examples used genuinely verbatim quotes (asserted in code), avoiding the tidied-quote trap the fixture warns about.
2026-09-29: TODO 6c — Did not inspect individual failure lines this run (only board.failures counts, not the printed lines), so cannot yet say whether remaining category/due_date errors are the same documents failing differently or different documents entirely. Worth checking before trusting the "improvement" fully.
2026-09-29: TODO 6d — Would tentatively ship few-shot: every field improved, none regressed, on a live (non-replay) run. Caveat: only 10 documents, so a one-document swing on category is not a strong signal, and the cost is real — 336 extra input tokens/call, 336,000/1000 calls, forever. What would change my mind: a few-shot regression on the larger week 10 gold set, or a shift of that 336-token cost against a tight budget.

2026-09-29: TODO 8 — Variant tested: "role" (no assignment given, chose this one; documented here). Change: prepended "You are a senior service desk analyst." to the few-shot prompt, nothing else changed.
2026-09-29: Result vs baseline (live run): category +1, urgency +0, due_date -1, quote -1, invalid 0. The docstring predicted a persona would "buy close to nothing" — that held for urgency but not for the other three fields, which moved in both directions. Net effect is close to a wash, but "wash" here means two fields regressed while one improved, not that nothing happened.
2026-09-29: quote regressing is notable since it had been perfect (10/10) in the few-shot baseline — the persona line may be subtly nudging the model's output style even though it has nothing to do with the extraction task itself. Ten documents is too few to be confident this is a real, repeatable effect rather than noise from one flipped case.