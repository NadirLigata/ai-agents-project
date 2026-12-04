"""Stage: the human approval gate. Week 8, written for this application.

Exactly one step is gated: submitting a case, the one action the help desk
cannot take back. Everything else (search, routing, extraction, the agent's
answer) is read-only or can be corrected afterwards, and gating those would
train the approver to click through.

    request_approval(payload, unattended) -> {"verdict", "by", "arguments"}

A small LangGraph of its own, two nodes:

    ask      interrupt(payload). Read-only above the interrupt, because the
             node re-executes from its first line on resume, and a write
             there happens twice while the state shows it once (week 8,
             proven in labs/week08/starter/03_duplicate.py).
    record   appends the decision record to artifacts/approvals.jsonl. A
             separate node AFTER the interrupt, so it runs exactly once.

Checkpoints go to artifacts/approvals.sqlite, so a pause survives the
process and can be answered from another one:

    python -m app.graph list
    python -m app.graph resume <thread> approve|reject
    python -m app.graph resume <thread> edit urgency=urgent category=billing
    python -m app.graph sweep [--timeout SECONDS]

Three ways a pause ends:

    unattended (batch, week 10)   answered at once with the timeout default
    attended at a terminal        the approver answers on the console
    attended, no terminal         left paused ("pending"); answer it later
                                  with `resume`, or `sweep` times it out

The timeout default is "timeout": NOT submitted, held for a person. Fail
closed, because the action is irreversible: an unanswered approval must
never turn into a submission. That protects the resident from a case filed
with figures nobody checked; the cost is that the case waits.
"""

from __future__ import annotations

import getpass
import json
import sys
import uuid
from datetime import datetime, timezone
from typing import TypedDict

from project.trace import repo_root

DB = repo_root() / "artifacts" / "approvals.sqlite"
RECORDS = repo_root() / "artifacts" / "approvals.jsonl"
APPROVAL_TIMEOUT_S = 24 * 3600
TIMEOUT_DECISION = {"verdict": "timeout", "by": "system:timeout",
                    "arguments": {}}
VERDICTS = ("approve", "edit", "reject")


class GateState(TypedDict):
    payload: dict
    decision: dict


def _ask(state: GateState) -> dict:
    from langgraph.types import interrupt
    # Read only above this line.
    decision = interrupt(state["payload"])
    return {"decision": decision}


def _record(state: GateState) -> dict:
    payload, decision = state["payload"], state["decision"]
    proposed = payload.get("arguments", {})
    final = (decision.get("arguments") or proposed
             if decision.get("verdict") == "edit" else proposed)
    entry = {
        "case_id": payload.get("case_id"), "action": payload.get("action"),
        "verdict": decision.get("verdict"), "by": decision.get("by"),
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "arguments_proposed": proposed,
        "arguments_submitted": (final if decision.get("verdict")
                                in ("approve", "edit") else None),
        "changed": {k: {"from": proposed.get(k), "to": final.get(k)}
                    for k in sorted(set(proposed) | set(final))
                    if proposed.get(k) != final.get(k)},
        "degraded": payload.get("degraded"),
        "missing": payload.get("missing"),
    }
    RECORDS.parent.mkdir(parents=True, exist_ok=True)
    with RECORDS.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return {}


def _graph(saver):
    from langgraph.graph import END, START, StateGraph
    g = StateGraph(GateState)
    g.add_node("ask", _ask)
    g.add_node("record", _record)
    g.add_edge(START, "ask")
    g.add_edge("ask", "record")
    g.add_edge("record", END)
    return g.compile(checkpointer=saver)


def _saver():
    from langgraph.checkpoint.sqlite import SqliteSaver
    DB.parent.mkdir(parents=True, exist_ok=True)
    return SqliteSaver.from_conn_string(str(DB))


def _resume(thread: str, decision: dict) -> dict:
    from langgraph.types import Command
    with _saver() as saver:
        graph = _graph(saver)
        cfg = {"configurable": {"thread_id": thread}}
        if not graph.get_state(cfg).next:
            raise SystemExit(f"{thread} is not waiting for an approval")
        graph.invoke(Command(resume=decision), cfg)
    return decision


def _console_decision(payload: dict) -> dict:
    print("\n  APPROVAL NEEDED: " + payload["action"]
          + f" for {payload['case_id']}")
    print(f"    arguments: {payload['arguments']}")
    print(f"    evidence:  {payload['evidence']}")
    if payload.get("degraded"):
        print(f"    DEGRADED, missing: {payload.get('missing')}")
    answer = input("  approve / reject / edit key=value ... > ").split()
    verdict = answer[0].lower() if answer else "reject"
    if verdict not in VERDICTS:
        verdict = "reject"
    decision = {"verdict": verdict, "by": f"console:{getpass.getuser()}",
                "arguments": {}}
    if verdict == "edit":
        edited = dict(payload["arguments"])
        for pair in answer[1:]:
            key, _, value = pair.partition("=")
            edited[key] = value
        decision["arguments"] = edited
    return decision


def request_approval(payload: dict, unattended: bool = False) -> dict:
    """Pause at the gate, and return the approver's decision."""
    thread = f"{payload['case_id']}-{uuid.uuid4().hex[:8]}"
    cfg = {"configurable": {"thread_id": thread}}
    with _saver() as saver:
        graph = _graph(saver)
        graph.invoke({"payload": payload, "decision": {}}, cfg)

    if unattended:
        # Nobody is coming (batch mode): the timeout default, immediately.
        decision = dict(TIMEOUT_DECISION, by="unattended:timeout-default")
        return _resume(thread, decision)
    if sys.stdin.isatty():
        return _resume(thread, _console_decision(payload))
    print(f"  approval pending: python -m app.graph resume {thread} "
          f"approve|reject|edit", file=sys.stderr)
    return {"verdict": "pending", "by": "awaiting an approver",
            "arguments": {}, "thread": thread}


# --------------------------------------------------------------------------
# Answering from another process
# --------------------------------------------------------------------------

def _paused() -> list[tuple[str, str]]:
    """(thread, created_at) for every approval still waiting."""
    out, seen = [], set()
    with _saver() as saver:
        graph = _graph(saver)
        # Materialize first: SqliteSaver holds its lock while list() yields,
        # so calling get_state inside the loop deadlocks.
        for tup in list(saver.list(None)):
            thread = tup.config["configurable"]["thread_id"]
            if thread in seen:
                continue
            seen.add(thread)
            snap = graph.get_state({"configurable": {"thread_id": thread}})
            if snap.next:
                out.append((thread, snap.created_at))
    return out


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "list"
    if cmd == "list":
        for thread, at in _paused():
            print(f"{thread}  paused at {at}")
        return 0
    if cmd == "resume":
        thread, verdict = argv[1], argv[2]
        if verdict not in VERDICTS:
            raise SystemExit(f"verdict must be one of {VERDICTS}")
        edits = dict(p.partition("=")[::2] for p in argv[3:] if "=" in p)
        decision = {"verdict": verdict, "by": f"cli:{getpass.getuser()}",
                    "arguments": {}}
        if verdict == "edit":
            from langgraph.types import Command  # noqa: F401
            with _saver() as saver:
                snap = _graph(saver).get_state(
                    {"configurable": {"thread_id": thread}})
            decision["arguments"] = {**snap.values["payload"]["arguments"],
                                     **edits}
        _resume(thread, decision)
        print(f"{thread}: {verdict}, recorded in {RECORDS.name}")
        return 0
    if cmd == "sweep":
        timeout = APPROVAL_TIMEOUT_S
        if "--timeout" in argv:
            timeout = float(argv[argv.index("--timeout") + 1])
        now = datetime.now(timezone.utc)
        for thread, at in _paused():
            waited = (now - datetime.fromisoformat(at)).total_seconds()
            if waited >= timeout:
                _resume(thread, dict(TIMEOUT_DECISION))
                print(f"{thread}: timed out after {waited:.0f}s, "
                      f"not submitted")
        return 0
    raise SystemExit("usage: python -m app.graph list|resume|sweep")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
