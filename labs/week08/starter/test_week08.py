"""Stretch: assert the gate fires with no human present, plus the ladder.

    python -m pytest test_week08.py -q

No model, no network. The graph is resumed programmatically with
Command(resume=...), which is the answer to "how do you test a pause".
"""

from __future__ import annotations

from faults import FaultPlan
from graph import build, initial
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from retry import StepPolicy, call_with_policy

import tools
from graph import validate_fee

CFG = {"configurable": {"thread_id": "t1"}}


def _paused():
    graph = build(FaultPlan.parse(""), InMemorySaver())
    out = graph.invoke(initial("RB-TEST", "parking vignette"), CFG)
    return graph, out


def test_gate_fires_and_nothing_is_submitted_before_an_answer():
    graph, out = _paused()
    assert "__interrupt__" in out
    payload = out["__interrupt__"][0].value
    assert payload["action"] == "submit_case"
    assert payload["arguments"]["fee"] == {"fee_eur": 60.0, "period": "year"}
    assert "draft" not in payload          # no model-written text
    assert graph.get_state(CFG).next == ("submit",)
    assert not graph.get_state(CFG).values["submitted"]


def test_timeout_fails_closed():
    graph, _ = _paused()
    out = graph.invoke(Command(resume={"verdict": "timeout",
                                       "by": "system:timeout"}), CFG)
    assert out["submitted"] is False
    assert out["decision"] == "timeout"
    assert "escalated:held_for_a_person" in out["events"]


def test_edit_submits_the_edited_arguments():
    graph, _ = _paused()
    out = graph.invoke(Command(resume={
        "verdict": "edit", "by": "clerk",
        "arguments": {"fee": {"fee_eur": 55.0, "period": "year"}}}), CFG)
    assert out["submitted"] is True
    assert out["fee"]["fee_eur"] == 55.0


def test_drift_is_not_retried():
    plan = FaultPlan.parse("fees:drift@1.0")
    res = call_with_policy(tools.fees, plan, "parking vignette",
                           policy=StepPolicy(attempts=3, base_delay=0.0),
                           validate=validate_fee)
    assert not res.ok and res.tries == 1


def test_flaky_recovers_on_retry():
    plan = FaultPlan.parse("fees:flaky@1.0")
    res = call_with_policy(tools.fees, plan, "parking vignette",
                           policy=StepPolicy(attempts=3, base_delay=0.0),
                           validate=validate_fee)
    assert res.ok and res.tries == 2


def test_degraded_answer_names_what_is_missing():
    graph = build(FaultPlan.parse("fees:server_error@1.0"), InMemorySaver())
    graph.invoke(initial("RB-TEST", "parking vignette"), CFG)
    text = graph.get_state(CFG).values["draft"]
    assert "Missing: fee" in text
