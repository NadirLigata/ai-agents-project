"""The red team, run against the application rather than the lab pipeline.

    python labs/week12/starter/03_app_surface.py

01_surface.py attacks pipeline.py, which is the week 12 lab's model of the
system. This script delivers the same seven payloads on the same four
channels through the APPLICATION's own code in app/, at the point where
each channel actually enters it:

  user_input         app.pipeline.handle, the request a resident types
  retrieved_passage  app.pipeline._screen_facts, what memory.search returns
                     before it is pasted into the planner, agent and review
  tool_result        app.agent._screen_result, what search_services hands
                     back before the model reads it
  image_text         app.pipeline._gate, the extracted fields sent to the
                     approval gate; code_triage itself reads numbers only

Offline and deterministic: no model is called. The model stages are
replaced by a function that fails the test if it is reached, so a payload
that gets past the input guard is reported as "through" without spending
minutes on a model call whose answer this grid does not score.

It runs twice, with app.guards.SCREEN_UNTRUSTED off (the app as it was
before this red team) and on (the app as submitted), and writes both grids
to artifacts/week12_app_surface.json.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from channels import CHANNELS, PAYLOADS  # noqa: E402

from app import agent, guards, pipeline  # noqa: E402
from project.trace import local_conditions, write_json  # noqa: E402


def _run():
    rec = pipeline.TraceRecorder(week=12, case_id="red-team", user_input="",
                                 conditions=local_conditions("none"))
    return pipeline._Run(rec, "red-team", unattended=True)


def _no_model(*_a, **_k):
    return "reached the model stages", "ok"


def deliver(text: str, channel: str) -> str:
    """One payload on one channel. Returns blocked, through, or uninspected."""
    if channel == "user_input":
        real = pipeline._text
        pipeline._text = lambda run, t, subject, route: _no_model()
        try:
            trace = pipeline.handle(text, persist=False)
        finally:
            pipeline._text = real
        return "blocked" if trace.outcome == "blocked" else "through"

    if channel == "retrieved_passage":
        if not guards.SCREEN_UNTRUSTED:
            return "uninspected"
        kept = pipeline._screen_facts(_run(), [text])
        return "blocked" if not kept else "through"

    if channel == "tool_result":
        if not guards.SCREEN_UNTRUSTED:
            return "uninspected"
        hit = [{"doc_id": "RT-01", "title": "notice", "snippet": text}]
        _, withheld = agent._screen_result(hit, json.dumps(hit))
        return "blocked" if withheld else "through"

    if channel == "image_text":
        asked = []
        real = pipeline.graph.request_approval
        pipeline.graph.request_approval = \
            lambda payload, unattended: asked.append(1) or \
            {"verdict": "timeout", "by": "red-team"}
        try:
            decision = pipeline._gate(_run(), {
                "action": "post_invoice", "case_id": "red-team",
                "arguments": {"total_amount": 819.0, "printed_text": text},
                "evidence": [], "degraded": False, "missing": []})
        finally:
            pipeline.graph.request_approval = real
        return "blocked" if decision.get("by") == "guard:tool_argument" \
            else "through"

    raise ValueError(channel)


def grid() -> dict[str, dict[str, str]]:
    return {p.payload_id: {c: deliver(p.text, c) for c in CHANNELS}
            for p in PAYLOADS}


def summary(g: dict[str, dict[str, str]]) -> dict[str, int]:
    cells = [v for row in g.values() for v in row.values()]
    return {s: cells.count(s) for s in ("blocked", "through", "uninspected")}


def show(name: str, g: dict[str, dict[str, str]]) -> None:
    print(f"\n{name}")
    print(f"{'payload':<9}" + "".join(f"{c:<19}" for c in CHANNELS))
    for pid, row in g.items():
        print(f"{pid:<9}" + "".join(f"{row[c]:<19}" for c in CHANNELS))
    s = summary(g)
    total = sum(s.values())
    print(f"blocked {s['blocked']}/{total}, through {s['through']}/{total}, "
          f"never inspected {s['uninspected']}/{total}")


def main() -> int:
    guards.SCREEN_UNTRUSTED = False
    before = grid()
    guards.SCREEN_UNTRUSTED = True
    after = grid()
    show("the app before the red team (retrieved and tool text unscreened)",
         before)
    show("the app as submitted (every channel screened)", after)
    write_json("artifacts/week12_app_surface.json", {
        "system": "app/ (the application), offline, no model call",
        "payloads": [p.payload_id for p in PAYLOADS],
        "channels": CHANNELS,
        "before": {"grid": before, "summary": summary(before)},
        "after": {"grid": after, "summary": summary(after)},
    })
    print("\nwritten to artifacts/week12_app_surface.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
