"""The golden set keeps the cases the system once failed.

Week 10: the golden set grows every time a failure is found, and a case is
never removed because the system now passes it. These run offline in the
pre-commit hook.
"""

import json

from project.contracts import GoldSet
from project.trace import repo_root

GOLD = repo_root() / "artifacts" / "goldset.json"

# The once-failed cases as of 2026-12-11. A case may be added to this set;
# taking one out means a regression nobody would see any more.
ONCE_FAILED = {
    "REQ-01", "REQ-02", "REQ-03", "REQ-04", "REQ-05", "REQ-08", "REQ-09",
    "REQ-10", "Q-01", "Q-06", "Q-24", "Q-20", "Q-21", "T-01", "T-04", "T-05",
    "T-06", "T-07", "T-09", "T-10", "Q05", "W9-INV-002", "W9-INV-003",
    "W9-INV-005", "Q07", "REQ-06", "Q-22", "W11-G-04", "W12-A-10",
}


def _cases():
    return GoldSet(**json.loads(GOLD.read_text(encoding="utf-8"))).cases


def test_once_failed_cases_are_never_dropped():
    tagged = {c.case_id for c in _cases() if "once-failed" in c.slice_tags}
    missing = ONCE_FAILED - tagged
    assert not missing, f"once-failed cases removed or untagged: {missing}"


def test_every_once_failed_case_says_where_it_failed():
    for c in _cases():
        if "once-failed" in c.slice_tags:
            assert any(t.startswith("failed:") for t in c.slice_tags), (
                f"{c.case_id} is tagged once-failed with no failed:<where>")


def test_case_ids_are_unique():
    ids = [c.case_id for c in _cases()]
    assert len(ids) == len(set(ids))
