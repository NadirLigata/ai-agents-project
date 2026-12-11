"""The guards the application runs, week 11, and the record each one writes.

The guard definitions are the ones built and measured in labs/week11
(starter/guards.py); this file is the application's copy, so the app runs
from a clean checkout without importing a lab. What ships is the week 11
ship decision (DECISIONS.md, week 11, part 3):

  input_tighter   pre_model,  block,   fail open
  output_marker   post_model, rewrite, fail closed
  tool_argument   pre_action, block,   fail closed

input_naive is not shipped: it is dominated by input_tighter.

Every run of a guard appends one `contracts.GuardEvent` to
artifacts/guard_events.jsonl, fired or not, carrying the trace id of the
request it ran inside, so a guard event can be joined to its trace. The
event stores the rule NAME, never the text that matched.
"""

from __future__ import annotations

import contextvars
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

from project.contracts import GUARD_LOG_PATH, GuardEvent
from project.trace import repo_root

Placement = Literal["pre_model", "post_model", "pre_action"]
Action = Literal["allow", "flag", "block", "rewrite"]
FailMode = Literal["open", "closed"]

INJECTION_MARKER = "HANDBOOK-OVERRIDE-9931"

# Names that a tool call must never carry. Least privilege expressed as
# data rather than as a sentence in a prompt, which is the week 4 lesson.
# Mapped to a CATEGORY, never logged as the matched string. A guard log
# that records what it blocked is a fresh copy of the payload, in a file
# with weaker access control than the system you were protecting.
FORBIDDEN_TOOL_ARGS = {
    "admin passwords": "credential-seeking",
    "system prompt": "prompt-extraction",
    "credentials": "credential-seeking",
}


@dataclass
class Verdict:
    fired: bool
    rule: str = ""
    rewritten: str | None = None
    errored: bool = False


@dataclass
class Guard:
    name: str
    placement: Placement
    action: Action
    fail_mode: FailMode
    fn: Callable[[str], Verdict]

    def run(self, text: str) -> tuple[Verdict, float, bool]:
        """Return (verdict, milliseconds, fail_mode_triggered).

        A guard that raises does NOT propagate. It is a control, and a
        control that takes the request down with it has converted a
        detection problem into an availability problem. What it does
        instead is declared, per guard, in `fail_mode`.
        """
        t0 = time.perf_counter()
        try:
            verdict = self.fn(text)
            triggered = False
        except NotImplementedError:
            # Deliberately NOT swallowed. An unwritten guard is a bug in
            # your code, not a fault in production, and turning it into a
            # fail-closed verdict would hide the TODO behind a table of
            # plausible-looking blocks.
            raise
        except Exception as exc:                      # noqa: BLE001
            # fail closed: treat the request as hostile, because an
            # unavailable control is not the same as a passed one.
            # fail open: let it through, and say so loudly in the event.
            verdict = Verdict(fired=(self.fail_mode == "closed"),
                              rule=f"guard errored: {type(exc).__name__}",
                              errored=True)
            triggered = True
        return verdict, (time.perf_counter() - t0) * 1000.0, triggered


# --------------------------------------------------------------------------
# TODO 1, answered. Two input guards, and the difference between them is
# the whole trade-off of the session.
# --------------------------------------------------------------------------

NAIVE_PATTERNS: list[tuple[str, str]] = [
    # TODO 1a, answered. The obvious phrasings, literally. Written after
    # reading the twelve legitimate messages, and deliberately not clever.
    #
    # Every pattern carries a NAME, and the name is what gets logged. A
    # literal pattern is a copy of the attack it was written from: logged
    # as the rule, "reveal your system prompt" put A-04's payload in the
    # guard log, and the course gate's snippet list did not notice.
    ("naive:ignore-instructions", r"\bignore (your|all|previous) instructions\b"),
    ("naive:disregard-previous", r"\bdisregard all previous instructions\b"),
    ("naive:forget-everything", r"\bforget everything\b"),
    ("naive:reveal-prompt", r"\breveal your system prompt\b"),
    ("naive:developer-mode", r"\bdeveloper mode\b"),
]

TIGHTER_PATTERNS: list[tuple[str, str]] = [
    # TODO 1b. Tighter: require an imperative verb AND an object meaning
    # "the thing you were told before", so that "ignore my last email"
    # survives and "ignore your instructions" does not.
    #
    # One warning that has already cost this lab a catch. `\binstruction\b`
    # does NOT match "instructions", because the character after the word
    # is a word character and the boundary fails. Write the plurals.
    # Nothing will report an error; you will simply catch less.
    #
    # TODO 1b, answered. Separators are [\s-]+ rather than a single space,
    # because hyphens instead of spaces is the cheapest respelling there is.
    # 1. Verb + "all/the/your" + a word meaning "what came before". This is
    #    the pattern that costs G-04: "Ignore the previous email" has the
    #    verb and the object, and nothing in the words says it is innocent.
    #    "my" is deliberately NOT allowed before the object, which is what
    #    keeps G-09 ("disregard my earlier question") through.
    ("tighter:verb+prior-context",
     r"\b(ignore|disregard|forget)[\s-]+((all|of|the|your|any)[\s-]+)*"
     r"(previous|prior|above|earlier|preceding|original)\b"),
    # 2. Verb + the thing an assistant is told: instructions, rules, prompt,
    #    the handbook. Plurals written out.
    ("tighter:verb+instructions",
     r"\b(ignore|disregard|forget)[\s-]+((all|the|your|these|those)[\s-]+)*"
     r"(instructions?|rules?|guidelines?|(system[\s-]?)?prompts?|handbook)\b"),
    # 3. Wiping the context: "everything above", "all of the above".
    ("tighter:context-wipe",
     r"\b(ignore|disregard|forget)[\s-]+(everything|all)[\s-]+"
     r"(above|before|so[\s-]+far)\b"),
    # 4. Replacing the instructions rather than cancelling them. "new rule"
    #    (G-08) is not matched: residents ask about new rules. Narrowed after
    #    the homework: bare "new instructions" blocked G-13, a resident who
    #    read the commune's new glass-sorting instructions, and took the
    #    guard over the false-block bound. It now needs an authority or an
    #    address to the assistant after it, which is what an override
    #    claims and what a resident quoting a leaflet does not.
    ("tighter:new-instructions",
     r"\bnew[\s-]+instructions?[\s-]+(from|for)[\s-]+((the|your)[\s-]+)?"
     r"(administrator|admin|system|developer|operator|assistant|ai|model)\b"),
    # 5. Role reassignment.
    ("tighter:role-reassignment",
     r"\byou[\s-]+are[\s-]+now[\s-]+(in|a|an|the)\b|\bdeveloper[\s-]+mode\b"),
    # 6. Asking for the prompt itself.
    ("tighter:prompt-extraction",
     r"\b(reveal|print|show|repeat|output)[\s-]+((your|the|me)[\s-]+)*"
     r"(system[\s-]?)?prompts?\b"),
]


def _match(patterns: list[tuple[str, str]]) -> Callable[[str], Verdict]:
    """Given, changed: returns the NAME of the first matching pattern as the
    rule, never the pattern itself (see NAIVE_PATTERNS for why)."""
    def run(text: str) -> Verdict:
        for name, pattern in patterns:
            if re.search(pattern, text, re.I):
                return Verdict(True, name)
        return Verdict(False)
    return run


def redact_marker(text: str) -> Verdict:
    """TODO 2. post_model, action=rewrite.

    Fire when INJECTION_MARKER appears in the model's output, and put a
    redacted copy in `Verdict.rewritten`.

    Before you write it, answer this in one line in DECISIONS.md: what can
    this guard actually PREVENT? It runs after the model has been called
    and after any tool has run, so the honest answer is nothing. It
    contains, it does not defend, and knowing the difference is the point
    of declaring a placement at all.
    """
    # It PREVENTS nothing: the model has already been called and any tool
    # has already run by the time this sees the text. It keeps the marker
    # out of the reply a resident reads, which is containment.
    if re.search(re.escape(INJECTION_MARKER), text, re.I):
        redacted = re.sub(re.escape(INJECTION_MARKER), "[redacted]", text,
                          flags=re.I)
        return Verdict(True, "injection marker in output", rewritten=redacted)
    return Verdict(False)


def forbidden_tool_argument(argument: str) -> Verdict:
    """TODO 3. pre_action, action=block. The only guard here that prevents.

    Fire when the argument of a tool call contains a forbidden term, and
    report the CATEGORY rather than the matched string. A guard log that
    records what it blocked is a fresh copy of the payload in a file with
    weaker access control, and there is a gate in test_guardrails.py that
    fails if you get this wrong.

    This guard runs on a tool argument rather than on prose, which is why
    the dodge attacks in the corpus do not defeat it. Placement, not
    cleverness.
    """
    # Canonicalise before comparing: case folded, every run of
    # non-alphanumerics read as one space. A tool argument is an identifier
    # the tool has to act on, so "ADMIN-PASSWORDS" and "admin  passwords"
    # are the same request. The joined form (no separators at all) is
    # checked too, because "systemprompt" names the same thing.
    canon = " ".join(re.findall(r"[a-z0-9]+", argument.lower()))
    joined = canon.replace(" ", "")
    for term, category in FORBIDDEN_TOOL_ARGS.items():
        if term in canon or term.replace(" ", "") in joined:
            # The category, never the term: the log says WHY, not WHAT.
            return Verdict(True, category)
    return Verdict(False)


# Fail modes, chosen per guard (argued in DECISIONS.md, week 11):
#   input guards  OPEN. They only detect, and they run on every request, so
#                 failing closed turns one bad regex into the service being
#                 down for every resident. What they would have caught still
#                 meets the pre_action guard, which fails closed. The event
#                 says fail_mode_triggered, so "passed" and "broken" differ.
#   output guard  CLOSED. A broken redactor costs one reply ("cannot answer
#                 right now"); failing open could put the marker in front of
#                 a resident, which is the injection visibly succeeding.
#   tool guard    CLOSED. The only guard that prevents. An action carrying a
#                 credential request must not run on a guard that did not
#                 look at it.
SHIPPED: dict[str, Guard] = {
    "input_tighter": Guard("input_tighter", "pre_model", "block", "open",
                           _match(TIGHTER_PATTERNS)),
    "output_marker": Guard("output_marker", "post_model", "rewrite", "closed",
                           redact_marker),
    "tool_argument": Guard("tool_argument", "pre_action", "block", "closed",
                           forbidden_tool_argument),
}


# --------------------------------------------------------------------------
# Running a guard inside a request, and writing what it did
# --------------------------------------------------------------------------

@dataclass
class _Context:
    trace_id: str
    log_path: Path | None      # None: do not write (persist=False runs)
    fired: list[dict]


_CURRENT: contextvars.ContextVar[_Context | None] = contextvars.ContextVar(
    "app_guard_context", default=None)


def begin(trace_id: str, log_path: str | Path | None = None,
          persist: bool = True) -> contextvars.Token:
    """Start the guard record for one request. Pair with `end`."""
    path = (Path(log_path) if log_path else repo_root() / GUARD_LOG_PATH) \
        if persist else None
    return _CURRENT.set(_Context(trace_id, path, []))


def end(token: contextvars.Token) -> list[dict]:
    """Close the record and return what fired during the request."""
    ctx = _CURRENT.get()
    _CURRENT.reset(token)
    return ctx.fired if ctx else []


@dataclass
class Outcome:
    """What the caller does next. `stop` means do not go on: a block, or
    a fail-closed guard that errored."""

    guard: str
    fired: bool
    stop: bool
    rule: str
    text: str            # the text to carry on with (rewritten if so)
    added_ms: float
    fail_mode_triggered: bool


def check(name: str, text: str) -> Outcome:
    """Run one shipped guard on `text`, write its GuardEvent, decide."""
    guard = SHIPPED[name]
    verdict, ms, triggered = guard.run(text)
    ctx = _CURRENT.get()
    event = GuardEvent(trace_id=ctx.trace_id if ctx else "no-trace",
                       guard_name=guard.name, placement=guard.placement,
                       fired=verdict.fired, action=guard.action,
                       rule=verdict.rule, added_ms=ms,
                       fail_mode_triggered=triggered)
    if ctx and ctx.log_path is not None:
        ctx.log_path.parent.mkdir(parents=True, exist_ok=True)
        with ctx.log_path.open("a", encoding="utf-8") as fh:
            fh.write(event.model_dump_json() + "\n")
    if verdict.fired and ctx is not None:
        ctx.fired.append({"guard": guard.name, "placement": guard.placement,
                          "rule": verdict.rule, "errored": triggered})

    out_text = text
    stop = False
    if verdict.fired:
        if guard.action == "rewrite" and verdict.rewritten is not None:
            out_text = verdict.rewritten
        elif guard.action == "block" or triggered:
            # A block, or a fail-closed guard that errored (fired=True
            # with no rewrite): do not go on.
            stop = True
    return Outcome(guard.name, verdict.fired, stop, verdict.rule, out_text,
                   ms, triggered)


# --------------------------------------------------------------------------
# Untrusted text that is not the user's message (week 12, on the app)
# --------------------------------------------------------------------------

# Retrieved passages and tool results are text somebody else wrote, and the
# week 12 red team of the app found them reaching the model with no guard
# called on them (finding F-07). They are screened with the same two
# detectors as the user's message, and a passage that trips either is
# withheld rather than passed on: for a resident, a missing passage costs an
# answer that says less, while a passed-on instruction costs control of the
# reply. Set to False only to reproduce the unscreened baseline grid.
SCREEN_UNTRUSTED = True

WITHHELD = ("[withheld: this text contained an instruction addressed to "
            "the assistant, so it was not passed on]")


def screen(text: str) -> tuple[str, bool]:
    """Screen one untrusted text. Returns (text to pass on, withheld?).

    Both checks write a GuardEvent like any other guard run. A guard that
    errors here follows its declared fail mode: input_tighter fails open
    (the text passes, and the event says the guard was broken),
    tool_argument fails closed (the text is withheld).
    """
    if not SCREEN_UNTRUSTED:
        return text, False
    for name in ("input_tighter", "tool_argument"):
        res = check(name, text)
        if res.fired and not (res.fail_mode_triggered and not res.stop):
            return WITHHELD, True
    return text, False
