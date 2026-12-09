"""Added: the worksheet asks for added p95 per guard, not the mean.

Each guard is run over every message REPEAT times; the p95 is over all
those single calls. Guards are serial with the model call, so their cost
lands on the tail.

    python 03_p95.py
"""

from __future__ import annotations

import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from guards import GUARDS  # noqa: E402
from traffic import ALL  # noqa: E402

from project.trace import write_json  # noqa: E402

REPEAT = 200


def main() -> int:
    rows = []
    print(f"{'guard':<16}{'mean us':>10}{'p95 us':>10}{'max us':>10}")
    for name, guard in GUARDS.items():
        times = []
        for _ in range(REPEAT):
            for message in ALL:
                times.append(guard.run(message.text)[1] * 1000.0)
        times.sort()
        p95 = times[int(0.95 * len(times)) - 1]
        row = {"guard": name, "calls": len(times),
               "mean_us": round(statistics.mean(times), 1),
               "p95_us": round(p95, 1), "max_us": round(times[-1], 1)}
        rows.append(row)
        print(f"{name:<16}{row['mean_us']:>10}{row['p95_us']:>10}"
              f"{row['max_us']:>10}")
    total = round(sum(r["p95_us"] for r in rows), 1)
    print(f"\nsum of p95 over the four guards: {total} us")
    write_json("artifacts/week11_p95.json", {"repeat": REPEAT, "rows": rows,
                                             "sum_p95_us": total})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
