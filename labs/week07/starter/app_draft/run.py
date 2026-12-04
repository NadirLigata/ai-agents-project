"""Run the memory store's search from the command line.

    python -m app.run --subject "A. Muller" "How do I register a new address?"

Prints one `memory.search` line ending in a hit count, then the hits. The
store is the file named by MEMORY_STORE (default artifacts/memory_store.json).
"""

from __future__ import annotations

import argparse
import time

from .memory import MemoryStore


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--subject", required=True)
    ap.add_argument("--k", type=int, default=5)
    args = ap.parse_args()

    store = MemoryStore.load()
    started = time.monotonic()
    hits = store.search(args.subject, args.query, k=args.k)
    seconds = time.monotonic() - started
    print(f"memory.search(subject={args.subject!r}, k={args.k}) "
          f"in {seconds:.1f}s: {len(hits)} hits")
    for i, hit in enumerate(hits, start=1):
        print(f"  {i}. {hit[:140].replace(chr(10), ' / ')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
