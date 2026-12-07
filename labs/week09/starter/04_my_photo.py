"""Homework: one photographed document of my own, through the same sweep.

    python 04_my_photo.py            # live, resumes from what is recorded
    python 04_my_photo.py --replay   # only what is recorded, no model calls

The course's scripts are hard-wired to INV-001..005, so this one runs the
same SWEEP variants, the same read_group calls and the same run_checks on
images/MY-001.jpg. Every call is appended to fixtures/my_photo_runs.jsonl
as it finishes, so a run the laptop interrupts resumes instead of starting
over, and a call that failed on transport is tried again.

Scored differently from block 1, because the receipt prints only a total:

    total     the one printed amount, right or wrong
    invented  a net or VAT value that is not printed on the page
    checks    what run_checks fired
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "project_spine"))

from checks import GROUPS, run_checks  # noqa: E402
from perturb import SWEEP  # noqa: E402
from vision import Fixture, read_group  # noqa: E402

from project.trace import write_json  # noqa: E402

LAB = Path(__file__).resolve().parent.parent
DOC = "MY-001"
IMAGE = LAB / "images" / "MY-001.jpg"
TRUTH = json.loads((LAB / "images" / "my_ground_truth.json")
                   .read_text())["documents"][0]
RUNS = LAB / "fixtures" / "my_photo_runs.jsonl"


def read(group: str, names: list[str], variant: str, fx: Fixture,
         replay: bool):
    cached = fx.get(DOC, group, variant)
    if cached is not None and (replay or not
                               str(cached.failure).startswith("transport")):
        return cached
    if replay:
        return None
    return read_group(IMAGE, group, names, variant=variant, record=fx)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--replay", action="store_true")
    args = ap.parse_args()
    fx = Fixture(RUNS)

    print(f"{'variant':<20}{'total':>8}{'net':>8}{'vat':>8}  {'s':>6}  "
          f"outcome      checks fired")
    print("-" * 96)
    rows = []
    for variant in SWEEP:
        fields, failures, secs = {}, [], 0.0
        for group, names in GROUPS.items():
            res = read(group, names, variant, fx, args.replay)
            if res is None:
                failures.append(f"{group}: not recorded")
                continue
            secs += res.elapsed_s
            if res.ok:
                fields.update(res.fields)
            else:
                failures.append(f"{group}: {res.failure}")
        report = run_checks(fields)
        p = report.parsed
        invented = [k for k in ("net", "vat") if p[k] is not None]
        if p["total"] is None:
            outcome = "refused"
        elif abs(p["total"] - TRUTH["total_amount"]) >= 0.01:
            outcome = "WRONG" if report.clean else "caught"
        else:
            outcome = "total ok"
        if invented:
            outcome += "+invented"
        fmt = lambda v: "-" if v is None else f"{v:.2f}"  # noqa: E731
        print(f"{variant:<20}{fmt(p['total']):>8}{fmt(p['net']):>8}"
              f"{fmt(p['vat']):>8}  {secs:6.0f}  {outcome:<12} "
              f"{'; '.join(report.fired)[:60]}")
        rows.append({"variant": variant, "fields": fields,
                     "failures": failures, "parsed": p,
                     "outcome": outcome, "invented": invented,
                     "fired": report.fired, "seconds": round(secs, 1)})

    print("\n  truth: total 2.84 EUR; net, VAT, invoice number and purchase"
          "\n  order are not printed. A value in the net or vat column is a"
          "\n  number the model supplied, not one it read.")
    write_json("artifacts/week09_my_photo.json", {"doc": DOC, "rows": rows})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
