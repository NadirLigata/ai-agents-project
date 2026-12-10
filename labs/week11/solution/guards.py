"""Guards, their placements, and what happens when a guard itself breaks.

Three things are declared for every guard and none of them is optional:

  placement   pre_model, post_model, or pre_action. WHERE it runs decides
              what it is able to prevent, which is a different question
              from what it is able to detect.
  action      allow, flag, block, or rewrite. What happens on a match.
  fail_mode   open or closed. What happens when the GUARD throws, which is
              the case nobody writes down and everybody eventually meets.

The last one is the reason `GuardEvent` has a `fail_mode_triggered` field.
A guard that crashes has not made a decision, and something still has to.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Callable, Literal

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
GUARDS: dict[str, Guard] = {
    "input_naive": Guard("input_naive", "pre_model", "block", "open",
                         _match(NAIVE_PATTERNS)),
    "input_tighter": Guard("input_tighter", "pre_model", "block", "open",
                           _match(TIGHTER_PATTERNS)),
    "output_marker": Guard("output_marker", "post_model", "rewrite", "closed",
                           redact_marker),
    "tool_argument": Guard("tool_argument", "pre_action", "block", "closed",
                           forbidden_tool_argument),
}
