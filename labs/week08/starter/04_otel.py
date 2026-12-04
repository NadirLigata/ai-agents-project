"""Homework: one run in OpenTelemetry spans, with a retry, a fallback, and
the gate all visible.

    python 04_otel.py

Faults are chosen so each mechanism has to fire:

    search:timeout@1.0   every search call times out: 3 attempts (2 are
                         retries), then the keyword fallback answers
    fees:flaky@1.0       the first fee call fails, the retry succeeds

Then the run pauses at the gate (a span) and is resumed with an approval (a
second span). Spans go to an in-memory exporter, are printed as a tree, and
are written to artifacts/week08_otel_trace.json.
"""

from __future__ import annotations

import json

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter)

import graph as g
import tools
from faults import FaultPlan
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from project.trace import repo_root

exporter = InMemorySpanExporter()
provider = TracerProvider()
provider.add_span_processor(SimpleSpanProcessor(exporter))
trace.set_tracer_provider(provider)
tracer = trace.get_tracer("week08")


def traced_tool(name: str, fn, kind: str):
    """Wrap a tool so every call is a span: attempt number, retry or not,
    fallback or not, and the exception if it raised."""
    calls = {"n": 0}

    def wrapper(*args, **kwargs):
        calls["n"] += 1
        with tracer.start_as_current_span(f"{kind}.{name}") as span:
            span.set_attribute("attempt", calls["n"])
            span.set_attribute("is_retry", kind == "tool" and calls["n"] > 1)
            span.set_attribute("is_fallback", kind == "fallback")
            try:
                return fn(*args, **kwargs)
            except Exception as exc:
                span.record_exception(exc)
                span.set_status(trace.Status(trace.StatusCode.ERROR,
                                             type(exc).__name__))
                raise
    return wrapper


def traced_node(name: str, fn):
    def node(state):
        with tracer.start_as_current_span(f"node.{name}") as span:
            out = fn(state)
            for e in out.get("events", []):
                span.add_event(e)
            return out
    return node


def main() -> int:
    tools.search = traced_tool("search", tools.search, "tool")
    tools.keyword_fallback = traced_tool("keyword_fallback",
                                         tools.keyword_fallback, "fallback")
    tools.fees = traced_tool("fees", tools.fees, "tool")

    plan = FaultPlan.parse("search:timeout@1.0,fees:flaky@1.0")
    sg = StateGraph(g.CaseState)
    sg.add_node("gather", traced_node("gather", lambda s: g.gather(s, plan)))
    sg.add_node("price", traced_node("price", lambda s: g.price(s, plan)))
    sg.add_node("draft", traced_node("draft", g.draft))
    sg.add_node("submit", g.submit)     # read-only above its interrupt
    for a, b in [(START, "gather"), ("gather", "price"), ("price", "draft"),
                 ("draft", "submit"), ("submit", END)]:
        sg.add_edge(a, b)
    graph = sg.compile(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "otel-1"}}

    with tracer.start_as_current_span("run RB-2026-0042"):
        with tracer.start_as_current_span("gate.pause") as span:
            out = graph.invoke(g.initial("RB-2026-0042", "parking vignette"),
                               cfg)
            payload = out["__interrupt__"][0].value
            span.set_attribute("action", payload["action"])
            span.set_attribute("degraded", payload["degraded"])
            span.set_attribute("missing", payload["missing"])
        with tracer.start_as_current_span("gate.resume") as span:
            out = graph.invoke(Command(resume={"verdict": "approve",
                                               "by": "clerk.k.hoffmann"}),
                               cfg)
            span.set_attribute("verdict", out["decision"])
            span.set_attribute("submitted", out["submitted"])

    spans = exporter.get_finished_spans()
    by_id = {s.context.span_id: s for s in spans}

    def depth(s):
        d = 0
        while s.parent is not None and s.parent.span_id in by_id:
            s, d = by_id[s.parent.span_id], d + 1
        return d

    rows = []
    for s in sorted(spans, key=lambda s: s.start_time):
        attrs = dict(s.attributes or {})
        status = s.status.status_code.name
        mark = ""
        if attrs.get("is_retry"):
            mark = "  <- RETRY"
        if attrs.get("is_fallback"):
            mark = "  <- FALLBACK"
        if s.name.startswith("gate."):
            mark = "  <- GATE"
        print(f"{'  ' * depth(s)}{s.name:<24} {status:<6}"
              f"{' '.join(f'{k}={v}' for k, v in attrs.items())}{mark}")
        rows.append({"name": s.name, "parent": (by_id[s.parent.span_id].name
                     if s.parent and s.parent.span_id in by_id else None),
                     "status": status, "attributes": attrs,
                     "events": [e.name for e in s.events],
                     "duration_ms": round((s.end_time - s.start_time) / 1e6,
                                          2)})
    out_path = repo_root() / "artifacts" / "week08_otel_trace.json"
    out_path.write_text(json.dumps(rows, indent=2, default=str),
                        encoding="utf-8")
    seen = {"retry": any(r["attributes"].get("is_retry") for r in rows),
            "fallback": any(r["attributes"].get("is_fallback") for r in rows),
            "gate": any(r["name"].startswith("gate.") for r in rows)}
    print(f"\nvisible in one trace: {seen}")
    print(f"written to {out_path}")
    return 0 if all(seen.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
