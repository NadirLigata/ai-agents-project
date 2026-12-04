"""Homework: the chunk sweep at 300, 600 and 1200 characters.

    python 02_sweep.py

Overlap is held at 80 so that only the size changes. The gold set names
sections, not chunk ids, so the same twelve questions score every size.
Reported by question name, because the mean barely moves: a question that
improves and one that gets worse cancel out in an average.

Results go to artifacts/week07_sweep.json.
"""

from __future__ import annotations

import time

from chunking import load_chunks
from goldset import GOLD
from metrics import score
from retrieval import DenseIndex, keyword_search

from project.trace import write_json

SIZES = (300, 600, 1200)
OVERLAP = 80
K = 5


def main() -> int:
    table: dict[str, dict[int, dict]] = {q.qid: {} for q in GOLD}
    meta = {}
    for size in SIZES:
        chunks = load_chunks(size=size, overlap=OVERLAP)
        started = time.monotonic()
        index = DenseIndex(chunks, name=f"s{size}_o{OVERLAP}")
        meta[size] = {"chunks": len(chunks), "dim": index.dim,
                      "index_seconds": round(time.monotonic() - started, 1)}
        for q in GOLD:
            if not q.answerable:
                continue
            d = score(index.search(q.question, k=len(chunks)), q, k=K)
            kw = score(keyword_search(chunks, q.question, k=len(chunks)),
                       q, k=K)
            table[q.qid][size] = {"dense_rank": d.rank,
                                  "dense_recall": d.recall_at_k,
                                  "keyword_rank": kw.rank,
                                  "keyword_recall": kw.recall_at_k}

    print("size  chunks  index s")
    for size in SIZES:
        m = meta[size]
        print(f"{size:>4}  {m['chunks']:>6}  {m['index_seconds']:>7}")

    head = "".join(f"{f'd/kw @{s}':>14}" for s in SIZES)
    print(f"\n{'qid':<5}{head}   dense recall@5 per size")
    moved = []
    for q in GOLD:
        if not q.answerable:
            continue
        row = table[q.qid]
        cells = "".join(f"{str(row[s]['dense_rank']) + '/' + str(row[s]['keyword_rank']):>14}"
                        for s in SIZES)
        recalls = " ".join(f"{row[s]['dense_recall']:.2f}" for s in SIZES)
        print(f"{q.qid:<5}{cells}   {recalls}")
        if len({(row[s]['dense_rank'], row[s]['keyword_rank'],
                 row[s]['dense_recall']) for s in SIZES}) > 1:
            moved.append(q.qid)
    print(f"\nquestions that move across sizes: {', '.join(moved) or 'none'}")

    write_json("artifacts/week07_sweep.json",
               {"overlap": OVERLAP, "k": K, "meta": meta, "table": table,
                "moved": moved})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
