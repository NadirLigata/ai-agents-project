"""Checkpoint 2, last item: a write above the interrupt, proven to duplicate.

    python 03_duplicate.py start
    python 03_duplicate.py resume

The same graph as 02_gate.py, except that the gated node first appends a
line to a file (a stand-in for "write the case file" or "send the email")
and THEN calls the real submit(), which interrupts. That is exactly the
mistake graph.submit's docstring forbids, made on purpose so it can be
counted.

After `resume` it compares two numbers:

    how many times the write happened    lines in the side-effect file
    how many times the state shows it    entries in state["side_effects"]

The first execution never returns (interrupt raises to persist the pause),
so its return value is thrown away, while the line it wrote to the file is
not. Expected: two writes, one entry.
"""

from __future__ import annotations

import sys

from faults import FaultPlan
from graph import CaseState, draft, gather, initial, price, submit
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from project.trace import repo_root

DB = repo_root() / "artifacts" / "week08_duplicate.sqlite"
EFFECTS = repo_root() / "artifacts" / "week08_side_effect.log"
CASE = "RB-2026-0042"


def submit_with_write_above(state: CaseState) -> dict:
    # THE MISTAKE: an outside-world write above the interrupt.
    with EFFECTS.open("a", encoding="utf-8") as f:
        f.write(f"case file written for {state['case_id']}\n")
    result = submit(state)              # interrupts here on the first run
    return {**result,
            "side_effects": ["WROTE_CASE_FILE",
                             *result.get("side_effects", [])]}


def build(plan: FaultPlan, saver):
    graph = StateGraph(CaseState)
    graph.add_node("gather", lambda s: gather(s, plan))
    graph.add_node("price", lambda s: price(s, plan))
    graph.add_node("draft", draft)
    graph.add_node("submit", submit_with_write_above)
    graph.add_edge(START, "gather")
    graph.add_edge("gather", "price")
    graph.add_edge("price", "draft")
    graph.add_edge("draft", "submit")
    graph.add_edge("submit", END)
    return graph.compile(checkpointer=saver)


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "start"
    cfg = {"configurable": {"thread_id": CASE}}
    DB.parent.mkdir(parents=True, exist_ok=True)
    if mode == "start":
        DB.unlink(missing_ok=True)
        EFFECTS.unlink(missing_ok=True)

    with SqliteSaver.from_conn_string(str(DB)) as saver:
        graph = build(FaultPlan.parse(""), saver)
        if mode == "start":
            graph.invoke(initial(CASE, "parking vignette"), cfg)
            print(f"  paused. writes so far: "
                  f"{len(EFFECTS.read_text().splitlines())}")
            print("  now run: python 03_duplicate.py resume")
            return 0

        out = graph.invoke(Command(resume={"verdict": "approve",
                                           "by": "clerk.k.hoffmann"}), cfg)
        writes = len(EFFECTS.read_text().splitlines())
        shown = out["side_effects"].count("WROTE_CASE_FILE")
        print(f"  side_effects in state: {out['side_effects']}")
        print(f"  the write HAPPENED {writes} times "
              f"(lines in {EFFECTS.name})")
        print(f"  the state SHOWS it {shown} time(s)")
        print("  A run that looks clean wrote the case file twice."
              if writes > shown else "  no duplicate")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
