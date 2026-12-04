"""Stage: the planner and the reviewer. Week 5, written for this application.

Week 5 built a planner, a free plan validator, and a reviewer against a toy
repository. The pattern carries over; the repository does not. So:

    Plan(goal, steps)                flat, as week 5 measured; no suspect_file
    validate_plan(plan)              free checks against tools.REGISTRY
    Verdict(decision, reason)
    make_plan(question) -> Plan      week 5's planner, re-aimed at the help desk
    review(...) -> None              a pass-through BY DESIGN, see below
    MODEL_NAME                       qwen2.5:7b, the model week 5 ran on

The reviewer is not shipped. Week 5 (DECISIONS.md, 2026-11-07, entry 5): in
the recording it rejected all three proposals, including two correct ones
(C scored 0/3 against the planner alone at 2/3), for about 1,690 extra
tokens and 14 s per run. A check that blocks correct answers costs more than
it catches. `review` therefore returns None, which the pipeline records as
"not reviewed", never as an approval. This is a design decision, not a
skipped stage, so it carries no @stub marker.
"""

from __future__ import annotations

import os
import re
from typing import Literal

from pydantic import BaseModel, Field

from project.models import LARGE

from . import tools

MODEL_NAME = LARGE.name

# The pydantic-ai startup banner would print into every run's output.
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")


class Plan(BaseModel):
    goal: str
    steps: list[str]


class Verdict(BaseModel):
    decision: Literal["approve", "reject"]
    reason: str = Field(max_length=200)


PLANNER_PROMPT = (
    "You plan how a help desk agent for the commune of Remerbaach will "
    "answer one question from a resident. Do not answer the question "
    "yourself and do not call anything: you only write a plan that is "
    "checked before the agent runs.\n"
    "The agent can use two tools, named search_services (it searches the "
    "commune handbook) and compute (it does one piece of arithmetic).\n"
    "Write between two and six short steps. When a step uses a tool, write "
    "the tool's name exactly. Always search the handbook before answering, "
    "and never plan to invent a fee, date, form or phone number.")

_planner = None


def _get_planner():
    """Built on first use, so importing the app needs no model server."""
    global _planner
    if _planner is None:
        from pydantic_ai import Agent, PromptedOutput

        from project.models import pydantic_ai_model
        # PromptedOutput: the plan comes back as JSON text, not as a tool
        # call. With tool-call output, qwen2.5:7b answered with an empty
        # message three times in a row (UnexpectedModelBehavior, measured
        # 2026-12-04), the same error week 5 hit on the planned path.
        _planner = Agent(pydantic_ai_model(LARGE),
                         output_type=PromptedOutput(Plan),
                         retries=3, system_prompt=PLANNER_PROMPT)
    return _planner


def make_plan(question: str) -> Plan:
    """Week 5's planner on the resident's question. Raises if the model
    cannot produce a valid Plan; the pipeline records that as an error
    rather than inventing a plan."""
    return _get_planner().run_sync(question).output


# A snake_case name in a step, e.g. search_web. Only names with an action
# verb in them count as a tool the plan expects to call: the planner also
# writes ordinary steps in snake_case ("inform_user_of_form", seen on
# 2026-12-04), and refusing those would refuse good plans.
_SNAKE = re.compile(r"\b[a-z]+(?:_[a-z]+)+\b")
_TOOL_VERBS = {"search", "lookup", "look", "fetch", "get", "query", "find",
               "call", "api", "send", "email", "pay", "book", "submit",
               "update", "delete", "write", "post", "create", "run",
               "browse", "web", "database", "db"}


def validate_plan(plan: Plan) -> tuple[bool, list[str]]:
    """Free checks, no model, run before the agent loop.

    Week 5's four checks, re-aimed: the step range is the same (2 to 6);
    "suspect_file is a known file" becomes "every tool a step names is in
    tools.REGISTRY"; "some step runs the tests" becomes "some step searches
    the handbook", because week 4 measured that refusing or answering
    without looking is the failure (T-04, T-07, T-10); and "no step edits a
    test" becomes "no step plans to invent a figure". On a failed check the
    pipeline refuses and sends the resident to the help desk.
    """
    problems: list[str] = []
    n = len(plan.steps)
    if not 2 <= n <= 6:
        problems.append(f"step count {n} is outside 2 to 6")
    text = " ".join(plan.steps).lower()
    unknown = sorted({name for name in _SNAKE.findall(text)
                      if name not in tools.REGISTRY
                      and _TOOL_VERBS & set(name.split("_"))})
    if unknown:
        problems.append(f"names tools the agent does not have: {unknown}")
    if "search_services" not in text and "search" not in text:
        problems.append("no step searches the handbook")
    if any(w in text for w in ("invent", "make up", "guess", "assume the fee")):
        problems.append("a step plans to invent or guess a figure")
    return (not problems, problems)


def review(question: str, answer: str,
           evidence: list[str]) -> Verdict | None:
    """Not reviewed, by design (see the module docstring). Returns None,
    never an approval."""
    return None
