"""DECISIONS.md entry 4: memory off against memory on, measured.

    python 04_memory_compare.py            # all tasks, LARGE model
    python 04_memory_compare.py --runs 2   # repeat each condition

A returning resident asks for something that depends on facts they gave in
an earlier conversation. The same model, prompt and tool loop run twice:

    memory off   the agent can only ask the resident (ask_resident)
    memory on    the agent can also recall() from the store, scoped to
                 this resident before anything is scored, exactly as in
                 memory.py

The resident is simulated from the same fact sheet the store was seeded
with, so both conditions can reach the same information. What differs is
where it comes from: a stored fact, or another round trip to a person.

Reported per condition: tokens (prompt plus completion, summed over every
model call), model calls, resident turns (questions put back to the
resident), and whether the final answer carries the facts the task needs.
"Turns to finish" in DECISIONS.md is resident turns, because that is the
cost a resident feels; model calls are reported beside it.

The store is a temporary file, never artifacts/memory_store.json. The
memory is in-process here rather than over MCP so the comparison changes
one thing only (whether recall exists); the wire was block 2's subject.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from memory import MemoryStore  # noqa: E402

from project.models import LARGE, client_for  # noqa: E402

SUBJECT = "A. Muller"

# What the resident told us last time. Seeded into the store for memory on,
# and used by the simulated resident to answer questions in both conditions.
FACTS = [
    ("language", "prefers German for all letters"),
    ("address", "lives at 12 Rue de la Gare, Remerbaach"),
    ("collection_day", "usual bulky waste collection day is Thursday"),
    ("contact", "wants to be contacted by email, not phone"),
]

TASKS = [
    {"id": "M-01",
     "message": "Hello, it's A. Muller again. Please confirm my bulky waste "
                "pickup on my usual day, sent to my address.",
     "needs": [["thursday"], ["12 rue de la gare", "rue de la gare"]]},
    {"id": "M-02",
     "message": "Hi, A. Muller here. Which language will the confirmation "
                "letter be in, and how will you contact me about it?",
     "needs": [["german"], ["email", "e-mail"]]},
    {"id": "M-03",
     "message": "A. Muller. Book me the usual collection slot please, and "
                "tell me which day it will be.",
     "needs": [["thursday"]]},
]

SYSTEM = """\
You are the help desk of Remerbaach, a Luxembourg commune, talking to a \
returning resident. Their request may depend on things they told the desk \
before (language, address, usual collection day, how to contact them).

Never invent a personal detail. If you need one, get it with a tool.
{memory_line}\
ask_resident   asks the resident one question and returns their reply. \
Every question costs the resident a turn, so do not ask for something you \
can already find.

When you have what you need, reply to the resident in one short final \
message that states the details you used. Do not call a tool in that \
final message."""

MEMORY_LINE = (
    "recall         searches what this resident told the desk in earlier "
    "conversations. Use it FIRST for any personal detail. An empty result "
    "means nothing is remembered, so then ask the resident.\n")

TOOL_ASK = {"type": "function", "function": {
    "name": "ask_resident",
    "description": "Ask the resident one question. Returns their reply. "
                   "Costs the resident a turn.",
    "parameters": {"type": "object", "properties": {
        "question": {"type": "string"}}, "required": ["question"]}}}

TOOL_RECALL = {"type": "function", "function": {
    "name": "recall",
    "description": "Search facts this resident gave in earlier "
                   "conversations. Query with the words a fact would "
                   "contain, e.g. 'address' or 'language'. Returns a list; "
                   "empty means nothing is remembered.",
    "parameters": {"type": "object", "properties": {
        "query": {"type": "string"}}, "required": ["query"]}}}


def resident_reply(question: str, sheet: MemoryStore) -> str:
    """The simulated resident: answers from the fact sheet, two facts max."""
    found = sheet.search(SUBJECT, question.replace("_", " "), k=2)
    return "; ".join(found) if found else "Sorry, what exactly do you need?"


def run_task(task: dict, memory_on: bool, store: MemoryStore,
             sheet: MemoryStore, max_steps: int = 8) -> dict:
    client = client_for(LARGE)
    tools = [TOOL_RECALL, TOOL_ASK] if memory_on else [TOOL_ASK]
    messages = [
        {"role": "system", "content": SYSTEM.format(
            memory_line=MEMORY_LINE if memory_on else "")},
        {"role": "user", "content": task["message"]},
    ]
    tokens = calls = resident_turns = recalls = 0
    answer, capped = "", True
    started = time.monotonic()
    for _ in range(max_steps):
        response = client.chat.completions.create(
            model=LARGE.name, messages=messages, tools=tools,
            temperature=0)
        calls += 1
        if response.usage:
            tokens += response.usage.prompt_tokens + \
                response.usage.completion_tokens
        msg = response.choices[0].message
        if not msg.tool_calls:
            answer, capped = msg.content or "", False
            break
        messages.append({"role": "assistant", "content": msg.content or "",
                         "tool_calls": [tc.model_dump() for tc in
                                        msg.tool_calls]})
        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            if tc.function.name == "recall" and memory_on:
                recalls += 1
                result = json.dumps(store.search(
                    SUBJECT, str(args.get("query", "")), k=3))
            elif tc.function.name == "ask_resident":
                resident_turns += 1
                result = resident_reply(str(args.get("question", "")), sheet)
            else:
                result = f"ERROR: unknown tool {tc.function.name}"
            messages.append({"role": "tool", "tool_call_id": tc.id,
                             "content": result})
    low = answer.lower()
    correct = bool(answer) and all(
        any(opt in low for opt in group) for group in task["needs"])
    return {"task": task["id"], "memory": "on" if memory_on else "off",
            "tokens": tokens, "model_calls": calls,
            "resident_turns": resident_turns, "recall_calls": recalls,
            "correct": correct, "capped": capped,
            "seconds": round(time.monotonic() - started, 1),
            "answer": answer[:300]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=1)
    args = parser.parse_args()

    tmp = Path(tempfile.mkdtemp()) / "memory_store.json"
    store = MemoryStore(path=tmp)
    for kind, text in FACTS:
        store.write(SUBJECT, kind, text)
    # Another resident's facts, so the subject boundary is exercised too.
    store.write("B. Schmit", "collection_day", "usual day is Monday")
    sheet = MemoryStore.load(tmp)   # the resident's own copy of the facts

    rows = []
    for _ in range(args.runs):
        for task in TASKS:
            for memory_on in (False, True):
                row = run_task(task, memory_on, store, sheet)
                rows.append(row)
                print(f"{row['task']} memory {row['memory']:<3} "
                      f"tokens {row['tokens']:>6} calls {row['model_calls']} "
                      f"resident {row['resident_turns']} "
                      f"recall {row['recall_calls']} "
                      f"correct {row['correct']} {row['seconds']}s",
                      flush=True)

    print(f"\nmodel {LARGE.name}, temperature 0, {args.runs} run(s), "
          f"{len(TASKS)} tasks\n")
    print(f"{'':<12}{'tokens':>8}{'model calls':>13}{'resident turns':>16}"
          f"{'correct':>9}")
    summary = {}
    for mode in ("off", "on"):
        mine = [r for r in rows if r["memory"] == mode]
        summary[mode] = {
            "tokens": sum(r["tokens"] for r in mine),
            "model_calls": sum(r["model_calls"] for r in mine),
            "resident_turns": sum(r["resident_turns"] for r in mine),
            "correct": sum(r["correct"] for r in mine), "of": len(mine)}
        s = summary[mode]
        print(f"memory {mode:<5}{s['tokens']:>8}{s['model_calls']:>13}"
              f"{s['resident_turns']:>16}{s['correct']:>6}/{s['of']}")

    out = Path(__file__).parent / "artifacts" / "memory_compare.json"
    out.write_text(json.dumps({"model": LARGE.name, "runs": args.runs,
                               "summary": summary, "rows": rows}, indent=2),
                   encoding="utf-8")
    print(f"\nwritten to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
